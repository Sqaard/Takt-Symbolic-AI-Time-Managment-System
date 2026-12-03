
'use strict';

(() => {
  const q = selector => document.querySelector(selector);
  const boardNames = {
    inbox: ['Inbox', 'Capture first. Clarify a note when you are ready.'],
    next: ['Next actions', 'Confirmed actions available to the planner.'],
    projects: ['Projects', 'Outcomes that need several steps. Open a project to add its next action.'],
    waiting: ['Waiting for', 'Track results owed by someone else and your follow-ups.'],
    someday: ['Someday / Maybe', 'Ideas and optional commitments. Review dates bring them back into view.'],
    reference: ['Reference', 'Keep material that may be useful later.'],
    batch: ['Small tasks', 'Schedule one block for compatible, non-urgent actions.'],
    calendar: ['Calendar', 'Fixed commitments and information for a specific day.'],
    tickler: ['Tickler', 'Bring an item back for review on a chosen date.'],
    done: ['Done', 'Completed actions.'],
    trash: ['Trash', 'Discarded notes you can still recover.'],
  };
  const media = new Set(['image/png','image/jpeg','image/webp','image/gif','image/avif',
    'video/mp4','video/webm','video/ogg','video/quicktime']);
  const local = { group: 'inbox', scale: 1, selected: '', pointer: null };
  const cardDialog = q('#graph-card-dialog');
  const router = q('#graph-route-form');
  const routeDialog = q('#graph-route-dialog');
  const analyzeButton = q('#graph-analyze');
  const extractionStatus = q('#graph-extraction-status');
  let routeSession = 0;
  const viewport = q('#graph-scroll');
  const graph = q('#graph-surface');
  const fileEndpoint = file => '/api/attachment/' + encodeURIComponent(file.id);
  const call = (op, body, message, dialog, error) =>
    mutate('/api/board/' + op, body, message, dialog, error);
  const getCard = id => state.inbox.find(card => card.id === id);
  const getMeta = id => state.board.cards[id];
  const asTime = value => value.replace('T', ' ');
  const asGroup = id => getMeta(id).group;
  const findTask = id => state.tasks.find(task => task.id === id);
  const mediaFor = id => state.attachments.filter(file => file.card_id === id);

  function select(group) {
    if (!boardNames[group]) return;
    local.group = group;
    if (state) render(state);
    viewport.scrollTo(0, 0);
  }

  function layout() {
    const items = [...graph.querySelectorAll('.graph-sticky')];
    const farX = Math.max(900, ...items.map(el => Number(el.dataset.x) + 350));
    const farY = Math.max(440, ...items.map(el => Number(el.dataset.y) + 250));
    graph.style.width = farX + 'px';
    graph.style.height = farY + 'px';
    graph.style.transform = 'scale(' + local.scale + ')';
    q('#graph-world').style.width = Math.ceil(farX * local.scale) + 'px';
    q('#graph-world').style.height = Math.ceil(farY * local.scale) + 'px';
    q('#graph-zoom-reset').textContent = Math.round(local.scale * 100) + '%';
  }

  function sticky(card, index) {
    const m = getMeta(card.id);
    const x = m.x ?? 24 + index % 3 * 290;
    const y = m.y ?? 24 + Math.floor(index / 3) * 195;
    const files = mediaFor(card.id);
    const cover = files.find(file => media.has(file.mime) && file.mime.startsWith('image/'));
    const planned = m.event || m.plan;
    const date = m.review_on && (m.review_on <= state.server_now.slice(0,10) ? 'Due · ' : '') + m.review_on;
    const status = [planned && asTime(planned.start), date, files.length && (files.length + (files.length === 1 ? ' file' : ' files'))].filter(Boolean);
    const assisted = m.group === 'inbox' && state.inbox_extraction;
    const quick = assisted ? 'Auto-clarify' : m.group === 'inbox' ? 'Clarify' : 'Open';
    const quickAction = assisted ? 'graph-analyze' : m.group === 'inbox' ? 'graph-route' : 'graph-open';
    return '<article class="graph-sticky" data-id="' + esc(card.id) + '" data-x="' + x + '" data-y="' + y + '" style="left:' + x + 'px;top:' + y + 'px">' +
      '<div class="graph-handle"><button type="button" class="graph-grip" aria-label="Move note ' + esc(card.text) + '" title="Drag or use arrow keys to move">⠿</button><span>' + esc(boardNames[m.group][0]) + '</span></div>' +
      '<button type="button" data-graph-open="' + esc(card.id) + '" class="graph-note-text">' + esc(card.text) + '</button>' +
      (cover ? '<img class="graph-thumbnail" alt="" src="' + fileEndpoint(cover) + '" loading="lazy">' : '') +
      (status.length ? '<div class="graph-note-meta">' + status.map(esc).join(' · ') + '</div>' : '') +
      '<button type="button" class="text-button graph-note-button" data-' + quickAction + '="' + esc(card.id) + '">' + quick + '</button></article>';
  }

  function render(current) {
    if (!current?.board) return;
    drawCalendarNotes(current);
    if (q('#inbox-view').hidden || local.pointer) return;
    const due = current.server_now.slice(0,10);
    const ids = Object.entries(current.board.cards);
    const button = ([id, [name]]) => {
      const count = ids.filter(([, m]) => m.group === id).length;
      const ready = ids.filter(([, m]) => m.group === id && m.review_on && m.review_on <= due).length;
      const active = id === local.group;
      return '<button type="button" class="graph-destination" data-graph-group="' + id + '" aria-pressed="' + active + '">' +
        esc(name) + ' <span>' + count + '</span>' + (ready ? ' <strong aria-label="' + ready + ' due">' + ready + ' due</strong>' : '') + '</button>';
    };
    q('#graph-origin').innerHTML = button(['inbox', boardNames.inbox]);
    q('#graph-destinations').innerHTML = Object.entries(boardNames).filter(([id]) => id !== 'inbox').map(button).join('');
    q('#graph-board-title').textContent = boardNames[local.group][0];
    q('#graph-board-description').textContent = boardNames[local.group][1];
    graph.dataset.board = local.group;
    const shown = current.inbox.filter(card => getMeta(card.id)?.group === local.group);
    graph.innerHTML = shown.map(sticky).join('') || '<p class="graph-empty">No cards on this board yet.</p>';
    drawLinks(shown);
    const focus = q('#graph-focus');
    focus.hidden = !current.board.focus;
    focus.innerHTML = current.board.focus ? '<span><strong>Focus</strong> · ' + esc(getCard(current.board.focus)?.text) +
      '</span><button class="text-button" type="button" data-graph-stop>End focus</button>' : '';
    const review = q('#graph-due');
    const dueCards = current.inbox.filter(card => {
      const m = getMeta(card.id);
      return !current.board.focus && ['tickler','someday','waiting'].includes(m.group) && m.review_on && m.review_on <= due;
    });
    review.hidden = !dueCards.length;
    review.innerHTML = dueCards.length ? '<strong>Ready to review</strong>' + dueCards.map(card =>
      '<button type="button" class="text-button" data-graph-open="' + esc(card.id) + '">' + esc(card.text) + '</button>').join('') : '';
    q('#graph-engage').hidden = local.group !== 'next';
    layout();
  }

  function drawLinks(cards) {
    const elements = new Map([...graph.querySelectorAll('.graph-sticky')].map(el => [el.dataset.id, el]));
    for (const card of cards) {
      const meta = getMeta(card.id);
      for (const related of new Set([meta.parent_id, meta.depends_card])) {
        const from = elements.get(related), to = elements.get(card.id);
        if (!from || !to || from === to) continue;
        const x = Number(from.dataset.x) + 125;
        const y = Number(from.dataset.y) + 55;
        const dx = Number(to.dataset.x) + 125 - x;
        const dy = Number(to.dataset.y) + 55 - y;
        const line = document.createElement('span');
        line.className = 'graph-link';
        line.setAttribute('aria-hidden','true');
        Object.assign(line.style,{left:x+'px',top:y+'px',width:Math.hypot(dx,dy)+'px',transform:'rotate('+Math.atan2(dy,dx)+'rad)'});
        graph.prepend(line);
      }
    }
  }

  function drawCalendarNotes(current) {
    const container = q('#graph-calendar-notes');
    const start = current.settings.start_date;
    const end = addDays(start, current.settings.horizon_days);
    const notes = current.inbox.filter(card => {
      const meta = getMeta(card.id);
      return meta.group === 'calendar' && !meta.event && meta.review_on >= start && meta.review_on < end;
    });
    container.hidden = notes.length === 0;
    container.innerHTML = notes.map(card => '<button type="button" class="text-button" data-graph-visible-card="' +
      esc(card.id) + '">' + esc(getMeta(card.id).review_on) + ' · ' + esc(card.text) + '</button>').join('');
  }

  function relatedCards(id) {
    const meta = getMeta(id);
    const ids = [meta.parent_id, meta.depends_card];
    const children = state.inbox.filter(card => getMeta(card.id).parent_id === id);
    return [...new Set([...ids, ...children.map(card => card.id)])].filter(key => key && getCard(key));
  }

  function refreshCard(id) {
    const meta = getMeta(id);
    const attachments = mediaFor(id);
    const links = relatedCards(id);
    q('#graph-card-reason').textContent = meta.reason;
    const task = findTask(meta.task_id);
    const details = [meta.action, meta.owner && ('Waiting for ' + meta.owner), meta.review_on && ('Date ' + meta.review_on),
      meta.plan && ('Planned ' + asTime(meta.plan.start)), meta.event && ('Commitment ' + asTime(meta.event.start))].filter(Boolean);
    q('#graph-card-links').innerHTML = details.map(detail=>'<p>' + esc(detail) + '</p>').join('') +
      links.map(link=>'<button type="button" class="text-button" data-graph-open="' + esc(link) + '">' +
        esc(getCard(link).text) + '</button>').join('') +
      (task ? '<button type="button" class="text-button" data-graph-edit-task="' + esc(task.id) + '">Open calendar task</button>' : '');
    q('#graph-attachments').innerHTML = attachments.map(file => {
      const url = fileEndpoint(file);
      const preview = media.has(file.mime) ? (file.mime.startsWith('image/') ?
        '<img alt="' + esc(file.name) + '" src="' + url + '">' : '<video controls preload="metadata" src="' + url + '"></video>') : '';
      return '<figure class="graph-attachment">' + preview + '<figcaption><a href="' + url + '?download=1">' +
        esc(file.name) + '</a><button type="button" class="text-button" data-graph-delete-file="' + esc(file.id) + '">Remove</button></figcaption></figure>';
    }).join('');
    const action = (op,label) => '<button type="button" class="subtle" data-graph-action="' + op + '">' + label + '</button>';
    q('#graph-card-actions').innerHTML = action('clarify', meta.group === 'inbox' ? 'Clarify' : 'Reclassify') +
      action('split',meta.group === 'projects' ? 'Add next action' : 'Split into another card') +
      (meta.group !== 'inbox' ? action('return','Back to Inbox') : '') +
      (meta.group === 'batch' && !task ? action('batch','Schedule batch') : '') +
      (meta.group === 'next' ? action('focus',state.board.focus === id ? 'End focus' : 'Start focus') : '') +
      (state.board.active.includes(id) ? action('release','Release work in progress') : '') +
      (['next','batch'].includes(meta.group) ? action('done','Mark done') : '');
  }

  function openCard(id) {
    const card = getCard(id);
    if (!card) return;
    local.selected = id;
    const form = q('#graph-card-form');
    form.elements.text.value = card.text;
    form.elements.notes.value = card.notes;
    refreshCard(id);
    if (!cardDialog.open) cardDialog.showModal();
  }

  function routeFacts() {
    const f = router.elements;
    const yes = f.actionable.value === 'yes';
    const kind = f.kind.value;
    const active = yes && ['next','batch'].includes(kind);
    return {
      actionable: yes, keep: f.keep.value, project: yes && kind === 'project',
      delegated: yes && kind === 'waiting', fixed: yes && kind === 'fixed',
      batch: yes && kind === 'batch', review_on: f.review_on.value, owner: f.owner.value,
      action: active ? f.action.value : '', minutes: Number(f.minutes.value),
      done_now: kind === 'next' && f.done_now.checked, follow_up: f.follow_up.value,
      start: f.start.value, end: f.end.value, context: kind === 'batch' ? f.context.value : f.action_context.value,
      depends_card: f.depends_card.value, energy: Number(f.energy.value), priority: Number(f.priority.value),
      deadline: kind === 'next' ? f.deadline.value : '', day: kind === 'next' ? f.day.value : '',
      buffer_min: Number(f.buffer_min.value), mandatory: f.mandatory.checked,
    };
  }

  function updateRouter() {
    const f = router.elements;
    const yes = f.actionable.value === 'yes', no = f.actionable.value === 'no';
    const kind = f.kind.value;
    const fast = yes && kind === 'next' && Number(f.minutes.value) === 1;
    const groups = {inactive:no, active:yes, review_date:no && ['someday','tickler','calendar'].includes(f.keep.value),
      action:yes && ['next','batch'].includes(kind), fast, next:yes && kind==='next' && !(fast && f.done_now.checked),
      waiting:yes && kind==='waiting', fixed:yes && kind==='fixed', batch:yes && kind==='batch'};
    for (const section of router.querySelectorAll('[data-route]')) section.hidden = !groups[section.dataset.route];
    for (const control of [...router.elements]) {
      if (control.closest('[data-route]')) control.disabled = Boolean(control.closest('[hidden]'));
    }
    f.minutes.max = kind === 'batch' ? 15 : 720;
    const destination = no ? f.keep.value : yes ? (fast && f.done_now.checked ? 'done'
      : kind === 'fixed' ? 'calendar' : kind === 'project' ? 'projects' : kind) : '';
    q('#graph-route-preview').textContent = fast && !f.done_now.checked ?
      'GTD suggests doing this during processing. You can also keep it as a next action.' :
      destination ? 'Destination · ' + boardNames[destination][0] : '';
    return destination;
  }

  function openRoute(id, destination) {
    const card = getCard(id);
    if (!card) return;
    if (cardDialog.open) cardDialog.close();
    local.selected = id;
    routeSession += 1;
    router.reset();
    router.querySelector('.graph-route-options').open = false;
    const m = getMeta(id);
    const f = router.elements;
    f.action.value = m.action || card.text.slice(0,240);
    f.minutes.value = m.minutes || (destination === 'batch' ? 10 : 30);
    f.owner.value = m.owner || '';
    f.context.value = m.context || '';
    f.action_context.value = m.context || '';
    f.energy.value = m.energy || 2;
    const currentTask = findTask(m.task_id);
    f.priority.value = currentTask?.priority || 2;
    f.buffer_min.value = currentTask?.deadline_buffer_min || 0;
    if (currentTask?.deadline) f.deadline.value = currentTask.deadline;
    if (currentTask) f.mandatory.checked = currentTask.mandatory;
    if (m.event) { f.start.value = m.event.start; f.end.value = m.event.end; }
    f.review_on.value = m.review_on || '';
    const otherCards = state.inbox.filter(note => note.id !== id && findTask(getMeta(note.id).task_id)
      && !['waiting','batch'].includes(asGroup(note.id)));
    f.depends_card.innerHTML = '<option value="">None</option>' + otherCards.map(note =>
      '<option value="' + esc(note.id) + '">' + esc(note.text) + '</option>').join('');
    f.depends_card.value = m.depends_card || '';
    if (destination) {
      if (['someday','reference','tickler','trash'].includes(destination)) {
        f.actionable.value = 'no'; f.keep.value = destination;
      } else {
        f.actionable.value = 'yes';
        f.kind.value = ({projects:'project',calendar:'fixed',done:'next'})[destination] || destination;
        if (destination === 'done') { f.minutes.value = '1'; f.done_now.checked = true; }
      }
    }
    q('#graph-extraction').hidden = !state.inbox_extraction;
    analyzeButton.disabled = false;
    analyzeButton.textContent = 'Analyze with DeepSeek';
    extractionStatus.textContent = '';
    q('#graph-route-note').textContent = card.text;
    q('#graph-route-error').hidden = true;
    updateRouter();
    window.calendarFields?.sync(router);
    routeDialog.showModal();
  }

  function applyExtractedFacts(facts) {
    const fields = router.elements;
    fields.actionable.value = facts.actionable === null ? '' : facts.actionable ? 'yes' : 'no';
    fields.keep.value = facts.keep;
    fields.kind.value = facts.project ? 'project' : facts.delegated ? 'waiting' : facts.fixed ? 'fixed' : 'next';
    for (const name of ['action', 'owner', 'start', 'end', 'deadline', 'day', 'review_on']) {
      fields[name].value = facts[name];
    }
    fields.minutes.value = facts.minutes ?? '';
    fields.action_context.value = facts.context;
    fields.done_now.checked = false;
    if (facts.actionable && fields.kind.value === 'next' && facts.minutes === null) {
      router.querySelector('.graph-route-options').open = true;
    }
    updateRouter();
    window.calendarFields?.sync(router);
  }

  async function analyzeNote(id) {
    if (!routeDialog.open || analyzeButton.disabled) return;
    const session = routeSession;
    const formSnapshot = () => JSON.stringify([...router.elements]
      .filter(element => element.name || element.matches('input'))
      .map(element => element.type === 'checkbox' ? element.checked : element.value));
    const original = formSnapshot();
    analyzeButton.disabled = true;
    analyzeButton.textContent = 'Analyzing…';
    extractionStatus.textContent = '';
    try {
      const suggestion = await request('/api/board/extract', {id});
      if (!routeDialog.open || session !== routeSession) return;
      if (formSnapshot() !== original) {
        extractionStatus.textContent = 'Your edits were kept. Analyze again to fill the form from the note.';
        return;
      }
      applyExtractedFacts(suggestion.facts);
      extractionStatus.textContent = [suggestion.route?.reason, ...suggestion.missing].filter(Boolean).join(' ');
    } catch (error) {
      if (routeDialog.open && session === routeSession) extractionStatus.textContent = error.message;
    } finally {
      if (session === routeSession) {
        analyzeButton.disabled = false;
        analyzeButton.textContent = 'Analyze with DeepSeek';
      }
    }
  }
  analyzeButton.addEventListener('click', () => analyzeNote(local.selected));

  function receiveFileOver(event) {
    if (event.dataTransfer.types.includes('Files')) {
      event.preventDefault();
      event.dataTransfer.dropEffect = 'copy';
    }
  }

  async function attach(id, files) {
    if (busy || !files.length) return;
    setBusy(true);
    try {
      for (const file of files) {
        if (!file.size || file.size > 20 * 1024 * 1024) throw Error('Attachments must be between 1 byte and 20 MB.');
        const query = new URLSearchParams({card:id, name:file.name});
        const response = await fetch('/api/attachment/upload?' + query, {method:'POST',
          headers:{'X-Takt-Token':csrf,'Content-Type':file.type || 'application/octet-stream'},body:file});
        const updated = await response.json();
        if (!response.ok) throw Error(updated.error);
        state = updated;
      }
      toast('Attachment saved.');
    } catch(error) { toast(error.message,true); }
    finally {
      setBusy(false);
      render(state);
      if (cardDialog.open && local.selected === id) refreshCard(id);
    }
  }

  q('#graph-capture').addEventListener('submit', async event => {
    event.preventDefault();
    const input = event.currentTarget.elements.text;
    const value = input.value;
    if (await call('capture',{text:value},state.board.focus ? 'Saved for review after focus.' : 'Sticky note added.')) {
      if (input.value === value) input.value = '';
      select('inbox');
    }
  });

  q('#graph-card-form').addEventListener('submit', async event => {
    event.preventDefault();
    const f = event.currentTarget.elements;
    await call('edit',{id:local.selected,text:f.text.value,notes:f.notes.value},'Note saved.',cardDialog);
  });
  router.addEventListener('input', updateRouter);
  router.addEventListener('invalid', event => {
    const options = event.target.closest('.graph-route-options');
    if (options) options.open = true;
  }, true);
  router.addEventListener('submit', async event => {
    event.preventDefault();
    const destination = updateRouter();
    if (await call('route',{id:local.selected,facts:routeFacts()},'Card routed.',routeDialog,'#graph-route-error')) select(destination);
  });
  const fileInput = q('#graph-file-input');
  q('#graph-choose-files').addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', event => {
    const files = [...event.target.files];
    event.target.value = '';
    attach(local.selected,files);
  });
  for (const container of [graph,cardDialog]) {
    container.addEventListener('dragover', receiveFileOver);
    container.addEventListener('drop', event => {
      const files = [...event.dataTransfer.files];
      if (!files.length) return;
      event.preventDefault();
      const id = container === cardDialog ? local.selected : event.target.closest('.graph-sticky')?.dataset.id;
      if (id) attach(id,files);
    });
  }

  q('#graph-settings-button').addEventListener('click', () => {
    const form = q('#graph-settings-form');
    for (const [key,value] of Object.entries(state.board.settings)) form.elements[key].value = value;
    q('#graph-settings').showModal();
  });
  q('#graph-settings-form').addEventListener('submit', event => {
    event.preventDefault();
    const settings = Object.fromEntries([...new FormData(event.currentTarget)].map(([k,v])=>[k,Number(v)]));
    call('settings',{settings},'Board rules saved.',q('#graph-settings'));
  });
  q('#graph-settings').addEventListener('click',event=>{
    if (event.target.closest('[data-view]')) q('#graph-settings').close();
  });

  function changeScale(scale) {
    local.scale = Math.max(.6,Math.min(1.5,scale));
    layout();
  }
  q('#graph-zoom-out').onclick = () => changeScale(local.scale - .1);
  q('#graph-zoom-in').onclick = () => changeScale(local.scale + .1);
  q('#graph-zoom-reset').onclick = () => changeScale(1);
  q('#graph-find-next').onclick = () => {
    const context = q('#graph-filter-context').value.trim().toLocaleLowerCase();
    const minutes = Number(q('#graph-filter-time').value) || Infinity;
    const energy = Number(q('#graph-filter-energy').value);
    const eligible = state.inbox.flatMap(card => {
      const meta = getMeta(card.id);
      const task = findTask(meta.task_id);
      if (meta.group !== 'next' || !task || task.paused || task.status !== 'todo' ||
          task.dependencies.some(id => findTask(id)?.status !== 'done') ||
          task.duration_min > minutes || meta.energy > energy ||
          (context && meta.context && meta.context.toLocaleLowerCase() !== context)) return [];
      const now = state.server_now;
      if ((task.earliest && task.earliest > now) || (task.deadline && task.deadline < now)) return [];
      return [{card,task}];
    }).sort((a,b) => b.task.priority - a.task.priority);
    q('#graph-engage-results').innerHTML = eligible.length ? eligible.slice(0,5).map(({card,task}) =>
      '<button type="button" class="text-button" data-graph-open="' + esc(card.id) + '">' +
      esc(task.title) + ' · ' + task.duration_min + ' min</button>').join('') : '<p class="muted">No ready action fits these conditions.</p>';
  };

  graph.addEventListener('pointerdown', event => {
    if (event.button !== 0 || busy) return;
    const grip = event.target.closest('.graph-grip');
    if (!grip && event.target !== graph) return;
    const el = grip?.closest('.graph-sticky');
    const p = {id:event.pointerId, el, eventX:event.clientX, eventY:event.clientY,
      x:Number(el?.dataset.x),y:Number(el?.dataset.y), scrollX:viewport.scrollLeft,scrollY:viewport.scrollTop};
    local.pointer = p;
    (grip || graph).setPointerCapture(event.pointerId);
  });
  graph.addEventListener('pointermove', event => {
    const p = local.pointer;
    if (!p || p.id !== event.pointerId) return;
    const dx = event.clientX - p.eventX, dy = event.clientY - p.eventY;
    if (p.el) {
      if (Math.abs(dx) + Math.abs(dy) < 3 && !p.moved) return;
      const target = document.elementFromPoint(event.clientX,event.clientY)?.closest('[data-graph-group]');
      document.querySelectorAll('.graph-drop-target').forEach(el=>el.classList.remove('graph-drop-target'));
      if (target) target.classList.add('graph-drop-target');
      p.endX = Math.min(12000, Math.max(0, Math.round(p.x + (dx + viewport.scrollLeft - p.scrollX) / local.scale)));
      p.endY = Math.min(12000, Math.max(0, Math.round(p.y + (dy + viewport.scrollTop - p.scrollY) / local.scale)));
      p.el.style.left = p.endX + 'px';
      p.el.style.top = p.endY + 'px';
      p.moved = true;
    } else {
      viewport.scrollTo(p.scrollX-dx,p.scrollY-dy);
    }
  });
  async function finishDrag(event) {
    const p = local.pointer;
    if (!p || p.id !== event.pointerId) return;
    local.pointer = null;
    document.querySelectorAll('.graph-drop-target').forEach(el=>el.classList.remove('graph-drop-target'));
    if (!p.el || !p.moved || event.type === 'pointercancel') return render(state);
    const target = document.elementFromPoint(event.clientX,event.clientY)?.closest('[data-graph-group]')?.dataset.graphGroup;
    if (target && target !== local.group) {
      render(state);
      if (target === 'inbox') {
        if (await call('return',{id:p.el.dataset.id},'Card returned to Inbox.')) select('inbox');
      } else openRoute(p.el.dataset.id,target);
    } else {
      await call('move',{id:p.el.dataset.id,x:p.endX,y:p.endY},'Position saved.');
      render(state);
    }
  }
  graph.addEventListener('pointerup',finishDrag);
  graph.addEventListener('pointercancel',finishDrag);
  graph.addEventListener('keydown',async event=>{
    const el = event.target.closest('.graph-grip')?.closest('.graph-sticky');
    const delta = {ArrowLeft:[-20,0],ArrowRight:[20,0],ArrowUp:[0,-20],ArrowDown:[0,20]}[event.key];
    if (!el || !delta || busy) return;
    event.preventDefault();
    const id = el.dataset.id;
    const cap = value=>Math.min(12000,Math.max(0,value));
    await call('move',{id,x:cap(Number(el.dataset.x)+delta[0]),y:cap(Number(el.dataset.y)+delta[1])},'Position saved.');
    [...graph.querySelectorAll('.graph-sticky')].find(card=>card.dataset.id===id)?.querySelector('.graph-grip').focus();
  });

  document.addEventListener('click', async event => {
    const button = event.target.closest('button');
    if (!button) return;
    const {graphGroup,graphOpen,graphRoute,graphAnalyze,graphVisibleCard,graphAction,graphEditTask,graphDeleteFile} = button.dataset;
    if (graphGroup) select(graphGroup);
    if (graphOpen) openCard(graphOpen);
    if (graphRoute) openRoute(graphRoute);
    if (graphAnalyze) {
      openRoute(graphAnalyze);
      await analyzeNote(graphAnalyze);
    }
    if (graphVisibleCard) {
      switchView('inbox');
      select('calendar');
      openCard(graphVisibleCard);
    }
    if ('graphStop' in button.dataset && state.board.focus) await call('focus',{id:state.board.focus},'Focus ended.');
    if (graphEditTask) {cardDialog.close();openTask(graphEditTask);}
    if (graphDeleteFile) {
      if (await mutate('/api/attachment/delete',{id:graphDeleteFile},'Attachment removed.') && cardDialog.open) refreshCard(local.selected);
    }
    if (!graphAction || !local.selected) return;
    const id = local.selected;
    if (graphAction === 'clarify') return openRoute(id);
    if (graphAction === 'split') {
      const text = getMeta(id).group === 'projects' ? 'Define the next action for ' + getCard(id).text : 'Follow up on ' + getCard(id).text;
      if (await call('capture',{parent:id,text:text.slice(0,500)},'Linked note added.',cardDialog)) {
        select('inbox');
        openCard(state.inbox.at(-1).id);
      }
      return;
    }
    const messages = {return:'Card returned to Inbox.',done:'Action completed.',batch:'Batch added to the task list.',
      focus:'Focus updated.',release:'Released from work in progress.'};
    if (await call(graphAction,{id},messages[graphAction],cardDialog) && graphAction === 'return') select('inbox');
  });
  window.taskGraph = {render, boardNames, openCard, select};
  if (typeof state !== 'undefined' && state) render(state);
})();
