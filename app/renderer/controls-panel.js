'use strict';
// The bus panel of the Run page, built from the family's controls description (docs/CONTROLS.md).
// Nothing here is specific to a family. All sending goes through the main process (api.cyclic, api.probe), which
// uses only the ports the run announced. Nothing is sent until the user changes a control.
(function () {
  const api = window.hmiemu;
  const MAX_IDS = 64;
  const USUAL = ['ignition', 'speed', 'rpm', 'gear'];

  const st = {
    family: null, ctl: null, ports: null, active: {}, touched: {}, raw: [],
    monitor: new Map(), monitorDirty: false, monitorFull: false,
    probe: { id: null, off: false }, offs: [], timers: {}, ui: {},
  };
  let root = null;
  let sub = [];

  function el(tag, props, ...kids) {
    const e = document.createElement(tag);
    if (props) for (const [k, v] of Object.entries(props)) {
      if (k === 'class') e.className = v; else if (k === 'text') e.textContent = v; else if (k.includes('-')) e.setAttribute(k, v); else e[k] = v;
    }
    kids.flat().forEach((k) => { if (k != null) e.append(k); });
    return e;
  }
  const hex2 = (b) => b.toString(16).padStart(2, '0').toUpperCase();
  function note(node, text, cls) { node.textContent = text || ''; node.className = 'status' + (cls ? ' ' + cls : ''); }
  function say(text, cls) { if (st.ui.msg) note(st.ui.msg, text, cls); }
  const fail = (e) => say(e.message || String(e), 'bad');

  function signals() { return (st.ctl && st.ctl.signals) || []; }
  function idleState(s) {
    return Object.keys(s.states || {}).find((k) => !((s.states[k].send || []).length)) || null;
  }
  function missing(s) { return (s.requires || []).filter((r) => st.active[r.signal] !== r.state).map((r) => `${r.signal} ${r.state}`); }
  function canSend() { return !!(st.ports && st.ports.can && st.ports.can.length); }

  // ---- signals -----------------------------------------------------------
  function tag(s) { return s.verified === true ? null : el('span', { class: 'tag', text: 'unverified', title: 'Its effect has not been seen in a picture of a run yet' }); }

  function setSignal(s, arg) {
    return api.cyclic.set(st.family, s.name, arg).catch(fail);
  }

  function buildEnum(s) {
    const buttons = {};
    const box = el('div', { class: 'seg', role: 'group', 'aria-label': s.label || s.name });
    const states = Object.keys(s.states || {});
    if (s.name === 'ignition') states.sort((a, b) => (a === 'off' ? -1 : b === 'off' ? 1 : 0));
    states.forEach((k) => {
      const b = el('button', { type: 'button', text: k[0].toUpperCase() + k.slice(1), title: (s.states[k].note || '') });
      b.addEventListener('click', async () => {
        st.touched[s.name] = k;
        if (!missing(s).length) await setSignal(s, k);
        else say(`${s.label || s.name} is sent when ${missing(s).map((m) => m.replace(' ', ' is ')).join(', ')}.`);
      });
      buttons[k] = b; box.append(b);
    });
    const info = el('span', { class: 'status' });
    return { s, kind: 'enum', buttons, info, node: el('div', { class: 'ctl' }, ctlHead(s), box, info) };
  }

  function buildNumber(s) {
    const step = s.step || (s.max - s.min > 1000 ? 50 : 1);
    const slider = el('input', { type: 'range', min: s.min, max: s.max, step, value: s.min, 'aria-label': s.label || s.name });
    const num = el('input', { type: 'number', min: s.min, max: s.max, step, value: s.min, 'aria-label': (s.label || s.name) + ' value' });
    const info = el('span', { class: 'status' });
    const go = (v) => {
      v = Math.min(s.max, Math.max(s.min, Number(v)));
      if (!Number.isFinite(v)) return;
      slider.value = v; num.value = v;
      st.touched[s.name] = v;
      clearTimeout(st.timers[s.name]);
      st.timers[s.name] = setTimeout(() => { if (!missing(s).length && canSend()) setSignal(s, v); else refresh(); }, 80);
      refresh();
    };
    slider.addEventListener('input', () => go(slider.value));
    num.addEventListener('change', () => go(num.value));
    const unit = s.unit ? el('span', { class: 'unit', text: s.unit }) : null;
    return { s, kind: 'number', slider, num, info, node: el('div', { class: 'ctl' }, ctlHead(s), el('div', { class: 'num' }, slider, num, unit), info) };
  }

  function ctlHead(s) {
    return el('div', { class: 'ch' }, el('span', { class: 'cn', text: s.label || s.name }), tag(s));
  }

  function buildSignals(box) {
    st.ui.sig = [];
    const order = (s) => { const i = USUAL.indexOf(s.name); return i < 0 ? USUAL.length : i; };
    const list = signals().filter((s) => s.kind === 'enum' || s.kind === 'number').sort((a, b) => order(a) - order(b));
    list.forEach((s) => {
      const c = s.kind === 'enum' ? buildEnum(s) : buildNumber(s);
      st.ui.sig.push(c); box.append(c.node);
    });
    const na = (st.ctl && st.ctl.not_available) || {};
    Object.keys(na).filter((k) => !signals().some((s) => s.name === k) && k !== 'guidance').forEach((k) => {
      const lab = k === 'rpm' ? 'Engine speed' : k[0].toUpperCase() + k.slice(1);
      box.append(el('div', { class: 'ctl off' }, el('div', { class: 'ch' }, el('span', { class: 'cn', text: lab }), el('span', { class: 'tag', text: 'not available' })),
        el('div', { class: 'status', text: na[k] })));
    });
    if (!list.length && !Object.keys(na).length) box.append(el('div', { class: 'status', text: 'This family has no ignition, speed or gear controls.' }));
  }

  function refreshSignals() {
    for (const c of st.ui.sig || []) {
      const s = c.s;
      const miss = missing(s);
      const blocked = !canSend();
      if (c.kind === 'enum') {
        const cur = st.active[s.name] || idleState(s);
        for (const [k, b] of Object.entries(c.buttons)) {
          b.disabled = blocked;
          b.classList.toggle('on', k === cur);
          b.setAttribute('aria-pressed', k === cur ? 'true' : 'false');
        }
        const wanted = st.touched[s.name];
        note(c.info, st.active[s.name] ? `sending ${st.active[s.name]}`
          : miss.length && wanted ? `waiting for ${miss.join(', ')}` : '');
      } else {
        const on = st.active[s.name] !== undefined;
        c.slider.disabled = blocked; c.num.disabled = blocked;
        note(c.info, on ? `sending ${st.active[s.name]} ${s.unit || ''}`.trim()
          : miss.length && st.touched[s.name] !== undefined ? `waiting for ${miss.join(', ')}`
          : miss.length ? `needs ${miss.join(', ')}` : 'not sent');
      }
    }
  }

  // The senders in the main process are the truth; the panel follows their list.
  function onCyclic(list) {
    const was = { ...st.active };
    st.active = {}; st.raw = [];
    for (const e of list || []) {
      if (e.kind === 'signal') st.active[e.meta.signal] = e.meta.arg;
      else if (e.kind === 'raw') st.raw.push(e);
    }
    // Ignition came back on: resume what the user had set before, in the order of the description.
    for (const s of signals()) {
      if (s.name === 'ignition') continue;
      if (st.active[s.name] === undefined && st.touched[s.name] !== undefined && !(s.kind === 'enum' && st.touched[s.name] === idleState(s))
          && (s.requires || []).some((r) => was[r.signal] !== r.state && st.active[r.signal] === r.state)) {
        setSignal(s, st.touched[s.name]);
      }
    }
    refresh(); renderRawList();
  }

  // ---- raw CAN -----------------------------------------------------------
  function buildRaw(box) {
    const bus = el('select', { 'aria-label': 'Bus' });
    const id = el('input', { placeholder: 'id (hex)', size: 8, spellcheck: false, 'aria-label': 'CAN id in hex' });
    const data = el('input', { placeholder: 'data (hex, up to 8 bytes)', size: 24, spellcheck: false, 'aria-label': 'CAN data in hex' });
    const period = el('input', { placeholder: 'every ms', size: 7, inputMode: 'numeric', 'aria-label': 'Period in ms, empty for once' });
    const send = el('button', { type: 'submit', text: 'Send' });
    const stop = el('button', { type: 'button', text: 'Stop' });
    const form = el('form', { class: 'row tight', autocomplete: 'off' }, bus, id, data, period, send, stop);
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const p = period.value.trim();
        await api.cyclic.sendRaw({ bus: bus.value || null, id: id.value.trim(), data: data.value.trim().replace(/[\s:,-]/g, ''),
          period_ms: p ? Number(p) : 0 });
        say(p ? 'Periodic frame started.' : 'Sent.', 'ok');
      } catch (err) { fail(err); }
    });
    stop.addEventListener('click', () => {
      api.cyclic.stopRaw(bus.value || null, id.value.trim()).then((r) => say(r ? 'Stopped.' : 'No periodic frame with that id.')).catch(fail);
    });
    st.ui.rawForm = { bus, send, stop };
    st.ui.rawList = el('div', { class: 'rawlist' });
    box.append(form, st.ui.rawList);
  }
  function renderRawList() {
    const box = st.ui.rawList;
    if (!box) return;
    box.replaceChildren();
    st.raw.forEach((e) => {
      const m = e.meta;
      const b = el('button', { type: 'button', text: 'Stop', onclick: () => api.cyclic.stopRaw(m.bus, m.id).catch(fail) });
      box.append(el('div', { class: 'rawitem' }, el('code', { text: `${m.bus || 'first bus'}  ${m.id}  ${m.data || '-'}  every ${m.period_ms} ms` }), b));
    });
    if (!st.raw.length) box.append(el('div', { class: 'status', text: 'No periodic raw frames.' }));
  }

  // ---- probe -------------------------------------------------------------
  function buildProbe(box) {
    const btn = el('button', { type: 'button', text: 'Start guidance probe' });
    const info = el('span', { class: 'status', text: 'Sends route guidance like a phone would, if the family has it.' });
    // One fixed manoeuvre the way the user types it; all three empty = the demonstration route that counts down.
    const dir = el('select', { 'aria-label': 'Manoeuvre', id: 'guid-direction' },
      el('option', { value: '', text: 'demo route' }), el('option', { value: 'right', text: 'right' }),
      el('option', { value: 'left', text: 'left' }), el('option', { value: 'straight', text: 'straight' }));
    // only on a family whose controls say the head unit can choose the display (the MINI digital cluster)
    const target = el('select', { 'aria-label': 'Display', id: 'guid-target', hidden: true },
      el('option', { value: '', text: 'instrument display' }), el('option', { value: 'hud', text: 'HUD' }));
    const street = el('input', { placeholder: 'street', size: 14, spellcheck: false, 'aria-label': 'Street', id: 'guid-street' });
    const dist = el('input', { placeholder: 'distance, e.g. 1.4km', size: 14, spellcheck: false, 'aria-label': 'Distance', id: 'guid-distance' });
    btn.addEventListener('click', async () => {
      if (st.probe.id !== null) { api.probe.stop(st.probe.id).catch(fail); return; }
      try {
        note(info, 'Asking the core…');
        st.probe.sawDone = false;
        const args = ['guidance'];
        if (dir.value) args.push('--direction', dir.value);
        if (street.value.trim()) args.push('--street', street.value.trim());
        if (dist.value.trim()) args.push('--distance', dist.value.trim());
        if (target.value) args.push('--target', target.value);
        st.probe.id = await api.probe.run(st.family, args);
        syncProbe();
      } catch (err) { st.probe.id = null; note(info, err.message, 'bad'); }
    });
    st.ui.probe = { box, btn, info, dir, street, dist, target };
    box.append(el('div', { class: 'row tight' }, dir, street, dist, target), el('div', { class: 'row tight' }, btn, info));
  }
  function syncProbe() {
    const p = st.ui.probe;
    if (!p) return;
    p.btn.textContent = st.probe.id !== null ? 'Stop guidance probe' : 'Start guidance probe';
    for (const f of [p.dir, p.street, p.dist, p.target]) f.disabled = st.probe.id !== null || st.probe.off;
    p.target.hidden = !(st.ctl && st.ctl.guidance && st.ctl.guidance.hud_select);
    p.btn.disabled = st.probe.off || (!canSend() && st.probe.id === null && !(st.ports && (st.ports.most || st.ports.someip)));
    p.box.classList.toggle('off', st.probe.off);
  }
  function onProbeEvent(ev) {
    if (ev.probe !== st.probe.id) return;
    const p = st.ui.probe;
    if (ev.event === 'done' && ev.ok === false) {
      st.probe.sawDone = true;
      note(p.info, ev.error || 'The probe failed.', 'bad');
      if (/not available/i.test(ev.error || '')) st.probe.off = true;
    } else if (ev.event === 'sent') {
      note(p.info, 'Sending guidance…', 'ok');
    } else if (ev.event === 'guidance') {
      const what = { waiting: 'Waiting for the unit… ', network: 'Network up. ', session: 'Guidance on. ', manoeuvre: 'Guidance on. ' }[ev.state] || '';
      note(p.info, what + (ev.text || ''), ev.state === 'failed' ? 'bad' : (ev.state === 'waiting' ? undefined : 'ok'));
    } else if (ev.event === 'done') {
      st.probe.sawDone = true;
    }
    syncProbe();
  }
  function onProbeExit(x) {
    if (x.probe !== st.probe.id) return;
    st.probe.id = null;
    const p = st.ui.probe;
    if (x.code !== 0 && !x.signal && !st.probe.sawDone) note(p.info, x.error || `The probe ended with code ${x.code}.`, 'bad');
    else if (!st.probe.sawDone || x.signal) { if (!p.info.classList.contains('bad')) note(p.info, 'Guidance probe stopped.'); }
    syncProbe();
  }

  // ---- monitor -----------------------------------------------------------
  function buildMonitor(box) {
    const body = el('tbody');
    const clear = el('button', { type: 'button', text: 'Clear', onclick: () => { st.monitor.clear(); st.monitorFull = false; st.monitorDirty = true; renderMonitor(); } });
    const full = el('span', { class: 'status' });
    st.ui.mon = { body, full };
    box.append(el('div', { class: 'row tight' }, el('span', { class: 'lbl', text: 'Frames the unit sends' }), clear, full),
      el('table', { class: 'mon' }, el('thead', null, el('tr', null, ['Bus', 'Id', 'Count', 'Last data'].map((t) => el('th', { text: t })))), body));
  }
  function onCan(f) {
    const key = f.bus + ' ' + f.id;
    let m = st.monitor.get(key);
    if (!m) {
      if (st.monitor.size >= MAX_IDS) { st.monitorFull = true; st.monitorDirty = true; return; }
      m = { bus: f.bus, id: f.id, count: 0, data: '' };
      st.monitor.set(key, m);
    }
    m.count++; m.data = f.data.map(hex2).join(' ');
    st.monitorDirty = true;
  }
  function renderMonitor() {
    if (!st.monitorDirty || !st.ui.mon) return;
    st.monitorDirty = false;
    const rows = [...st.monitor.values()].sort((a, b) => (a.bus + a.id).localeCompare(b.bus + b.id, undefined, { numeric: true }));
    st.ui.mon.body.replaceChildren(...rows.map((m) => el('tr', null, el('td', { text: m.bus }), el('td', { text: m.id }), el('td', { text: String(m.count) }), el('td', { text: m.data || '-' }))));
    if (!rows.length) st.ui.mon.body.append(el('tr', null, el('td', { colSpan: 4, class: 'status', text: 'Nothing received yet.' })));
    note(st.ui.mon.full, st.monitorFull ? `Showing the first ${MAX_IDS} ids; more are not listed.` : '');
  }

  // ---- whole panel -------------------------------------------------------
  function refresh() {
    refreshSignals();
    const r = st.ui.rawForm;
    if (r) {
      const sel = r.bus; const have = [...sel.options].map((o) => o.value).join();
      const want = ((st.ports && st.ports.can) || []).map((c) => c.bus);
      if (have !== want.join()) { const keep = sel.value; sel.replaceChildren(...want.map((b) => el('option', { value: b, text: b }))); if (want.includes(keep)) sel.value = keep; }
      r.send.disabled = !canSend(); r.stop.disabled = !canSend();
    }
    syncProbe();
  }

  function group(title, ...kids) { return el('section', { class: 'pg' }, el('h3', { text: title }), kids); }

  function build() {
    root.replaceChildren();
    st.ui = { msg: el('div', { class: 'status' }) };
    const sig = el('div', { class: 'sigs' });
    const raw = el('div'); const probe = el('div'); const mon = el('div');
    buildRaw(raw); buildProbe(probe); buildMonitor(mon);
    if (st.ctl) buildSignals(sig);
    else sig.append(el('div', { class: 'status', text: st.ctlError ? 'No controls description: ' + st.ctlError : 'Reading the controls…' }));
    root.append(el('div', { class: 'pgrid' },
      group('Vehicle', sig),
      el('div', { class: 'pcol' }, group('Raw CAN', raw), group('Route guidance probe', probe))),
      group('Monitor', mon), st.ui.msg);
    renderRawList(); renderMonitor(); refresh();
  }

  function stopAll() {
    api.cyclic.stop(null).catch(() => {});
    if (st.probe.id !== null) api.probe.stop(st.probe.id).catch(() => {});
  }

  // ---- called by app.js --------------------------------------------------
  const Panel = {
    // The run was started: build the panel (controls are read through the core).
    begin(family) {
      Panel.end(true);
      root = document.getElementById('bus-panels');
      Object.assign(st, { family, ctl: null, ctlError: null, ports: null, active: {}, touched: {}, raw: [], probe: { id: null, off: false } });
      st.monitor.clear(); st.monitorFull = false; st.monitorDirty = true;
      sub = [
        api.cyclic.onChanged(onCyclic),
        api.cyclic.onError((e) => say(`Sending stopped: ${e.error}`, 'bad')),
        api.probe.onEvent(onProbeEvent), api.probe.onExit(onProbeExit),
        window.HMIPorts.onCan(onCan),
      ];
      st.monTimer = setInterval(renderMonitor, 250);
      build();
      api.controls(family).then((c) => { if (st.family !== family) return; st.ctl = c; build(); })
        .catch((e) => { if (st.family !== family) return; st.ctlError = e.message; build(); });
    },
    // The core announced its ports.
    ports(p) { st.ports = p; if (root) refresh(); },
    // The run ended: everything stops, the panel stays readable but cannot send.
    end(quiet) {
      if (!st.family) return;
      stopAll();
      sub.forEach((f) => f()); sub = [];
      clearInterval(st.monTimer);
      Object.values(st.timers).forEach(clearTimeout);
      st.ports = null; st.active = {}; st.raw = [];
      if (!quiet && root) { refresh(); renderRawList(); renderMonitor(); }
      st.family = quiet ? null : st.family;
    },
  };
  window.ControlsPanel = Panel;
})();
