
'use strict';

(() => {
  const shortDate = new Intl.DateTimeFormat('en-GB', {timeZone:'UTC', day:'numeric', month:'short', year:'numeric'});
  const longDate = new Intl.DateTimeFormat('en-GB', {timeZone:'UTC', weekday:'long', day:'numeric', month:'long', year:'numeric'});
  const monthTitle = new Intl.DateTimeFormat('en-GB', {timeZone:'UTC', month:'long', year:'numeric'});
  const shanghaiDate = new Intl.DateTimeFormat('en-CA', {timeZone:'Asia/Shanghai', year:'numeric', month:'2-digit', day:'2-digit'});
  const months = ['January','February','March','April','May','June','July','August','September','October','November','December'];
  const fields = new Map();
  let current;

  const dateObject = value => new Date(value + 'T00:00:00Z');
  const pad = value => String(value).padStart(2,'0');
  const shanghaiToday = () => {
    const parts = Object.fromEntries(shanghaiDate.formatToParts(new Date()).map(({type,value})=>[type,value]));
    return parts.year + '-' + parts.month + '-' + parts.day;
  };
  const shifted = (day,offset) => {
    const date = dateObject(day);
    date.setUTCDate(date.getUTCDate()+offset);
    return date.toISOString().slice(0,10);
  };
  const tomorrow = day => shifted(day,1);
  const nextMonday = day => shifted(day,(8-dateObject(day).getUTCDay())%7 || 7);
  const short = value => shortDate.format(dateObject(value));
  const weekdayIndex = value => (dateObject(value).getUTCDay()+6)%7;

  function readClock(text) {
    const match = /^(\d{1,2})(?::([0-5]\d))?\s*(am|pm)?$/i.exec(text.trim());
    if (!match || (!match[2] && !match[3])) return '';
    let hour = Number(match[1]);
    if (match[3]) {
      if (hour < 1 || hour > 12) return '';
      hour = hour%12 + (match[3].toLowerCase()==='pm'?12:0);
    }
    return hour < 24 ? pad(hour) + ':' + (match[2] || '00') : '';
  }

  function readDay(text,today) {
    const normalized = text.trim().toLowerCase();
    if (normalized === 'today') return today;
    if (normalized === 'tomorrow') return tomorrow(today);
    if (normalized === 'next monday') return nextMonday(today);
    let isoDay = normalized;
    const english = /^(\d{1,2}) ([a-z]+) (\d{4})$/.exec(isoDay);
    if (english) {
      const index = months.findIndex(month=>[month,month.slice(0,3)].some(part=>part.toLowerCase()===english[2]));
      if (index < 0) return '';
      isoDay = english[3]+'-'+pad(index+1)+'-'+pad(english[1]);
    }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(isoDay) || isoDay.startsWith('0000')) return '';
    const date = dateObject(isoDay);
    return !Number.isNaN(date.valueOf()) && date.toISOString().slice(0,10)===isoDay ? isoDay : '';
  }

  function display(value,type) {
    if (!value) return '';
    if (type === 'time') return value.slice(0,5);
    const [day,clock] = value.split('T');
    return short(day) + (clock ? ', ' + clock.slice(0,5) : '');
  }

  function baseClock(field) {
    const fallback = field.source.name === 'deadline' || field.source.name === 'end'
      ? state?.settings.work_end : state?.settings.work_start;
    return field.source.type === 'time' ? field.source.value || '09:00'
      : field.source.value.split('T')[1]?.slice(0,5) || fallback || '09:00';
  }

  function parseField(text,field) {
    if (field.source.type === 'time') return readClock(text);
    const today = shanghaiToday();
    if (field.source.type === 'date') return readDay(text,today);
    const combined = /^(.*?)[T,\s]+(\d{1,2}(?::\d{2})?(?:\s*(?:am|pm))?)$/i.exec(text);
    const day = readDay(text,today);
    if (day) return day + 'T' + baseClock(field);
    if (!combined) return '';
    const parsedDay = readDay(combined[1],today), clock = readClock(combined[2]);
    return parsedDay && clock ? parsedDay+'T'+clock : '';
  }

  function validate(text,field) {
    const value = text.trim();
    if (!value) return ['',field.required ? 'Choose a ' + (field.source.type === 'time' ? 'time.' : 'date.') : ''];
    const parsed = parseField(value,field);
    if (!parsed) return ['',field.source.type === 'time' ? 'Enter a time such as 19:00 or 7 pm.' :
      field.source.type === 'date' ? 'Enter a date such as 4 Dec 2026 or Tomorrow.' : 'Enter a date and time such as 4 Dec 2026, 19:00 or Tomorrow 19:00.'];
    if (field.step === 900) {
      const clock = parsed.includes('T') ? parsed.split('T')[1] : parsed;
      if (Number(clock.slice(3)) % 15) return ['', 'Choose minutes in 15-minute steps (00, 15, 30 or 45).'];
    }
    return [parsed,''];
  }

  function update(field,format) {
    const [value,error] = validate(field.text.value,field);
    field.text.setCustomValidity(error);
    if (error) return false;
    field.source.value = value;
    if (format) field.text.value = display(value,field.source.type);
    return true;
  }

  function sync(container) {
    for (const [source,field] of fields) {
      if (!container.contains(source)) continue;
      field.text.value = display(source.value,source.type);
      field.text.setCustomValidity(field.required && !source.value ?
        'Choose a ' + (source.type === 'time' ? 'time.' : 'date.') : '');
    }
  }

  function selectDay(day) {
    current.day = day;
    current.month = day.slice(0,7);
    renderPicker();
    current.panel.querySelector('.english-day[data-day="' + day + '"]')?.focus({preventScroll:true});
  }

  function changeMonth(offset) {
    const anchor = dateObject(current.month+'-01');
    anchor.setUTCMonth(anchor.getUTCMonth()+offset);
    current.month = anchor.toISOString().slice(0,7);
    renderPicker();
    current.panel.querySelector('[data-month="'+offset+'"]')?.focus({preventScroll:true});
  }

  function busyIntervals() {
    if (!state) return [];
    return [...state.events, ...(state.google_events || []), ...(state.habit_events || []),
      ...(state.plan_outdated ? [] : state.plan?.blocks || [])];
  }

  function loadFor(day) {
    const settings = state?.settings;
    if (!settings || !settings.weekdays.includes(weekdayIndex(day))) return null;
    const start = parse(day+'T'+settings.work_start).getTime();
    const end = parse(day+'T'+settings.work_end).getTime();
    if (end <= start) return null;
    const intervals = current.intervals.flatMap(item => {
      const low = Math.max(start,parse(item.start).getTime());
      const high = Math.min(end,parse(item.end).getTime());
      return high>low?[[low,high]]:[];
    }).sort((a,b)=>a[0]-b[0]);
    let booked = 0, covered = start;
    for (const [low,high] of intervals) {
      booked += Math.max(0, high-Math.max(low,covered));
      covered = Math.max(covered,high);
    }
    return {percent:Math.round(booked/(end-start)*100), booked:Math.round(booked/60000)};
  }

  function dayButton(day) {
    const today = day === current.today;
    const chosen = day === current.day;
    const outside = !day.startsWith(current.month);
    const load = current.availability && loadFor(day);
    const label = longDate.format(dateObject(day)) + (load?.booked ? ', '+duration(load.booked)+' booked during work hours' : '');
    const heat = load?.percent ? '<span class="english-day-load" style="--day-load:'+load.percent+'%"></span>' : '';
    return '<button type="button" class="english-day'+(outside?' outside':'')+'" data-day="'+day+'" aria-label="'+esc(label)+
      '" aria-pressed="'+chosen+'"'+(today?' aria-current="date"':'')+' tabindex="'+(chosen || (!current.day.startsWith(current.month) && day === current.month+'-01')?'0':'-1')+'">'+
      dateObject(day).getUTCDate()+heat+'</button>';
  }

  function renderPicker() {
    const {type,panel,today,month,day,clock,clear,availability} = current;
    const hasDay = type !== 'time';
    const hasClock = type !== 'date';
    const first = month+'-01';
    const gridStart = shifted(first,-weekdayIndex(first));
    let days = '';
    if (hasDay) {
      for (let index=0;index<42;index++) days += dayButton(shifted(gridStart,index));
    }
    const quickDate = [[today,'Today'],[tomorrow(today),'Tomorrow'],[nextMonday(today),'Next Monday']];
    const quickTime = [...new Set([state?.settings.work_start || '09:00','12:00','15:00',state?.settings.work_end || '18:00'])];
    panel.innerHTML = (hasDay ? '<div class="english-picker-quick">'+quickDate.map(([iso,label])=>
      '<button type="button" data-day="'+iso+'" class="english-quick">'+label+'</button>').join('')+'</div>'+
      '<div class="english-picker-month"><button type="button" data-month="-1" aria-label="Previous month">‹</button><strong aria-live="polite">'+
      monthTitle.format(dateObject(first))+'</strong><button type="button" data-month="1" aria-label="Next month">›</button></div>'+
      '<div class="english-weekdays" aria-hidden="true">'+['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map(label=>'<span>'+label+'</span>').join('')+'</div>'+
      '<div class="english-picker-days" role="group" aria-label="Days of the month">'+days+'</div>' : '')+
      (availability ? '<p class="english-picker-hint">Bars show work hours booked in the loaded calendar.</p>' : '')+
      (hasClock ? '<div class="english-picker-clock"><label>Time <input type="text" class="english-clock-entry" inputmode="text" placeholder="HH:MM" value="'+esc(clock)+'"></label>'+
      '<div class="english-picker-quick">'+quickTime.map(choice=>'<button class="english-quick" type="button" data-clock="'+choice+'">'+choice+'</button>').join('')+'</div></div>' : '')+
      '<div class="english-picker-footer"><span>'+esc(hasDay ? short(day) : 'Shanghai · UTC+8')+'</span>'+
      (clear?'<button class="text-button" type="button" data-clear>Clear</button>':'')+
      '<button class="primary" type="button" data-apply>'+(current.jump?'Go to date':'Apply')+'</button></div>';
    placePicker();
  }

  function placePicker() {
    if (!current) return;
    const box = current.anchor.getBoundingClientRect();
    const panel = current.panel;
    const width = panel.offsetWidth;
    const height = panel.offsetHeight;
    const top = box.bottom + 8 + height <= innerHeight - 10
      ? box.bottom + 8 : Math.max(10, Math.min(box.top-height-8, innerHeight-height-10));
    panel.style.left = Math.max(10,Math.min(box.left,innerWidth-width-10))+'px';
    panel.style.top = top+'px';
  }

  function closePicker(restoreFocus = true) {
    if (!current) return;
    const {anchor,panel} = current;
    current = undefined;
    if (panel.matches(':popover-open')) panel.hidePopover();
    panel.remove();
    anchor.setAttribute('aria-expanded','false');
    if (restoreFocus) anchor.focus({preventScroll:true});
  }

  function applyPicker(clear = false) {
    const {panel,type,day,apply,field} = current;
    const clockInput = panel.querySelector('.english-clock-entry');
    const clock = clockInput && readClock(clockInput.value);
    if (!clear && clockInput && (!clock || (field.step===900 && Number(clock.slice(3))%15))) {
      clockInput.setCustomValidity(field.step===900 ? 'Use 15-minute steps, such as 19:15.' : 'Enter a time such as 19:00.');
      clockInput.reportValidity();
      return;
    }
    const value = clear ? '' : type === 'date' ? day : type === 'time' ? clock : day+'T'+clock;
    closePicker();
    apply(value);
  }

  function openPicker(anchor,options) {
    const wasOpen = current?.anchor === anchor;
    closePicker(false);
    if (wasOpen) return;
    const panel = document.createElement('div');
    panel.className = 'english-picker';
    panel.setAttribute('popover','manual');
    panel.setAttribute('role','dialog');
    panel.setAttribute('aria-label',options.title);
    const today = shanghaiToday();
    const day = options.day || today;
    current = {...options,anchor,panel,today,day,month:day.slice(0,7),intervals:busyIntervals()};
    (anchor.closest('dialog') || document.body).append(panel);
    panel.showPopover();
    anchor.setAttribute('aria-expanded','true');
    renderPicker();
    (panel.querySelector('.english-day[aria-pressed="true"]') || panel.querySelector('input'))?.focus({preventScroll:true});
    panel.addEventListener('input',event=>{
      if (event.target.matches('.english-clock-entry')) {
        current.clock = event.target.value;
        event.target.setCustomValidity('');
      }
    });
    panel.addEventListener('click',event=>{
      const button = event.target.closest('button');
      if (!button) return;
      if (button.dataset.day) selectDay(button.dataset.day);
      if (button.dataset.month) changeMonth(Number(button.dataset.month));
      if (button.dataset.clock) {
        current.clock = button.dataset.clock;
        const entry = panel.querySelector('.english-clock-entry');
        entry.value = current.clock;
        entry.setCustomValidity('');
        entry.focus();
      }
      if (button.hasAttribute('data-clear')) applyPicker(true);
      if (button.hasAttribute('data-apply')) applyPicker();
    });
    panel.addEventListener('keydown',event=>{
      if (event.key === 'Enter' && event.target.matches('.english-clock-entry')) {
        event.preventDefault();
        applyPicker();
      }
      const offsets = {ArrowLeft:-1,ArrowRight:1,ArrowUp:-7,ArrowDown:7,Home:-weekdayIndex(current.day),End:6-weekdayIndex(current.day)};
      if (event.target.matches('.english-day') && Object.hasOwn(offsets,event.key)) {
        event.preventDefault();
        selectDay(shifted(event.target.dataset.day,offsets[event.key]));
      }
    });
  }

  function enhance(source,index) {
    const label = source.closest('label');
    if (!label) return;
    const caption = label.textContent.trim();
    const container = document.createElement('span');
    const input = document.createElement('input');
    const toggle = document.createElement('button');
    const required = source.required;
    const step = Number(source.step || 0);
    const kind = source.type === 'time' ? 'time' : 'date';
    container.className = 'english-date-field';
    container.hidden = label.hidden;
    if (label.dataset.route) {
      container.dataset.route = label.dataset.route;
      delete label.dataset.route;
    }
    label.replaceWith(container);
    container.append(label);
    label.hidden = false;
    input.type = 'text';
    input.id = 'english-calendar-' + index;
    input.placeholder = source.type === 'date' ? 'DD MMM YYYY' : source.type === 'time' ? 'HH:MM' : 'DD MMM YYYY, HH:MM';
    input.className = 'english-date-text';
    input.autocomplete = 'off';
    input.spellcheck = false;
    input.required = required;
    label.htmlFor = input.id;
    label.insertBefore(input,source);
    // Keep a canonical input for the app's existing form and reset logic.
    source.hidden = true;
    source.tabIndex = -1;
    source.required = false;
    source.step = 'any';
    source.setAttribute('aria-hidden','true');
    toggle.type = 'button';
    toggle.className = 'english-date-toggle';
    toggle.setAttribute('aria-label','Choose ' + kind + ' for ' + caption);
    toggle.setAttribute('aria-haspopup','dialog');
    toggle.setAttribute('aria-expanded','false');
    toggle.innerHTML = '<span aria-hidden="true" class="english-date-icon '+kind+'"></span>';
    container.append(source,toggle);

    const field = {source,text:input,required,step};
    fields.set(source,field);
    const open = () => openPicker(toggle,{
      type:source.type,title:'Choose '+kind+' for '+caption,field,clear:!required,
      day:source.type === 'time' ? '' : source.value.slice(0,10),clock:baseClock(field),
      availability:source.type !== 'time',
      apply(value) {
        source.value = value;
        input.value = display(value,source.type);
        update(field,true);
        source.dispatchEvent(new Event('change',{bubbles:true}));
      }
    });
    toggle.addEventListener('click',open);
    input.addEventListener('input',()=>update(field,false));
    input.addEventListener('blur',()=>update(field,true));
    input.addEventListener('keydown',event=>{
      if (event.key==='ArrowDown' && event.altKey) {event.preventDefault();open();}
    });
  }

  for (const [index,input] of [...document.querySelectorAll('input[type="date"], input[type="time"], input[type="datetime-local"]')].entries()) {
    enhance(input,index);
  }
  for (const form of new Set([...fields.keys()].map(source=>source.form))) {
    form.addEventListener('reset',()=>queueMicrotask(()=>sync(form)));
  }
  sync(document);

  const jump = document.querySelector('#jump-date');
  jump.addEventListener('click',() => {
    if (!state || busy) return;
    openPicker(jump,{type:'date',title:'Jump to date',day:state.settings.start_date,
      clock:'',availability:true,jump:true,apply:jumpToDate});
  });
  document.addEventListener('pointerdown',event=>{
    if (current && !current.panel.contains(event.target) && !current.anchor.contains(event.target)) closePicker(false);
  });
  document.addEventListener('keydown',event=>{
    if (current && event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      closePicker();
      return;
    }
    if (event.defaultPrevented || current || !state || busy || view !== 'schedule' || document.querySelector('dialog[open]') ||
      event.ctrlKey || event.metaKey || event.altKey || event.repeat ||
      event.target.closest?.('input, textarea, select, [contenteditable]')) return;
    if (event.key.toLowerCase()==='t') {event.preventDefault();moveRange(null);}
    if (event.key.toLowerCase()==='g') {event.preventDefault();jump.click();}
  },true);
  document.addEventListener('close',event=>{
    if (current && event.target.contains(current.anchor)) closePicker(false);
  },true);
  window.addEventListener('resize',placePicker);
  document.addEventListener('scroll',placePicker,true);
  window.calendarFields = {sync, isOpen:()=>Boolean(current)};
})();
