'use strict';
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const parse = value => new Date(value.length === 10 ? `${value}T00:00:00Z` : `${value}Z`);
const fmt = (value, options) => new Intl.DateTimeFormat('en-GB', {timeZone:'UTC', ...options}).format(parse(value));
const iso = value => value.toISOString().slice(0, 16);
const addDays = (value, count) => { const d = parse(value); d.setUTCDate(d.getUTCDate() + count); return iso(d).slice(0,10); };
const minutes = clock => Number(clock.slice(0,2)) * 60 + Number(clock.slice(3,5));
const duration = value => `${Math.floor(value / 60) ? `${Math.floor(value / 60)} h` : ''}${value % 60 ? ` ${value % 60} min` : ''}`.trim() || '0 min';
const uid = () => crypto.randomUUID();
const priorities = {1:'Low', 2:'Medium', 3:'High'};
const weekdays = ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];
const statusText = {optimal:'Optimal plan verified', feasible:'Feasible plan found', infeasible:'Mandatory tasks conflict', unknown:'Search limit reached'};
const calendarAxisWidth = 62;
const calendarHourHeight = 68;
const calendarDayMinWidth = 96;
let state, csrf, view = 'schedule', listView = 'tasks', busy = false, toastTimer, lastCalendarLow;
const allTasks = () => [...(state?.tasks||[]),...(state?.habit_tasks||[])];

function toast(message, error = false) {
  const box = $('#toast');
  box.textContent = message; box.classList.toggle('error', error); box.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => {box.hidden = true;}, error ? 7000 : 3500);
}

function setBusy(value) {
  busy = value; document.body.classList.toggle('busy', value);
  $$('button.primary, button.subtle, .task-check').forEach(button => {
    if(value){button.dataset.wasDisabled=String(button.disabled);button.disabled=true;}
    else {if(button.dataset.wasDisabled!==undefined)button.disabled=button.dataset.wasDisabled==='true';delete button.dataset.wasDisabled;}
  });
  $('#plan-button').textContent = value ? 'Building…' : 'Build plan';
}

async function request(path, data) {
  const response = await fetch(path, data === undefined ? {cache:'no-store'} : {
    method:'POST', headers:{'Content-Type':'application/json', 'X-Takt-Token':csrf}, body:JSON.stringify(data)
  });
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(result.error || 'Could not complete the action.');
    error.status = response.status; throw error;
  }
  return result;
}

async function calculate() {
  state = await request('/api/plan', {revision:state.revision});
}

async function buildPlan() {
  if (busy) return;
  setBusy(true);
  try {await calculate(); render(); toast('Plan updated.');}
  catch (error) {toast(error.message, true);}
  finally {setBusy(false);}
}

async function mutate(path, body, message, dialog, errorSelector) {
  if (busy) return;
  setBusy(true);
  if (errorSelector) $(errorSelector).hidden = true;
  let saved = false;
  try {
    state = await request(path, {revision:state.revision, ...body}); saved = true;
    render();
    if (state.settings.auto_replan || ['/api/demo','/api/clear'].includes(path)) await calculate();
    render();
    if (dialog?.open) dialog.close();
    toast(message);
  } catch (error) {
    if (saved && dialog?.open) dialog.close();
    if (errorSelector && !saved) {$(errorSelector).textContent = error.message; $(errorSelector).hidden = false;}
    else toast(saved ? `Changes saved. Rebuild the plan: ${error.message}` : error.message, true);
    if (error.status === 409 && !saved) {
      try {state = await request('/api/state'); csrf = state.csrf_token; render();} catch (_) { /* Keep original error visible. */ }
    }
  } finally {setBusy(false);}
  return saved;
}

function confirmAction(title, copy, action = 'Continue') {
  const dialog = $('#confirm-dialog');
  $('#confirm-title').textContent = title; $('#confirm-copy').textContent = copy; $('#confirm-action').textContent = action;
  dialog.returnValue = 'cancel'; dialog.showModal();
  return new Promise(resolve => dialog.addEventListener('close', () => resolve(dialog.returnValue === 'confirm'), {once:true}));
}

function switchView(next) {
  view = next;
  const titles = {
    schedule:'My Calendar',
    reasoning:'Why this plan',
    habits:'Habits',
    inbox:'Inbox',
    settings:'Settings'
  };
  $('#page-title').textContent = titles[next];
  $('#open-settings').classList.toggle('active', next === 'settings');
  ['schedule','reasoning','settings','habits','inbox'].forEach(name => {$(`#${name}-view`).hidden = name !== next;});
  $$('[data-view]').forEach(button => {
    const active = button.dataset.view === next;
    button.classList.toggle('active', active);
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  if (next === 'settings') renderSettings();
  if(next==='schedule')renderCalendar();
  if(next==='inbox')renderInbox();
}

function render() {
  if (!state) return;
  const plan = state.plan, summary = plan?.summary;
  $('#public-demo-note').hidden = !state.public_demo;
  $('#demo-banner').hidden = !state.demo_name;
  if(state.demo_name){
    const names={study:'Study week',search:'Search vs. greedy choice',overload:'Not enough time',cycle:'Dependency cycle'};
    $('#demo-banner > div > span:last-child').textContent=names[state.demo_name];
  }
  const notices = [...(plan?.warnings || [])];
  if (state.plan_outdated) notices.unshift('The data has changed or a new day has started. Select Build plan to refresh the schedule.');
  if(state.google?.last_error)notices.unshift(`Google Calendar: ${state.google.last_error}`);
  if (!plan) notices.unshift('Add tasks and build your first plan.');
  const notice = $('#global-message'); notice.hidden = !notices.length;
  notice.textContent = notices.join(' ');
  $('#summary-cards').innerHTML = summary ? `<span><strong>${summary.scheduled}/${summary.pending}</strong> scheduled</span><span><strong>${duration(summary.planned_minutes)}</strong> planned</span><span><strong>${summary.mandatory_scheduled}/${summary.mandatory_total}</strong> required</span>` : '';
  $('#plan-state').textContent = state.plan_outdated ? '● Needs updating' : plan ? statusText[plan.status] : '● Ready for your first plan';
  $('#plan-state').classList.toggle('warning', Boolean(state.plan_outdated || (plan && !plan.mandatory_feasible)));
  renderCalendar(); renderTaskList(); renderUnscheduled(); renderReasoning(); renderGoogle(); renderHabits(); renderInbox();
  if (view === 'settings') renderSettings();
}

function renderCalendar() {
  if ($('#schedule-view').hidden || !state) return;
  const calendar = $('#calendar'), scroll = $('.calendar-scroll');
  const scrollTop = scroll.scrollTop, scrollLeft = scroll.scrollLeft;
  const settings = state.settings, count = settings.horizon_days, start = settings.start_date;
  $('#calendar-range').value=String(count);
  const end = addDays(start, count - 1), today = state.server_now.slice(0,10);
  const dateOptions = {day:'numeric',month:'short',year:'numeric'};
  $('#date-range').textContent = count === 1
    ? fmt(start,dateOptions)
    : new Intl.DateTimeFormat('en-GB', {timeZone:'UTC', ...dateOptions}).formatRange(parse(start),parse(end));
  const nextPeriod = addDays(start,count);
  const overlapsRange = entry => entry.end > `${start}T00:00` && entry.start < `${nextPeriod}T00:00`;
  const relevantEvents = [...state.events,...(state.google_events||[]),...(state.habit_events||[])].filter(overlapsRange);
  const relevantBlocks = (state.plan?.blocks || []).filter(overlapsRange);
  let low = Math.max(0, Math.floor(minutes(settings.work_start) / 60) - 1);
  let high = Math.min(24, Math.ceil(minutes(settings.work_end) / 60) + 1);
  for (const entry of [...relevantEvents,...relevantBlocks]) {
    const visibleStart = entry.start < `${start}T00:00` ? `${start}T00:00` : entry.start;
    const firstMidnight = `${addDays(visibleStart.slice(0,10),1)}T00:00`;
    const spansMidnight = entry.end > firstMidnight && firstMidnight < `${nextPeriod}T00:00`;
    const startHour = spansMidnight ? 0 : Math.floor(minutes(visibleStart.slice(11)) / 60);
    const endHour = entry.end >= firstMidnight ? 24 : Math.ceil(minutes(entry.end.slice(11)) / 60);
    low = Math.min(low, startHour);
    high = Math.max(high, endHour);
  }
  if (high <= low) high = low + 1;
  const height = (high - low) * calendarHourHeight;
  calendar.style.minWidth = `${Math.max(280,calendarAxisWidth + count * calendarDayMinWidth)}px`;
  calendar.style.setProperty('--axis-width', `${calendarAxisWidth}px`);
  calendar.style.setProperty('--hour-height', `${calendarHourHeight}px`);
  calendar.style.setProperty('--day-count', count);
  const days = Array.from({length:count}, (_,i) => addDays(start,i));
  const dayIndex = d => (parse(d).getUTCDay() + 6) % 7;
  const header = `<div class="calendar-header"><div class="time-header">UTC+8</div>${days.map(d => `<div class="day-header ${d===today?'today':''} ${dayIndex(d)>4?'weekend':''}"${d===today?' aria-current="date"':''}><div class="day-name">${weekdays[dayIndex(d)]}</div><div class="day-number">${parse(d).getUTCDate()}</div></div>`).join('')}</div>`;
  const axis = `<div class="time-axis" style="height:${height}px">${Array.from({length:high-low},(_,i) => `<span class="time-label" style="top:${i*calendarHourHeight}px">${String(low+i).padStart(2,'0')}:00</span>`).join('')}</div>`;
  function positioned(a,b,d) {
    const dayStart = parse(`${d}T00:00`), aa = Math.max(0,(parse(a)-dayStart)/60000), bb = Math.min(1440,(parse(b)-dayStart)/60000);
    return {top:(aa-low*60)*calendarHourHeight/60, height:(bb-aa)*calendarHourHeight/60, a:aa, b:bb};
  }
  const segmentTime=m=>`${String(Math.floor(m/60)).padStart(2,'0')}:${String(m%60).padStart(2,'0')}`;
  const blockSize = height => height < 49 ? 'compact' : height >= 66 ? 'tall' : '';
  const dayHtml = days.map(d => {
    const isWork = settings.weekdays.includes(dayIndex(d));
    let body = '';
    if (!isWork) body += `<div class="day-shade" style="top:0;height:${height}px"></div>`;
    else {
      const above = (minutes(settings.work_start)-low*60)*calendarHourHeight/60;
      const below = (high*60-minutes(settings.work_end))*calendarHourHeight/60;
      if (above>0) body += `<div class="day-shade" style="top:0;height:${above}px"></div>`;
      if (below>0) body += `<div class="day-shade" style="bottom:0;height:${below}px"></div>`;
      if (settings.lunch_enabled) {
        const p=positioned(`${d}T${settings.lunch_start}`,`${d}T${settings.lunch_end}`,d);
        body += `<div class="lunch-block" style="top:${p.top}px;height:${p.height}px">lunch</div>`;
      }
    }
    const segments=relevantEvents.filter(e=>e.end>`${d}T00:00`&&e.start<`${addDays(d,1)}T00:00`).map(event=>({event,p:positioned(event.start,event.end,d)})).sort((a,b)=>a.p.a-b.p.a||a.p.b-b.p.b);
    const lanes=new Map();let cluster=[],clusterEnd=-1;
    function assignLanes(){
      const ends=[];
      for(const segment of cluster){let lane=ends.findIndex(end=>end<=segment.p.a);if(lane<0)lane=ends.length;ends[lane]=segment.p.b;segment.lane=lane;}
      for(const segment of cluster)lanes.set(segment.event.id,{lane:segment.lane,count:ends.length});
      cluster=[];
    }
    for(const segment of segments){if(cluster.length&&segment.p.a>=clusterEnd)assignLanes();cluster.push(segment);clusterEnd=Math.max(...cluster.map(x=>x.p.b));}
    assignLanes();
    for (const {event,p} of segments) {
      const lane=lanes.get(event.id);
      const laneStyle=lane.count>1?`left:calc(${100*lane.lane/lane.count}% + 4px);right:calc(${100*(1-(lane.lane+1)/lane.count)}% + 4px);`:'';
      const time = `${segmentTime(p.a)}–${segmentTime(p.b)}`;
      body += `<button class="calendar-block fixed-event ${event.source==='habit'?'routine-event':''} ${blockSize(p.height)}" style="top:${p.top}px;height:${Math.max(p.height-3,16)}px;${laneStyle}" data-event="${esc(event.id)}" title="${esc(event.title)} · ${time}" aria-label="${esc(event.title)}, ${time}"><span class="block-title">${esc(event.title)}</span><span class="block-time">${time}</span></button>`;
    }
    for (const block of relevantBlocks) {
      if (block.end <= `${d}T00:00` || block.start >= `${addDays(d,1)}T00:00`) continue;
      const p=positioned(block.start,block.end,d);
      const time = `${segmentTime(p.a)}–${segmentTime(p.b)}`;
      body += `<button class="calendar-block priority-${block.priority} ${block.source_habit?'habit-block':''} ${blockSize(p.height)}" style="top:${p.top}px;height:${Math.max(p.height-3,16)}px" data-block="${esc(block.task_id)}" title="${esc(block.title)} · ${time}" aria-label="${esc(block.title)}, ${time}${block.pinned?', pinned':''}"><span class="block-title">${esc(block.title)}</span><span class="block-time">${time}${block.pinned?' · ◈':''}</span></button>`;
    }
    if (d === today) {
      const nowMinutes=minutes(state.server_now.slice(11));
      if (nowMinutes>=low*60 && nowMinutes<high*60) body += `<div class="now-line" style="top:${(nowMinutes-low*60)*calendarHourHeight/60}px" aria-hidden="true"></div>`;
    }
    return `<div class="day-column ${dayIndex(d)>4?'weekend':''} ${d===today?'today':''}" style="height:${height}px">${body}</div>`;
  }).join('');
  calendar.innerHTML = `${header}<div class="calendar-body">${axis}<div class="days-grid">${dayHtml}</div></div>`;
  scroll.scrollTop = lastCalendarLow===low?scrollTop:Math.max(0,(Math.floor(minutes(settings.work_start)/60)-low-1)*calendarHourHeight);
  scroll.scrollLeft=scrollLeft;
  lastCalendarLow=low;
}

function renderTaskList() {
  const list = $('#task-list');
  const events = [...state.events,...(state.google_events||[]),...(state.habit_events||[])];
  const showingTasks = listView === 'tasks';
  $('#task-panel-title').firstChild.textContent = showingTasks ? 'My tasks ' : 'Events ';
  $('#task-count').textContent = showingTasks ? allTasks().filter(t=>t.status!=='done').length : events.length;
  $('#add-task-side').hidden = !showingTasks;
  $('#add-event').hidden = showingTasks;
  $$('[data-list]').forEach(button => {
    const active = button.dataset.list === listView;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  });
  if (listView === 'events') {
    list.innerHTML = [...state.events,...(state.google_events||[]),...(state.habit_events||[])].sort((a,b)=>a.start.localeCompare(b.start)).map(event=>`<article class="task-item"><div class="task-item-top"><span class="nav-icon" style="font-size:13px;color:#b2a5bd">▦</span><button class="task-title-button" data-event="${esc(event.id)}">${esc(event.title)}</button></div><div class="task-meta">${fmt(event.start,{day:'numeric',month:'short'})} · ${fmt(event.start,{hour:'2-digit',minute:'2-digit'})}–${fmt(event.end,{hour:'2-digit',minute:'2-digit'})}</div></article>`).join('') || '<div class="empty-state"><span class="empty-symbol">▦</span>Add classes and meetings.<br>This time stays reserved.</div>';
    return;
  }
  const blocks = new Map((state.plan?.blocks||[]).map(b=>[b.task_id,b]));
  list.innerHTML = allTasks().sort((a,b)=>(a.status==='done')-(b.status==='done') || b.priority-a.priority).map(task=>{
    const block = blocks.get(task.id), done = task.status==='done';
    return `<article class="task-item ${done?'done':''}"><div class="task-item-top"><input class="task-check" type="checkbox" data-complete="${esc(task.id)}" aria-label="Mark as done: ${esc(task.title)}" ${done?'checked':''}><button class="task-title-button" data-edit-task="${esc(task.id)}">${esc(task.title)}</button></div><div class="task-meta"><span class="priority-badge p${task.priority}">${priorities[task.priority]}</span><span>${duration(task.duration_min)}</span>${task.mandatory||task.pinned_start?'<span title="Mandatory in this plan">· mandatory</span>':''}</div>${task.deadline?`<div class="task-meta">by ${fmt(task.deadline,{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})}</div>`:''}${task.dependencies.length?`<div class="task-deps">↳ after ${task.dependencies.map(id=>esc(allTasks().find(t=>t.id===id)?.title||id)).join(', ')}</div>`:''}<div class="task-state ${!block&&!done?'unscheduled':''}">${done?'✓ Done':task.paused?'Ⅱ Scheduling paused':block?`${task.pinned_start?'◈ Pinned · ':''}${state.plan_outdated?'Plan is out of date':`${fmt(block.start,{weekday:'short'})}, ${fmt(block.start,{hour:'2-digit',minute:'2-digit'})}`}`:'○ Not scheduled yet'}</div></article>`;
  }).join('') || '<div class="empty-state"><span class="empty-symbol">✳</span>What matters today?<br>Add a task and we will find the time.</div>';
}

function renderUnscheduled() {
  const section = $('#unscheduled-section'), items=state.plan?.unscheduled || [];
  section.hidden = !items.length;
  section.innerHTML = `<h2>Needs attention <span class="muted">· ${items.length}</span></h2><p class="muted small-copy">These tasks stay on your list. Adjusting a deadline or a rule may help make room.</p>${items.map(item=>`<div class="unscheduled-row"><div><strong>${esc(item.title)}${item.mandatory?' · mandatory':''}</strong><p>${esc(item.reason)}</p></div><button class="text-button" data-edit-task="${esc(item.task_id)}">Edit ↗</button></div>`).join('')}`;
}

function renderReasoning() {
  const plan=state.plan, container=$('#reasoning-content');
  if (!plan) {container.innerHTML='<div class="card empty-state"><span class="empty-symbol">◇</span>Build a plan to see its facts, inferences and search trace here.<p><button class="primary" data-build-plan>Build plan</button></p></div>'; return;}
  const stats=plan.stats, summary=plan.summary;
  const trace=[];
  for(const row of plan.trace) {
    const prev=trace[trace.length-1];
    if(prev && prev.kind===row.kind && prev.task_id===row.task_id && prev.message===row.message) prev.count++;
    else trace.push({...row,count:1});
  }
  container.innerHTML=`<section class="card reasoning-status"><div><div class="section-kicker">SEARCH RESULT</div><h2>${esc(statusText[plan.status])}</h2><p class="muted small-copy">${plan.status==='optimal'?'Optimality is proven for the current model, 15-minute grid and duration estimates.':plan.status==='infeasible'?'The full set of mandatory tasks is incompatible with the current constraints. A valid partial plan is shown.':plan.status==='feasible'?'All mandatory tasks are scheduled. Search reached its limit; optimality is not proven.':'A partial plan was found. The search limit prevents a conclusion about whether a complete solution exists.'}</p></div><span class="status-tag ${plan.mandatory_feasible?'':'warning'}">Mandatory: ${summary.mandatory_scheduled} / ${summary.mandatory_total}</span></section>
  <div class="reasoning-grid"><section class="card"><div class="section-kicker">01 / KNOWLEDGE REPRESENTATION</div><h2>Facts and production rules</h2><p class="muted small-copy">Tasks are symbols with attributes. Dependencies form a directed graph. Rules are applied until no new facts can be inferred.</p><div class="rule-list"><div class="rule-row"><span class="rule-id">R0</span><div>A completed prerequisite satisfies the dependency.<code>Completed(t) → Satisfied(t)</code></div></div><div class="rule-row"><span class="rule-id">R1</span><div>A mandatory task must be included in the plan.<code>Mandatory(t) → Required(t)</code></div></div><div class="rule-row"><span class="rule-id">R2</span><div>Required status propagates to prerequisites.<code>Required(t) ∧ Depends(t, p) → Required(p)</code></div></div><div class="rule-row"><span class="rule-id">R3–5</span><div>A task is blocked by a missing time window, a cycle or a blocked prerequisite.<code>NoWindow(t) ∨ CycleMember(t) → Blocked(t)</code><code>Blocked(p) ∧ Depends(t, p) → Blocked(t)</code></div></div></div><div class="activity-rule-list">${(plan.activity_rules||[]).map(r=>`<p class="muted small-copy"><strong>${esc(r.group)}</strong> · ${r.min_gap_days?r.min_gap_days+' day(s) between sessions':'same-day sessions allowed'}</p>`).join('')}</div><div class="facts-box">${plan.knowledge.facts.map(f=>`<span class="fact">${esc(f)}</span>`).join('')}</div></section>
  <section class="card"><div class="section-kicker">02 / LOGICAL INFERENCE</div><h2>How new facts are inferred</h2><p class="muted small-copy">Each inference records its rule and supporting facts. Scheduling a task does not create a Completed fact.</p><div class="inference-list">${plan.knowledge.derivations.map(d=>`<div class="inference-item"><span class="rule-id">${esc(d.rule)}</span> ${esc(d.explanation)}<code>${d.premises.map(esc).join(' ∧ ')} → ${esc(d.conclusion)}</code></div>`).join('')||'<p class="muted">No new facts: the tasks are optional and unblocked.</p>'}</div></section>
  <section class="card search-detail"><div class="section-kicker">03 / STATE-SPACE SEARCH</div><h2>DFS with backtracking and branch-and-bound</h2><p class="muted small-copy">State: task assignments, occupied intervals and daily workloads. Action: place a task in a legal window or leave it unscheduled. Conflicting placements are rejected; an optimistic bound prunes branches that cannot improve the result.</p><div class="search-stats"><div class="search-stat"><strong>${stats.nodes.toLocaleString('en-GB')}</strong><span>states explored</span></div><div class="search-stat"><strong>${stats.bound_prunes.toLocaleString('en-GB')}</strong><span>branches pruned by bound</span></div><div class="search-stat"><strong>${Object.values(stats.rejected).reduce((a,b)=>a+b,0).toLocaleString('en-GB')}</strong><span>conflicting candidates</span></div><div class="search-stat"><strong>${stats.elapsed_ms} ms</strong><span>computation time</span></div></div><p class="muted small-copy">Repeated activities respect minimum calendar-day distances, including matching fixed commitments. Objectives, in order: mandatory tasks → priority points → retained blocks → time preferences → earlier starts. Limits: ${stats.time_limit_seconds} s / ${stats.node_limit.toLocaleString('en-GB')} states.</p><div class="comparison"><div>Greedy baseline: priority + first legal window<strong>${plan.baseline.mandatory_scheduled} / ${summary.mandatory_total} mandatory · ${plan.baseline.priority_points} points</strong></div><div>Symbolic search with backtracking<strong>${summary.mandatory_scheduled} / ${summary.mandatory_total} mandatory · ${summary.priority_points} points</strong></div></div><p class="muted small-copy">The first ${plan.trace.length} search attempts are shown below. This is not the execution order; the final schedule is in the calendar.</p><div class="trace-list">${trace.map(t=>`<div class="trace-item"><span class="trace-label">${t.kind==='try'?'try':'reject'}</span><span>${esc(allTasks().find(x=>x.id===t.task_id)?.title||t.task_id)}</span><span>${esc(t.message)}${t.count>1?` × ${t.count}`:''}</span></div>`).join('')||'<p class="muted small-copy">The initial plan and upper bound completed the search without new placements.</p>'}</div></section></div>`;
}

function renderSettings() {
  const form=$('#settings-form'), settings=state.settings;
  for (const key of ['work_start','work_end','lunch_start','lunch_end','start_date','horizon_days','break_min']) form.elements[key].value=settings[key];
  form.elements.daily_hours.value=settings.daily_limit_min/60;
  form.elements.lunch_enabled.checked=settings.lunch_enabled;
  form.elements.auto_replan.checked=settings.auto_replan;
  $('#weekdays').innerHTML=weekdays.map((day,i)=>`<label><input type="checkbox" name="weekday" value="${i}" ${settings.weekdays.includes(i)?'checked':''}><span>${day}</span></label>`).join('');
}

function openTask(id, inboxNote) {
  if(busy)return;
  const form=$('#task-form'); form.reset();
  const task=allTasks().find(t=>t.id===id);
  if(task?.source_habit)return openHabit(task.source_habit);
  form.elements.id.value=task?.id||uid();
  if(task) for(const key of ['title','duration_min','priority','earliest','deadline','preference','notes','pinned_start','next_action','finish_condition','project_id','lifecycle']) form.elements[key].value=task[key]??'';
  form.elements.mandatory.checked=task?.mandatory??true;
  form.elements.paused.checked=task?.paused??false;
  form.elements.activity_group.value=task?.activity_group||'';
  form.elements.next_action.value=task?.next_action||'';form.elements.finish_condition.value=task?.finish_condition||'';form.elements.project_id.value=task?.project_id||'';form.elements.lifecycle.value=task?.lifecycle||'ready';
  form.elements.min_gap_days.value=task?.min_gap_days??'';
  $('#task-dialog-title').textContent = task ? 'Edit task' : inboxNote ? 'Create task from note' : 'New task';
  $('#inbox-task-help').hidden = !inboxNote;
  form.elements.inbox_id.value = inboxNote?.id || '';
  if (inboxNote) {
    $('.clarify-fields', form).open = true;
    form.elements.title.value = inboxNote.text.length <= 120 ? inboxNote.text : '';
    if (!form.elements.title.value) form.elements.notes.value = inboxNote.text;
  }
  $('#delete-task').hidden=!task; $('#task-form-error').hidden=true;
  const other=state.tasks.filter(t=>t.id!==id);
  $('#dependency-options').innerHTML=other.length?other.map(t=>`<label class="check-label"><input type="checkbox" name="dependency" value="${esc(t.id)}" ${task?.dependencies.includes(t.id)?'checked':''}>${esc(t.title)}${t.status==='done'?' ✓':''}</label>`).join(''):'<div class="dependency-empty">No other tasks yet.</div>';
  $('.advanced-fields').open=Boolean(task?.pinned_start||form.elements.notes.value);
  $('#task-dialog').showModal();
  if (inboxNote) form.elements.title.select();
}

function openEvent(id) {
  if(busy)return;
  const imported=[...(state.google_events||[]),...(state.habit_events||[])].find(e=>e.id===id);
  if(imported?.habit_id){openHabit(imported.habit_id);return;}
  if(imported){
    $('#block-content').innerHTML=`<div class="dialog-heading"><h2>${esc(imported.title)}</h2><button type="button" class="icon-button close-dialog" aria-label="Close">×</button></div><p class="muted">${fmt(imported.start,{day:'numeric',month:'long',hour:'2-digit',minute:'2-digit'})} – ${fmt(imported.end,{day:'numeric',month:'long',hour:'2-digit',minute:'2-digit'})}</p><p class="muted">Imported availability. Edit this event in Google Calendar, then select Sync now. Takt does not modify source meetings.</p>`;
    $('#block-dialog').showModal();return;
  }
  const form=$('#event-form');form.reset();
  const event=state.events.find(e=>e.id===id);
  form.elements.id.value=event?.id||uid();
  for(const key of ['title','start','end']) form.elements[key].value=event?.[key]||'';
  if(!event){form.elements.start.value=`${state.settings.start_date}T12:00`;form.elements.end.value=`${state.settings.start_date}T13:00`;}
  $('#delete-event').hidden=!event;$('#event-form-error').hidden=true;
  $('#event-dialog').showModal();
}

function openBlock(id) {
  const block=state.plan?.blocks.find(b=>b.task_id===id),task=allTasks().find(t=>t.id===id);
  if(!block||!task)return;
  $('#block-content').innerHTML=`<div class="dialog-heading"><div><div class="eyebrow">WHY THIS TIME WAS CHOSEN</div><h2>${esc(block.title)}</h2></div><button type="button" class="icon-button close-dialog" aria-label="Close">×</button></div><div class="block-detail-meta"><span class="detail-chip">${fmt(block.start,{day:'numeric',month:'long'})}</span><span class="detail-chip">${fmt(block.start,{hour:'2-digit',minute:'2-digit'})}–${fmt(block.end,{hour:'2-digit',minute:'2-digit'})}</span><span class="detail-chip">${duration(block.duration_min)}</span></div>${state.plan_outdated?'<p class="notice">This plan is out of date. Rebuild it before pinning a time.</p>':''}<ul class="reasons-list">${block.reasons.map(r=>`<li>${esc(r)}</li>`).join('')}</ul><p class="muted small-copy">These are the verified conditions for this block. They do not imply that every alternative time is impossible.</p><div class="dialog-footer"><button class="text-button" data-edit-from-block="${esc(id)}">Edit task ↗</button><div class="dialog-footer-right"><button class="subtle" data-pin="${esc(id)}" ${state.plan_outdated?'disabled':''}>${task.pinned_start?'Unpin':'◈ Pin time'}</button><button class="primary" data-done-block="${esc(id)}">✓ Done</button></div></div>`;
  $('#block-dialog').showModal();
}

async function updateTask(id, patch, message, dialog) {
  const task=allTasks().find(t=>t.id===id);
  if(task?.source_habit)return mutate('/api/habit-session',{id,patch},message,dialog);
  if(task) await mutate('/api/tasks/save',{item:{...task,...patch}},message,dialog);
}

async function exportCalendar() {
  if(busy)return;
  try {
    const response=await fetch('/api/export.ics');
    if(!response.ok){const data=await response.json();throw new Error(data.error);}
    const url=URL.createObjectURL(await response.blob()),a=document.createElement('a');
    a.href=url;a.download='takt-plan.ics';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
    toast('The .ics file is ready to import into Google Calendar.');
  }catch(error){toast(error.message,true);}
}

document.addEventListener('click',async event=>{
  const button=event.target.closest('button');if(!button)return;
  if(button.classList.contains('close-dialog')){button.closest('dialog')?.close();return;}
  if(button.dataset.view){switchView(button.dataset.view);return;}
  if(button.dataset.list){listView=button.dataset.list;renderTaskList();return;}
  if(busy)return;
  if(button.hasAttribute('data-build-plan'))return buildPlan();
  if(button.dataset.editTask)return openTask(button.dataset.editTask);
  if(button.dataset.event)return openEvent(button.dataset.event);
  if(button.dataset.block)return openBlock(button.dataset.block);
  if(button.dataset.editFromBlock){$('#block-dialog').close();return openTask(button.dataset.editFromBlock);}
  if(button.dataset.pin){
    const id=button.dataset.pin,task=allTasks().find(t=>t.id===id),block=state.plan?.blocks.find(b=>b.task_id===id);
    return updateTask(id,{pinned_start:task.pinned_start?null:block.start},task.pinned_start?'Time unpinned.':'Time pinned.',$('#block-dialog'));
  }
  if(button.dataset.doneBlock)return updateTask(button.dataset.doneBlock,{status:'done',pinned_start:null},'Task completed. Nice work.',$('#block-dialog'));
  if(button.dataset.demo){
    if(await confirmAction('Load this scenario?','Current tasks and events will be replaced. You can download a backup from My rules first.','Load')){
      await mutate('/api/demo',{name:button.dataset.demo},'Demo scenario loaded.');switchView('schedule');
    }
  }
});

$('#add-task-side').addEventListener('click',()=>openTask());
$('#add-event').addEventListener('click',()=>openEvent());
$('#plan-button').addEventListener('click',buildPlan);
$('#export-ics').addEventListener('click',exportCalendar);
$('#settings-export-ics').addEventListener('click',exportCalendar);

$('#task-form').addEventListener('submit',async event=>{
  event.preventDefault();const form=event.currentTarget,f=form.elements,id=f.id.value,existing=allTasks().find(t=>t.id===id);
  const item={id,title:f.title.value,duration_min:Number(f.duration_min.value),priority:Number(f.priority.value),mandatory:f.mandatory.checked,paused:f.paused.checked,next_action:f.next_action.value,finish_condition:f.finish_condition.value,project_id:f.project_id.value,lifecycle:f.lifecycle.value,activity_group:f.activity_group.value,min_gap_days:f.min_gap_days.value===''?null:Number(f.min_gap_days.value),
    earliest:f.earliest.value||null,deadline:f.deadline.value||null,preference:f.preference.value,notes:f.notes.value,pinned_start:f.pinned_start.value||null,
    dependencies:$$('input[name=dependency]:checked',form).map(input=>input.value),status:existing?.status||'todo'};
  const inboxId = f.inbox_id.value || null;
  const message = inboxId ? 'Task added to My Calendar.' : 'Task saved.';
  await mutate('/api/tasks/save',{item,inbox_id:inboxId},message,$('#task-dialog'),'#task-form-error');
});

$('#event-form').addEventListener('submit',async event=>{
  event.preventDefault();const f=event.currentTarget.elements;
  await mutate('/api/events/save',{item:{id:f.id.value,title:f.title.value,start:f.start.value,end:f.end.value}},'Event saved.',$('#event-dialog'),'#event-form-error');
});

$('#delete-task').addEventListener('click',async()=>{
  if(await confirmAction('Delete task?','The task will be removed from the list and schedule. Remove references from dependent tasks first.','Delete'))
    await mutate('/api/tasks/delete',{id:$('#task-form').elements.id.value},'Task deleted.',$('#task-dialog'),'#task-form-error');
});
$('#delete-event').addEventListener('click',async()=>{
  if(await confirmAction('Delete event?','This time will become available for tasks again.','Delete'))
    await mutate('/api/events/delete',{id:$('#event-form').elements.id.value},'Event deleted.',$('#event-dialog'),'#event-form-error');
});

document.addEventListener('change',async event=>{
  const id=event.target.dataset.complete;if(!id)return;
  if(busy){renderTaskList();return;}
  const checked=event.target.checked;
  await updateTask(id,{status:checked?'done':'todo',pinned_start:null},checked?'Task completed. Nice work.':'Task returned to the plan.');
});

$('#settings-form').addEventListener('submit',async event=>{
  event.preventDefault();const form=event.currentTarget,f=form.elements;
  const settings={...state.settings,work_start:f.work_start.value,work_end:f.work_end.value,lunch_start:f.lunch_start.value,lunch_end:f.lunch_end.value,
    lunch_enabled:f.lunch_enabled.checked,weekdays:$$('input[name=weekday]:checked',form).map(input=>Number(input.value)),
    daily_limit_min:Number(f.daily_hours.value)*60,break_min:Number(f.break_min.value),start_date:f.start_date.value,
    horizon_days:Number(f.horizon_days.value),auto_replan:f.auto_replan.checked};
  await mutate('/api/settings',{settings},'Rules saved.');
});

async function moveRange(count) {
  if(busy)return;
  const start_date=count===null?state.server_now.slice(0,10):addDays(state.settings.start_date,count*state.settings.horizon_days);
  await mutate('/api/settings',{settings:{...state.settings,start_date}},'Planning period updated.');
}
$('#prev-range').addEventListener('click',()=>moveRange(-1));$('#next-range').addEventListener('click',()=>moveRange(1));$('#go-today').addEventListener('click',()=>moveRange(null));
$('#start-clean').addEventListener('click',async()=>{
  if(await confirmAction('Start my own plan?','Demo tasks and events will be removed. Then add your own tasks and set your working hours.','Start'))
    await mutate('/api/clear',{},'Make it yours. Add your first task.');
});
$('#import-json').addEventListener('click',()=>$('#import-file').click());
$('#import-file').addEventListener('change',async event=>{
  const file=event.target.files[0];if(!file)return;
  try {
    if(file.size>2*1024*1024)throw new Error('The backup must be no larger than 2 MB.');
    const document=JSON.parse(await file.text());
    if(await confirmAction('Restore this backup?','Current tasks, events and rules will be replaced with the contents of this file.','Restore'))
      await mutate('/api/import',{document},'Backup restored.');
  } catch(error){toast(`Import failed: ${error.message}`,true);}
  event.target.value='';
});

async function init() {
  try {
    state=await request('/api/state');csrf=state.csrf_token;render();
    if(new URLSearchParams(location.search).has('google')){switchView('settings');$('#google-card').scrollIntoView({block:'start'});}
    if((!state.plan||state.plan_outdated)&&state.settings.auto_replan&&!state.google?.connected)await buildPlan();
  }catch(error){$('#global-message').hidden=false;$('#global-message').textContent=`Could not load the app: ${error.message}. Check that the server is running and refresh the page.`;}
}
function renderGoogle(){
  $('#google-card').hidden = Boolean(state.public_demo);
  $('#habits-calendar-link').closest('.settings-card').hidden = Boolean(state.public_demo);
  if (state.public_demo) return;
  const google=state.google||{}, box=$('#google-content');
  $('#google-status').textContent=state.demo_name?'Demo · publishing paused':google.enabled?'Live sync enabled':google.connected?'Connected':google.configured?'Ready to connect':'Setup required';
  $('#google-status').classList.toggle('warning',!google.connected);
  const error=google.last_error?`<p class="notice">${esc(google.last_error)}</p>`:'';
  if(!google.connected){
    box.innerHTML=`${error}<ol class="google-steps"><li>Create a Google Cloud OAuth client for a Web application. <a href="/google-setup" target="_blank" rel="noopener">Open setup guide ↗</a></li><li>Add this exact authorized redirect URI:<code class="redirect-uri">${esc(google.redirect_uri||'http://127.0.0.1:8840/oauth/google/callback')}</code></li><li>Download its JSON file, upload it here, then connect your account.</li></ol><div class="google-actions"><button class="subtle" data-google="upload">${google.configured?'Replace OAuth client JSON':'Upload OAuth client JSON'}</button><button class="primary" data-google="connect" ${google.configured?'':'disabled'}>Connect with Google ↗</button></div><p class="muted small-copy">Sign-in opens in your default browser. Credentials are stored locally; on Windows they are encrypted for your Windows account.</p><div id="google-signin-link"></div>`;
    return;
  }
  const calendars=(google.calendars||[]).filter(c=>c.id!==google.calendar_id);
  box.innerHTML=`${error}<p class="muted small-copy">Choose the calendars that contain your classes and commitments. Their events shape the plan and can be copied into your complete Takt calendar. Takt writes only its own task blocks in a dedicated calendar. Moving a block in Google pins it in Takt; deleting it pauses the task.</p><form id="google-options-form"><div class="google-calendars">${calendars.length?calendars.map(c=>`<label class="check-label"><input type="checkbox" name="google-calendar" value="${esc(c.id)}" ${google.selected_ids.includes(c.id)?'checked':''}>${esc(c.title)}${c.primary?' · primary':''}</label>`).join(''):'<p class="muted">Select Load calendars to read the calendars in your account.</p>'}</div><label class="check-label"><input type="checkbox" name="enabled" ${google.enabled?'checked':''}> Enable live reading and publishing</label><label class="check-label"><input type="checkbox" name="auto_sync" ${google.auto_sync?'checked':''}> Automatically sync every 5 minutes while Takt is running</label><label class="check-label"><input type="checkbox" name="mirror_sources" ${google.mirror_sources!==false?'checked':''}> Include source commitments and fixed routines in the Takt calendar</label><div class="google-actions"><button class="primary" type="submit">Save connection settings</button><button class="subtle" type="button" data-google="calendars">Load calendars</button><button class="subtle" type="button" data-google="sync" ${google.enabled?'':'disabled'}>Sync now</button><button class="danger-text" type="button" data-google="disconnect">Disconnect</button></div></form>${google.calendar_url?`<p><a class="text-button" href="${esc(google.calendar_url)}" target="_blank" rel="noopener">Open Takt calendar in Google ↗</a></p>`:''}<p class="muted small-copy">${google.last_sync?`Last successful sync: ${esc(google.last_sync.replace('T',' '))} Shanghai time.`:'No successful sync yet.'} ${google.last_result?`${google.last_result.created} created, ${google.last_result.updated} updated, ${google.last_result.removed} removed.`:''}</p>${state.demo_name?'<p class="muted small-copy">Demo mode builds a local plan. Select Use this plan to retain all tasks and allow Google publishing.</p>':''}`;
}

async function googleAction(action, body={}){
  if(busy)return;
  setBusy(true);
  try{
    const result=await request(`/api/google/${action}`,{revision:state.revision,...body});
    if(action==='connect'){
      $('#google-signin-link').innerHTML=`<p class="muted">Finish sign-in in your default browser, then return here. If it did not open, <a href="${esc(result.authorization_url)}" target="_blank" rel="noopener noreferrer">open Google sign-in ↗</a>.</p>`;
      toast('Complete Google sign-in in your default browser.');
    }else{state=result;render();toast(action==='sync'?'Google Calendar is up to date.':'Google connection updated.');}
  }catch(error){toast(error.message,true);}
  finally{setBusy(false);}
}

$('#open-settings').addEventListener('click',()=>{switchView('settings');$('#google-card').scrollIntoView({behavior:'smooth',block:'start'});});
$('#why-plan-link').addEventListener('click',()=>switchView('reasoning'));
document.addEventListener('click',async event=>{
  const action=event.target.closest('[data-google]')?.dataset.google;if(!action||busy)return;
  if(action==='upload'){$('#google-client-file').click();return;}
  if(action==='disconnect'&&!await confirmAction('Disconnect Google?','Access will be revoked and the local connection removed. Existing Google events remain in your calendar.','Disconnect'))return;
  await googleAction(action);
});
$('#google-client-file').addEventListener('change',async event=>{
  const file=event.target.files[0];if(!file)return;
  try{
    if(file.size>100000)throw new Error('Select the small OAuth client JSON downloaded from Google Cloud.');
    await googleAction('configure',{client_config:JSON.parse(await file.text())});
  }catch(error){toast(error.message,true);}
  event.target.value='';
});
document.addEventListener('submit',async event=>{
  if(event.target.id!=='google-options-form')return;
  event.preventDefault();
  const form=event.target;
  await googleAction('options',{selected_ids:$$('input[name=google-calendar]:checked',form).map(x=>x.value),enabled:form.elements.enabled.checked,auto_sync:form.elements.auto_sync.checked,mirror_sources:form.elements.mirror_sources.checked});
});

// Reflect background sync and sign-in completed in the default browser.
// Do not replace draft forms or race an active user action.
setInterval(async()=>{
  if(!state||busy||$$('dialog[open]').length||['INPUT','SELECT','TEXTAREA'].includes(document.activeElement?.tagName))return;
  try{
    const fresh=await request('/api/state');
    if(fresh.revision!==state.revision||JSON.stringify(fresh.google)!==JSON.stringify(state.google)||fresh.plan?.generated_at!==state.plan?.generated_at){state=fresh;csrf=fresh.csrf_token;render();}
  }catch(_){/* Keep offline UI intact; show network errors on explicit actions. */}
},15000);
function renderHabits(){
  const habits=state.habits||[];
  $('#habits-list').innerHTML=habits.map(h=>{
    const scheduled=(state.plan?.blocks||[]).filter(b=>b.source_habit===h.id).length;
    const fixed=(state.habit_events||[]).filter(e=>e.habit_id===h.id).length;
    return `<article class="card habit-card"><span class="habit-symbol">${h.kind==='fixed'?'☾':'↻'}</span><div class="habit-card-heading"><h2>${esc(h.title)}</h2><span class="habit-kind">${h.enabled?(h.kind==='fixed'?'Protected routine':'Flexible habit'):'Paused'}</span></div><p class="muted">${h.kind==='fixed'?`Every selected day at ${h.time} · ${duration(h.duration_min)}`:`${h.sessions_per_week} sessions / week · ${duration(h.duration_min)} each`}</p><p class="habit-days">${h.weekdays.map(d=>weekdays[d]).join(' · ')}</p><div class="habit-card-footer"><span>${h.kind==='fixed'?`${fixed} protected blocks`:`${scheduled} sessions in this plan`}</span><button class="text-button" data-edit-habit="${esc(h.id)}">Edit routine ↗</button></div></article>`;
  }).join('')||'<div class="card habit-empty"><span>↻</span><h2>Build a rhythm that feels like you.</h2><p class="muted">Start with sleep, a few gym sessions or time to study. Keep classes in their source calendar.</p></div>';
}

function habitKindFields(){
  const fixed=$('#habit-form').elements.kind.value==='fixed';
  $('#habit-fixed-fields').hidden=!fixed;$('#habit-flex-fields').hidden=fixed;
}

function openHabit(id,preset){
  if(busy)return;
  const form=$('#habit-form');form.reset();
  let habit=state.habits?.find(h=>h.id===id);
  if(!habit){
    habit={id:uid(),title:'',kind:'flexible',enabled:true,duration_min:60,weekdays:[0,1,2,3,4,5,6],time:'23:00',window_start:'09:00',window_end:'21:00',sessions_per_week:3,min_gap_days:1,priority:2,mandatory:true};
    if(preset==='sleep')Object.assign(habit,{title:'Sleep',kind:'fixed',duration_min:480});
    if(preset==='gym')Object.assign(habit,{title:'Gym',sessions_per_week:3,min_gap_days:2,window_start:'07:00',window_end:'22:00'});
    if(preset==='study')Object.assign(habit,{title:'Independent study',weekdays:[0,1,2,3,4],sessions_per_week:5,duration_min:90});
  }
  for(const key of ['id','title','kind','duration_min','time','window_start','window_end','sessions_per_week','min_gap_days','priority'])form.elements[key].value=habit[key];
  form.elements.enabled.checked=habit.enabled;form.elements.mandatory.checked=habit.mandatory;
  $('#habit-weekdays').innerHTML=weekdays.map((d,i)=>`<label><input name="habit_day" type="checkbox" value="${i}" ${habit.weekdays.includes(i)?'checked':''}><span>${d}</span></label>`).join('');
  $('#habit-title').textContent=id?'Edit your habit':'A new habit';$('#delete-habit').hidden=!id;$('#habit-error').hidden=true;
  habitKindFields();$('#habit-dialog').showModal();
}

$('#add-habit').addEventListener('click',()=>openHabit());
$('#habit-form').elements.kind.addEventListener('change',habitKindFields);
document.addEventListener('click',event=>{
  const button=event.target.closest('button');
  if(button?.dataset.editHabit)openHabit(button.dataset.editHabit);
  if(button?.dataset.habitPreset)openHabit(null,button.dataset.habitPreset);
});
$('#habit-form').addEventListener('submit',async event=>{
  event.preventDefault();const form=event.target,f=form.elements;
  const old=state.habits?.find(h=>h.id===f.id.value);
  const item={id:f.id.value,title:f.title.value,kind:f.kind.value,enabled:f.enabled.checked,mandatory:f.mandatory.checked,
    duration_min:Number(f.duration_min.value),priority:Number(f.priority.value),weekdays:$$('input[name=habit_day]:checked',form).map(x=>Number(x.value)),
    time:f.time.value,window_start:f.window_start.value,window_end:f.window_end.value,sessions_per_week:Number(f.sessions_per_week.value),min_gap_days:Number(f.min_gap_days.value),
    activity_group:old?.activity_group===old?.title?f.title.value:(old?.activity_group||f.title.value)};
  await mutate('/api/habits/save',{item},'Your routine is saved.',$('#habit-dialog'),'#habit-error');
});
$('#delete-habit').addEventListener('click',async()=>{
  if(await confirmAction('Remove this routine?','Its future sessions will be removed from the plan. Your source calendar events stay as they are.','Remove'))
    await mutate('/api/habits/delete',{id:$('#habit-form').elements.id.value},'Routine removed.',$('#habit-dialog'),'#habit-error');
});
$('#habits-calendar-link').addEventListener('click',()=>{switchView('settings');$('#google-card').scrollIntoView({block:'start',behavior:'smooth'});});
$('#calendar-range').addEventListener('change',async event=>{
  await mutate('/api/settings',{settings:{...state.settings,horizon_days:Number(event.target.value)}},'Planning horizon updated.');
});
$('#use-plan').addEventListener('click',async()=>{
  if(await confirmAction('Make this your plan?','All current tasks and habits will be kept. If Google publishing is enabled, the next plan will sync to your Takt calendar.','Use this plan'))
    await mutate('/api/use-plan',{},'This is now your personal plan.');
});

function renderInbox(){
  const items = (state.inbox || []).filter(item => item.state !== 'archived');
  const open = items.filter(item => item.state === 'open');
  $('#inbox-count').textContent=open.length||'';
  $('#archive-inbox').hidden = !items.some(item => item.state === 'clarified');
  $('#inbox-list').innerHTML = items.sort((a,b) => b.captured_at.localeCompare(a.captured_at)).map(item => `
    <article class="inbox-item">
      <div><p>${esc(item.text)}</p><small class="muted">${esc(item.captured_at.replace('T',' '))}</small></div>
      <div class="inbox-item-actions">
        ${item.state === 'open'
          ? `<button class="text-button" data-inbox-convert="${esc(item.id)}">Turn into task</button>`
          : '<span class="status-tag">Task created</span>'}
        <button class="icon-button" data-inbox-delete="${esc(item.id)}" aria-label="Remove note">×</button>
      </div>
    </article>`).join('') || '<div class="empty-state">No notes yet. Add a thought in Quick capture.</div>';
  const today=state.server_now.slice(0,10),highlight=state.daily_highlights?.[today],task=highlight&&allTasks().find(t=>t.id===highlight);
  $('#highlight-box').innerHTML=task?`<div class="highlight-task"><strong>${esc(task.title)}</strong><span>${task.next_action?esc(task.next_action):'Add a first step to make this easier to start.'}</span><button class="text-button" data-edit-task="${esc(task.id)}">Open ↗</button></div>`:'<div class="highlight-empty">No highlight yet.<br>Choose one meaningful result.</div>';
  $('#review-inbox-open').textContent=open.length;
  $('#review-projects-open').textContent=allTasks().filter(t=>t.status!=='done'&&t.project_id&&!t.next_action).length;
  $('#review-delayed').textContent=allTasks().filter(t=>t.status!=='done'&&t.lifecycle==='deferred').length;
  const reviews=state.reviews||[];const latest=reviews[reviews.length-1];$('#last-review').textContent=latest?`Last ${latest.kind} review: ${latest.date}`:'No review recorded yet.';
}

$('#inbox-form').addEventListener('submit', async event => {
  event.preventDefault();
  const input = event.currentTarget.elements.text;
  const text = input.value;
  if (await mutate('/api/inbox/save',{item:{text}},'Note added.') && input.value === text) input.value = '';
});
$('#archive-inbox').addEventListener('click', async () => {
  for (const item of state.inbox.filter(item => item.state === 'clarified')) {
    if (!await mutate('/api/inbox/delete',{id:item.id},'Converted note removed.')) break;
  }
});
$('#choose-highlight').addEventListener('click',()=>{const available=allTasks().filter(t=>t.status!=='done'&&t.lifecycle!=='waiting'&&t.lifecycle!=='deferred');if(!available.length)return toast('No ready tasks to highlight.',true);const task=available.sort((a,b)=>b.priority-a.priority)[0];mutate('/api/highlight',{date:state.server_now.slice(0,10),task_id:task.id},'Daily highlight chosen.');});
document.addEventListener('click', event => {
  const button = event.target.closest('button');
  if (button?.dataset.inboxConvert) {
    const note = state.inbox.find(item => item.id === button.dataset.inboxConvert && item.state === 'open');
    if (note) openTask(null, note);
  }
  if (button?.dataset.inboxDelete) mutate('/api/inbox/delete',{id:button.dataset.inboxDelete},'Note removed.');
  if (button?.dataset.review) mutate('/api/review',{kind:button.dataset.review,notes:''},`${button.dataset.review === 'daily' ? 'Daily' : 'Weekly'} review recorded.`);
});

init();
