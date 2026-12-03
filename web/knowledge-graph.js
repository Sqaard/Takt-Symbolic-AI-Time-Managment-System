
'use strict';

(() => {
  const graphView = document.querySelector('#knowledge-view');
  const viewport = document.querySelector('#kg-viewport');
  const columns = document.querySelector('#kg-columns');
  const inspector = document.querySelector('#kg-inspector');
  const search = document.querySelector('#kg-search');
  const canvas = document.querySelector('#kg-edges');
  const ui = {mode:'workspace', selected:'', focused:false, model:null, positions:new Map()};
  const flags = {active:'Active', ready:'Ready', waiting:'Waiting', deferred:'Deferred', needs_clarification:'Needs clarification', done:'Completed'};
  const modes = {
    workspace: {
      columns: [['input','Inbox & projects'],['task','Tasks & habits'],['schedule','Calendar'],['group','GTD boards']],
      help: 'Select a node to highlight its links. Scroll the canvas to explore.'
    },
    rules: {
      columns: [['source','Sources'],['rule','Rules'],['target','Applies to']],
      help: 'Select a rule to read its condition and effect.'
    },
    inference: {
      columns: [['premise','Premises'],['rule','Applied rules'],['result','Inferred facts']],
      help: 'Follow facts through the rule that produced the conclusion.'
    }
  };
  const jediRules = [
    ['Capture',['inbox'],'An unrecorded item needs attention.','Create an Inbox card.','§3.2'],
    ['Split an incoming item',['inbox','projects'],'An item contains several distinct outcomes or actions.','Create linked cards so each can be clarified.','§3.3'],
    ['Specify the next action',['next'],'The user confirms a concrete action.','Make the action eligible for scheduling.','§3.4'],
    ['Track delegated work',['waiting'],'Someone else is responsible for the outcome.','Record the owner and create a follow-up if a time was entered.','§3.4.2'],
    ['Limit next actions',['projects','next'],'A project has reached its next-action limit.','Ask the user to finish or defer an action before adding another.','§3.4.3, §4.1.2'],
    ['Review stored ideas',['someday'],'A stored idea reaches its review date.','Surface the idea for review.','§5.3–5.4'],
    ['Reserve commitments',['calendar'],'A fixed event has a start and an end.','Exclude overlapping slots from task placement.','§3.5.3'],
    ['Protect recovery time',['habits'],'A fixed recovery habit is enabled.','Reserve each occurrence as busy time.','§3.1, §7.1'],
    ['Prefer a deadline reserve',['calendar'],'A task has a deadline and a preferred reserve.','Penalize placements that leave less reserve. Respect the deadline.','§4.1.7'],
    ['Limit work in progress',['next'],'Active actions have reached the work-in-progress limit.','Require the user to finish or release an action before starting another.','§4.3.5'],
    ['Place the prerequisite first',['next','calendar'],'An action depends on a prerequisite or a minimum usable result.','Require completion or an earlier scheduled block for the prerequisite.','§4.1.4'],
    ['Batch small tasks',['batch'],'Short, flexible actions share a context.','Use one bounded calendar block for the batch.','§5.1, §5.8'],
    ['Capture during focus',['inbox'],'New information arrives during Focus.','Store the item in Inbox and surface due reviews after Focus.','§3.7.1'],
  ];
  const allenRules = [
    ['Clarify the input',['inbox'],'An item is captured and needs a decision.','Decide whether action is needed and name the next action.','pp. 23–25, 75–85'],
    ['Do it during processing',['done'],'The next action takes less than two minutes.','Offer completion during clarification.','pp. 25, 82–83'],
    ['Track delegated actions',['waiting'],'Someone else owns the next action.','Place the item in Waiting for.','pp. 25–26, 83–84'],
    ['Define a project',['projects','next'],'An outcome needs more than one action.','Track the project and define its next action.','pp. 24–26, 85–87'],
    ['Store items for later',['someday','reference','tickler','trash'],'No action is due now.','Store the item by purpose or discard it.','pp. 24, 28–30, 101–107'],
    ['Use the calendar',['calendar'],'The action or information belongs to a specific date.','Store it with that date or a reserved time.','pp. 27–28, 88–89'],
  ];
  const inferenceRules = {
    R0:'Completed(t) → Satisfied(t)',
    R1:'Mandatory(t) → Required(t)',
    R2:'Required(t) + dependency → Required(prerequisite)',
    R3:'NoWindow(t) → Blocked(t)',
    R4:'CycleMember(t) → Blocked(t)',
    R5:'Blocked(prerequisite) + dependency → Blocked(t)',
  };

  function createGraph() {
    const nodes = new Map();
    const links = [];
    return {
      nodes, links,
      add(node) { nodes.set(node.id, node); },
      link(from,to,label) {
        if (from !== to && nodes.has(from) && nodes.has(to)) links.push({from,to,label});
      },
    };
  }

  const key = (type,id) => type + '/' + id;
  const factParts = value => /^([^(]+)\(([^)]+)\)$/.exec(value);
  const row = (name,value) => value === undefined || value === null || value === '' ? null : [name,String(value)];
  const list = values => values.filter(Boolean);
  const dateTime = value => value?.replace('T',' ');
  const range = (start,end) => dateTime(start) + ' – ' + (start.slice(0,10) === end.slice(0,10) ? end.slice(11) : dateTime(end));

  function buildWorkspace(data) {
    const graph = createGraph();
    const currentPlan = !data.plan_outdated && data.plan;
    const reasoned = new Set((currentPlan?.knowledge?.facts || []).map(value => factParts(value)?.[2]));
    const tasks = [...data.tasks, ...(data.habit_tasks || [])];
    const todos = new Map(tasks.map(task => [task.id,task]));
    const groups = window.taskGraph.boardNames;
    const board = data.board?.cards || {};
    const entries = new Map(data.inbox.map(card => [card.id,card]));
    const groupsUsed = new Set(Object.values(board).map(meta => meta.group));
    for (const group of groupsUsed) {
      graph.add({id:key('group',group), lane:'group', kind:'GTD board', name:groups[group][0], body:groups[group][1],
        actions:[{label:'Open board',kind:'board',id:group}]});
    }
    for (const [id,card] of entries) {
      const meta = board[id];
      if (!meta) continue;
      const project = meta.group === 'projects';
      graph.add({id:key('card',id), lane:'input', kind:project?'Project':'Card', name:card.text,
        body:meta.reason, detail:list([row('Board',groups[meta.group][0]),row('Next action',meta.action),
          row('Owner',meta.owner),row('Review date',meta.review_on)]),
        actions:[{label:'Open card', kind:'card', id}]});
    }
    for (const task of tasks) {
      const completed = task.status === 'done';
      const lifecycle = completed ? 'Completed' : task.paused ? 'Paused' : flags[task.lifecycle] || 'Ready';
      graph.add({id:key('task',task.id), lane:'task', kind:task.source_habit?'Habit session':'Task', name:task.title,
        detail:list([row('Status',lifecycle),row('Duration',duration(task.duration_min)),
          row('Priority',priorities[task.priority]),row('Deadline',dateTime(task.deadline)),row('Starts after',dateTime(task.earliest)),
          row('Next action',task.next_action),row('Done means',task.finish_condition)]),
        tag:lifecycle, actions:list([{label:'Open task',kind:'task',id:task.id},
          reasoned.has(task.id) && {label:'Show planner inferences',kind:'inference',id:task.id}])});
    }
    for (const habit of data.habits || []) {
      graph.add({id:key('habit',habit.id),lane:'task',kind:'Habit',name:habit.title,
        detail:list([row('Type', habit.kind === 'fixed'?'Protected routine':'Flexible habit'),row('Status',habit.enabled?'Enabled':'Paused'),
          row('Duration',duration(habit.duration_min))]),actions:[{label:'Open habit',kind:'habit',id:habit.id}]});
    }
    const events = [
      ['Local', data.events], ['Google Calendar', data.google_events || []], ['Habit', data.habit_events || []]
    ];
    const eventKeys = new Map();
    for (const [source,collection] of events) {
      for (const event of collection) {
        const id = key('event',source + '/' + event.id);
        eventKeys.set(event.id, id);
        graph.add({id,lane:'schedule',kind:source === 'Habit'?'Protected time':'Commitment',name:event.title,
          detail:[row('When',range(event.start,event.end)),row('Source',source)], actions:[{label:'Open event',kind:'event',id:event.id}]});
        if (event.habit_id) graph.link(key('habit',event.habit_id),id,'protects time');
      }
    }
    for (const block of currentPlan?.blocks || []) {
      const id = key('block',block.task_id);
      const when = range(block.start,block.end);
      graph.add({id,lane:'schedule',kind:'Calendar block',name:todos.get(block.task_id)?.title || block.title,
        tag:when, detail:[row('When',when)], reasons:block.reasons,
        actions:[{label:'Open time block',kind:'block',id:block.task_id}]});
      graph.link(key('task',block.task_id),id,'scheduled in');
    }
    for (const item of currentPlan?.unscheduled || []) {
      const id = key('unscheduled',item.task_id);
      graph.add({id,lane:'schedule',kind:'Unscheduled',name:item.title,body:item.reason});
      graph.link(key('task',item.task_id),id,'has no assignment');
    }
    for (const [id,meta] of Object.entries(board)) {
      const card = key('card',id);
      graph.link(card,key('group',meta.group),'in board');
      if (meta.parent_id) graph.link(key('card',meta.parent_id),card,'has linked card');
      if (meta.task_id) graph.link(card,key('task',meta.task_id),
        meta.group === 'waiting'?'tracked by':meta.group === 'batch'?'included in batch':'linked to task');
      if (meta.event_id) graph.link(card,eventKeys.get(meta.event_id),'linked to event');
      if (meta.depends_card) graph.link(card,key('card',meta.depends_card),'depends on');
    }
    for (const task of tasks) {
      const taskKey = key('task',task.id);
      for (const id of task.dependencies) graph.link(taskKey,key('task',id),'depends on');
      if (task.project_id) {
        const project = key('card',task.project_id);
        if (!entries.has(task.project_id)) graph.add({id:project,lane:'input',kind:'Project',name:task.project_id});
        graph.link(project,taskKey,'has action');
      }
      if (task.source_habit) graph.link(key('habit',task.source_habit),taskKey,'has session');
    }
    return graph;
  }

  function buildRules() {
    const graph = createGraph();
    const groups = window.taskGraph.boardNames;
    graph.add({id:'allen',lane:'source',kind:'Book',name:'Getting Things Done',body:'David Allen'});
    graph.add({id:'jedi',lane:'source',kind:'Book',name:'Jedi Techniques',body:'Maxim Dorofeev'});
    const books = [['jedi',jediRules],['allen',allenRules]];
    for (const [source,rules] of books) {
      rules.forEach(([name,targets,condition,effect,reference], index) => {
        const id = key(source,index+1);
        graph.add({id,lane:'rule',kind:'Rule',name,detail:[row('Condition',condition),row('Effect',effect),row('Source',reference)]});
        graph.link(source,id,'source for');
        for (const target of targets) {
          if (!graph.nodes.has(target)) {
            const [name,body] = groups[target] || ['Habits','Protected routines and recurring sessions'];
            graph.add({id:target,lane:'target',kind:'Area',name,body});
          }
          graph.link(id,target,'applies to');
        }
      });
    }
    return graph;
  }

  function buildInferences(data) {
    const graph = createGraph();
    const kb = data.plan?.knowledge;
    if (!kb || data.plan_outdated) return graph;
    const tasks = new Map([...data.tasks,...(data.habit_tasks || [])].map(task => [task.id,task.title]));
    const inferred = new Set(kb.derivations.map(item => item.conclusion));
    for (const value of kb.facts) {
      const match = factParts(value);
      if (!match) continue;
      const [,predicate,id] = match;
      const name = tasks.get(id) || id;
      graph.add({id:value,lane:inferred.has(value)?'result':'premise',kind:'Fact',name:predicate,
        body:name,detail:[row('Expression',value),row('Task',name)],taskId:id});
    }
    kb.derivations.forEach((derivation,index) => {
      const id = key('derivation',index);
      graph.add({id,lane:'rule',kind:'Rule application',name:derivation.rule,body:derivation.explanation,
        detail:[row('Rule',inferenceRules[derivation.rule]),row('Conclusion',derivation.conclusion)]});
      for (const premise of derivation.premises) graph.link(premise,id,'premise for');
      graph.link(id,derivation.conclusion,'infers');
    });
    return graph;
  }

  function adjacent(id) {
    return ui.model.links.filter(link => link.from === id || link.to === id);
  }

  function visibleGraph() {
    const query = search.value.trim().toLocaleLowerCase();
    const nodes = [...ui.model.nodes.values()];
    if (!query && !ui.focused) return nodes;
    const matches = new Set(ui.focused ? [ui.selected] : nodes.filter(node => {
      return [node.name,node.kind,node.body,...(node.detail || []).map(item => item[1])]
        .some(value => value?.toLocaleLowerCase().includes(query));
    }).map(node => node.id));
    const visible = new Set(matches);
    for (const link of ui.model.links) {
      if (matches.has(link.from) || matches.has(link.to)) {visible.add(link.from);visible.add(link.to);}
    }
    return nodes.filter(node=>visible.has(node.id));
  }

  function setSelection(id, moveFocus = false) {
    ui.selected = id;
    if (ui.focused) draw(activeState);
    else paintSelection();
    if (moveFocus) {
      const element = ui.positions.get(id);
      element?.scrollIntoView({block:'nearest',inline:'nearest'});
      element?.focus({preventScroll:true});
    }
  }

  function paintSelection() {
    for (const [id,element] of ui.positions) element.setAttribute('aria-pressed',String(id === ui.selected));
    const node = ui.model.nodes.get(ui.selected);
    if (!node) {
      inspector.innerHTML = '<h2>Node details</h2><p class="muted">Select a task, card, event or rule to inspect its links.</p>';
      scheduleDraw();
      return;
    }
    const relations = adjacent(node.id);
    const ordered = relations.map(({from,to,label}) => ({
      node:ui.model.nodes.get(from === node.id ? to : from), label, incoming: to === node.id
    }));
    const parts = [
      '<p class="kg-node-kind">' + esc(node.kind) + '</p><h2>' + esc(node.name) + '</h2>',
      node.body && '<p class="muted">' + esc(node.body) + '</p>',
      node.detail?.length && '<dl>' + node.detail.map(([name,value])=>'<dt>'+esc(name)+'</dt><dd>'+esc(value)+'</dd>').join('') + '</dl>',
      node.reasons?.length && '<h3>Planner checks</h3><ul>' + node.reasons.map(reason=>'<li>'+esc(reason)+'</li>').join('') + '</ul>',
      '<div class="kg-actions">' + (node.actions || []).map(action=>'<button type="button" class="subtle" data-kg-open="' +
        esc(action.kind) + '" data-kg-id="' + esc(action.id) + '">' + esc(action.label) + '</button>').join('') +
        (relations.length ? '<button type="button" class="subtle" id="kg-focus-toggle">'+ (ui.focused?'Show full graph':'Show connected') + '</button>':'') + '</div>',
      ordered.length ? '<h3>Relationships</h3><ul class="kg-links">' + ordered.map(rel =>
        '<li><button type="button" class="kg-link" data-kg-pick="' + esc(rel.node.id) + '"><span>' +
          (rel.incoming?'← ':'→ ') + esc(rel.label) + '</span><strong>' + esc(rel.node.name) + '</strong></button></li>').join('') + '</ul>' :
        '<p class="muted">This node has no recorded links.</p>',
    ];
    inspector.innerHTML = parts.filter(Boolean).join('');
    scheduleDraw();
  }

  let activeState;
  function draw(data) {
    const visible = visibleGraph();
    const ids = new Set(visible.map(node=>node.id));
    if (ui.selected && !ids.has(ui.selected)) ui.selected = '';
    const empty = document.querySelector('#kg-empty');
    empty.hidden = Boolean(visible.length);
    empty.textContent = search.value.trim() ? 'No nodes match your search.' : ui.mode === 'inference'
      ? 'Build or refresh the plan to inspect its inferred facts.' : 'Add a task, commitment or Inbox card to populate the graph.';
    columns.innerHTML = visible.length ? modes[ui.mode].columns.map(([lane,label]) => {
      const nodes = visible.filter(node=>node.lane === lane);
      if (!nodes.length) return '';
      return '<section class="kg-column"><h2>'+esc(label)+'</h2>' + nodes.map(node =>
        '<button class="kg-node" type="button" data-kg-pick="'+esc(node.id)+'" data-lane="'+lane+'" aria-pressed="false">' +
        '<span class="kg-node-kind">'+esc(node.kind)+'</span><strong>'+esc(node.name)+'</strong>' +
        (node.tag || (ui.mode === 'inference' && node.body) ? '<small>'+esc(node.tag || node.body)+'</small>':'') +
        '</button>').join('') + '</section>';
    }).join(''):'';
    ui.positions = new Map([...columns.querySelectorAll('[data-kg-pick]')].map(node=>[node.dataset.kgPick,node]));
    document.querySelector('#kg-help').textContent = modes[ui.mode].help;
    const stale = document.querySelector('#kg-stale');
    stale.hidden = ui.mode === 'rules' || (data.plan && !data.plan_outdated);
    document.querySelector('#kg-stale-text').textContent = data.plan_outdated
      ? 'Build a new plan to refresh calendar assignments and planner inferences.'
      : 'Build a plan to see calendar assignments and planner inferences.';
    for (const button of graphView.querySelectorAll('[data-kg-mode]')) {
      const active = button.dataset.kgMode === ui.mode;
      button.classList.toggle('active',active);
      button.setAttribute('aria-pressed',String(active));
    }
    paintSelection();
  }

  function render(data) {
    if (graphView.hidden || !data) return;
    activeState = data;
    ui.model = ui.mode === 'rules' ? buildRules() : ui.mode === 'inference' ? buildInferences(data) : buildWorkspace(data);
    if (ui.selected && !ui.model.nodes.has(ui.selected)) {
      ui.selected = '';
      ui.focused = false;
    }
    draw(data);
  }

  function changeMode(mode, taskId) {
    ui.mode = mode;
    ui.selected = '';
    ui.focused = false;
    search.value = '';
    viewport.scrollTo(0,0);
    render(activeState);
    if (taskId) {
      const preferred = ['Blocked','Satisfied','Required'].map(predicate=>ui.model.nodes.get(predicate+'('+taskId+')')).find(Boolean);
      const fact = preferred || [...ui.model.nodes.values()].find(node => node.taskId === taskId);
      if (fact) setSelection(fact.id,true);
    }
  }

  let frame;
  function scheduleDraw() {
    if (frame) cancelAnimationFrame(frame);
    frame = requestAnimationFrame(drawEdges);
  }

  function drawEdges() {
    const width = viewport.clientWidth;
    const height = viewport.clientHeight;
    if (!width || !height) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = width * ratio;
    canvas.height = height * ratio;
    canvas.style.width = width + 'px';
    canvas.style.height = height + 'px';
    canvas.style.transform = 'translate('+viewport.scrollLeft+'px,'+viewport.scrollTop+'px)';
    const context = canvas.getContext('2d');
    context.scale(ratio,ratio);
    const origin = viewport.getBoundingClientRect();
    for (const link of ui.model.links) {
      const first = ui.positions.get(link.from), second = ui.positions.get(link.to);
      if (!first || !second) continue;
      const from = first.getBoundingClientRect(), to = second.getBoundingClientRect();
      const x1 = from.right - origin.left, y1 = from.top + from.height / 2 - origin.top;
      const x2 = to.left - origin.left, y2 = to.top + to.height / 2 - origin.top;
      if (Math.max(y1,y2) < 0 || Math.min(y1,y2) > height || Math.max(x1,x2) < 0 || Math.min(x1,x2) > width) continue;
      const sameLane = first.parentElement === second.parentElement;
      const selected = link.from === ui.selected || link.to === ui.selected;
      const directedRight = x1 < x2;
      const start = sameLane || directedRight ? x1 : from.left - origin.left;
      const end = sameLane ? to.right-origin.left : directedRight ? x2 : to.right-origin.left;
      const curve = sameLane ? Math.max(start,end)+16 : (start+end)/2;
      context.beginPath();
      context.lineWidth = selected ? 2.2 : 1.25;
      context.strokeStyle = selected ? '#0065d8' : ui.selected ? '#e3e8ef' : '#afbed3';
      context.moveTo(start,y1);
      context.bezierCurveTo(curve,y1,curve,y2,end,y2);
      context.stroke();
      const arrow = sameLane || !directedRight ? 6 : -6;
      context.fillStyle = context.strokeStyle;
      context.beginPath();
      context.moveTo(end,y2);
      context.lineTo(end+arrow,y2-3);
      context.lineTo(end+arrow,y2+3);
      context.closePath();
      context.fill();
    }
  }

  viewport.addEventListener('scroll',scheduleDraw,{passive:true});
  new ResizeObserver(scheduleDraw).observe(viewport);
  search.addEventListener('input',() => {
    ui.focused = false;
    draw(activeState);
    viewport.scrollTo(0,0);
  });
  graphView.addEventListener('click',event => {
    const button = event.target.closest('button');
    if (!button) return;
    const {kgMode,kgPick,kgOpen,kgId} = button.dataset;
    if (kgMode) changeMode(kgMode);
    if (kgPick) {
      if (!ui.positions.has(kgPick)) { search.value = ''; ui.focused = true; }
      setSelection(kgPick, !columns.contains(button));
    }
    if (button.id === 'kg-focus-toggle') {
      ui.focused = !ui.focused;
      if (!ui.focused) search.value = '';
      draw(activeState);
    }
    if (kgOpen === 'card') {
      switchView('inbox');
      window.taskGraph.select(state.board.cards[kgId]?.group);
      window.taskGraph.openCard(kgId);
    }
    if (kgOpen === 'board') {switchView('inbox');window.taskGraph.select(kgId);}
    if (kgOpen === 'task') openTask(kgId);
    if (kgOpen === 'event') openEvent(kgId);
    if (kgOpen === 'habit') openHabit(kgId);
    if (kgOpen === 'block') openBlock(kgId);
    if (kgOpen === 'inference') changeMode('inference',kgId);
  });

  window.knowledgeGraph = {render};
  if (state && !graphView.hidden) render(state);
})();
