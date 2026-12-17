'use strict';
(function () {
  const api = window.hmiemu;
  const $ = (id) => document.getElementById(id);
  const MAX_LOG = 2000;

  const S = {
    psdz: null, scan: null, family: null, doctor: null,
    reached: 1, current: 1, runVariant: '', busy: false, running: false,
  };

  // ---- helpers -----------------------------------------------------------
  function el(tag, props, ...kids) {
    const e = document.createElement(tag);
    if (props) for (const [k, v] of Object.entries(props)) {
      if (k === 'class') e.className = v; else if (k === 'text') e.textContent = v; else e[k] = v;
    }
    kids.flat().forEach((k) => { if (k != null) e.append(k); });
    return e;
  }
  function logTo(pre, text) {
    pre.hidden = false;
    pre.append(text + '\n');
    while (pre.childNodes.length > MAX_LOG) pre.removeChild(pre.firstChild);
    pre.scrollTop = pre.scrollHeight;
  }
  function setStatus(node, text, cls) { node.textContent = text || ''; node.className = 'status' + (cls ? ' ' + cls : ''); }

  // Run one core command. Handlers: onEvent(ev). Resolves {code, error, doneEvent}.
  function runJob(command, args, onEvent) {
    return new Promise((resolve, reject) => {
      let id = null; let offE; let offX; let doneEv = null; const early = [];
      const finish = (x) => { offE(); offX(); resolve({ ...x, done: doneEv }); };
      offE = api.onEvent((ev) => {
        if (id === null) { early.push(ev); return; }
        if (ev.job !== id) return;
        if (ev.event === 'done') doneEv = ev;
        onEvent(ev);
      });
      offX = api.onExit((x) => { if (id !== null && x.job === id) finish(x); else if (id === null) early.push({ exit: x }); });
      api.start(command, args).then((j) => {
        id = j;
        for (const ev of early) {
          if (ev.exit) { if (ev.exit.job === id) finish(ev.exit); continue; }
          if (ev.job === id) { if (ev.event === 'done') doneEv = ev; onEvent(ev); }
        }
      }).catch((e) => { offE(); offX(); reject(e); });
    });
  }

  // ---- steps -------------------------------------------------------------
  function show(step) {
    S.current = step;
    S.reached = Math.max(S.reached, step);
    for (let i = 1; i <= 4; i++) $('step' + i).hidden = i !== step;
    document.querySelectorAll('#steps li').forEach((li) => {
      const n = +li.dataset.step;
      li.classList.toggle('current', n === step);
      li.classList.toggle('reach', n <= S.reached);
      li.classList.toggle('done', n < step);
    });
  }
  document.querySelectorAll('#steps li').forEach((li) => {
    li.querySelector('button').addEventListener('click', () => {
      const n = +li.dataset.step;
      if (n <= S.reached && !S.busy && !S.running) show(n);
    });
  });
  function setBusy(b) {
    S.busy = b;
    $('choose').disabled = b; $('rescan').disabled = b || !S.psdz;
    $('variant').disabled = b; $('recheck').disabled = b; $('start-setup').disabled = b;
    updateInstallButtons();
  }

  // ---- step 1: scan ------------------------------------------------------
  async function chooseFolder() {
    try {
      const p = await api.chooseFolder(S.psdz);
      if (!p) return;
      S.psdz = p;
      await api.setSettings({ psdz: p });
      scan();
    } catch (e) { setStatus($('scan-status'), e.message, 'bad'); }
  }
  async function scan() {
    $('psdz-path').textContent = S.psdz; $('psdz-path').title = S.psdz;
    $('s1').textContent = S.psdz.split('/').filter(Boolean).pop() || S.psdz;
    $('families').replaceChildren();
    setStatus($('scan-status'), 'Scanning…');
    setBusy(true);
    let result = null;
    try {
      const r = await runJob('scan', [S.psdz], (ev) => {
        if (ev.event === 'scan') result = ev;
        if (ev.event === 'stderr') console.warn('scan:', ev.text);
      });
      if (!result) throw new Error(r.error || 'The scan returned no result.');
      S.scan = result;
      renderFamilies();
    } catch (e) { setStatus($('scan-status'), e.message, 'bad'); }
    setBusy(false);
  }
  function renderFamilies() {
    const box = $('families');
    box.replaceChildren();
    // Supported families first (fully, then partly), the rest after them; inside a group the order of the scan stays (the sort is stable).
    const isUsable = (f) => !!f.id && f.support !== 'none';
    const rank = (f) => (!isUsable(f) ? 2 : f.support === 'full' ? 0 : 1);
    const fams = [...(S.scan.families || [])].sort((a, b) => rank(a) - rank(b));
    if (!fams.length) { setStatus($('scan-status'), 'No clusters or head-up displays found in this folder.', 'bad'); return; }
    const nUsable = fams.filter(isUsable).length;
    const nOther = fams.length - nUsable;
    setStatus($('scan-status'), `${nUsable} supported ${nUsable === 1 ? 'family' : 'families'} found` + (nOther ? `, ${nOther} not supported yet.` : '.'));
    let group = null;
    fams.forEach((f) => {
      const usable = isUsable(f);
      if (nUsable && nOther && group !== usable) {   // headings only when both kinds are there
        group = usable;
        box.append(el('div', { class: 'group', text: usable ? 'Supported' : 'Not supported yet' }));
      }
      const units = [];
      (f.variants || []).forEach((v) => (v.units || []).forEach((u) => units.push({ v: v.name, u })));
      const card = el('div', { class: 'card' + (usable ? '' : ' off') });
      card.append(el('div', { class: 'top' },
        el('span', { class: 'name', text: f.name || f.id || 'Unrecognised unit' }),
        el('span', { class: 'badge ' + (f.support || 'none'), text: f.support === 'full' ? 'fully supported' : f.support === 'partial' ? 'partly supported' : 'not supported' }),
        (f.displays || []).length ? el('span', { class: 'badge', text: f.displays.join(' + ') }) : null,
        el('span', { class: 'grow' }),
        usable ? el('button', { class: 'primary', type: 'button', text: 'Choose', onclick: () => chooseFamily(f) }) : null));
      if (f.how) card.append(el('p', { class: 'note' }, el('strong', { text: 'How it runs: ' }), f.how));
      if (f.note) card.append(el('p', { class: 'note', text: f.note }));
      if ((f.cars || []).length) {
        const p = el('p', { class: 'note', text: 'Built into: ' + f.cars.map((c) => c.chassis).join(' ') });
        p.title = f.cars.map((c) => (c.name ? `${c.chassis} ${c.name}` : c.chassis)).join('\n');
        card.append(p);
      }
      if (units.length) {
        const ul = el('ul');
        units.forEach(({ v, u }) => ul.append(el('li', { text: `${v}: ${u.kind} ${u.id} ${u.version || ''}${u.present === false ? ' (file missing)' : ''}` })));
        card.append(el('details', null, el('summary', { text: `${(f.variants || []).length} variant(s), ${units.length} unit(s)` }), ul));
      }
      box.append(card);
    });
  }
  function familyName() { return (S.family && (S.family.name || S.family.id)) || ''; }
  function chooseFamily(f) {
    if (!S.running) { resetScreens(); $('run-log').replaceChildren(); $('run-log').hidden = true; setStatus($('run-text'), ''); }   // the pictures of the last family are not the new one's
    S.family = f; S.runVariant = ''; S.doctor = null;
    api.setSettings({ family: f.id });
    ['fam2', 'fam3', 'fam4'].forEach((i) => { $(i).textContent = familyName(); });
    $('s2').textContent = f.id; $('s3').textContent = ''; $('s4').textContent = '';
    S.reached = 1; resetSetup();
    show(2);
    doctor();
  }

  // ---- step 2: doctor / install -----------------------------------------
  async function doctor() {
    $('reqs').replaceChildren();
    setStatus($('doctor-status'), 'Checking requirements…');
    setBusy(true);
    let result = null;
    try {
      const r = await runJob('doctor', [S.family.id], (ev) => { if (ev.event === 'doctor') result = ev; });
      if (!result) throw new Error(r.error || 'The check returned no result.');
      S.doctor = result;
      renderReqs();
    } catch (e) { setStatus($('doctor-status'), e.message, 'bad'); }
    setBusy(false);
  }
  function missing() { return ((S.doctor && S.doctor.requirements) || []).filter((r) => !r.present && !r.optional); }   // an optional one does not block
  function updateInstallButtons() {
    const m = missing();
    $('install-all').disabled = S.busy || !m.length;
    document.querySelectorAll('#reqs button[data-req]').forEach((b) => { b.disabled = S.busy; });
    $('to-setup').disabled = S.busy || !S.doctor || m.length > 0;
  }
  function renderReqs() {
    const box = $('reqs');
    box.replaceChildren();
    const reqs = S.doctor.requirements || [];
    reqs.forEach((r) => {
      const card = el('div', { class: 'card' });
      const left = el('div', null,
        el('div', { class: 'top' },
          el('span', { class: 'name', text: r.name || r.id }),
          el('span', { class: 'badge ' + (r.present ? 'ok' : r.optional ? '' : 'bad'), text: r.present ? 'present' + (r.version ? ' ' + r.version : '') : r.optional ? 'optional, not installed' : 'missing' })),
        el('div', { class: 'why', text: r.why || '' }));
      const right = el('div');
      if (!r.present && r.install) {
        right.append(el('button', { type: 'button', text: 'Install', onclick: () => install([r.id]) }));
        right.firstChild.dataset.req = r.id;
        const i = r.install;
        left.append(el('div', { class: 'meta', text: `Would install by: ${i.how || '?'}${i.size ? ' · ' + i.size : ''}${i.time ? ' · ' + i.time : ''}` }));
        if ((i.commands || []).length) left.append(el('pre', { text: i.commands.join('\n') }));
      }
      card.append(el('div', { class: 'req' }, left, right));
      box.append(card);
    });
    const m = missing();
    setStatus($('doctor-status'), m.length ? `${m.length} requirement(s) missing.` : 'All requirements are present.', m.length ? 'bad' : 'ok');
    updateInstallButtons();
  }
  async function install(only) {
    $('install-job').hidden = false;
    const bar = $('install-bar'); bar.value = 0; bar.max = 1;
    const log = $('install-log'); log.replaceChildren();
    setStatus($('install-text'), 'Starting…');
    setBusy(true);
    const args = [S.family.id]; if (only) args.push('--only', only.join(','));
    let ok = false;
    try {
      const r = await runJob('install', args, (ev) => {
        if (ev.event === 'progress') { bar.max = ev.of || 1; bar.value = ev.step || 0; setStatus($('install-text'), `Step ${ev.step} of ${ev.of}: ${ev.text || ''}`); }
        else if (ev.event === 'log') logTo(log, ev.text);
        else if (ev.event === 'stderr') logTo(log, ev.text);
      });
      ok = r.done ? r.done.ok : r.code === 0;
      setStatus($('install-text'), ok ? 'Install finished.' : 'Install failed: ' + ((r.done && r.done.error) || r.error || 'unknown error'), ok ? 'ok' : 'bad');
    } catch (e) { setStatus($('install-text'), e.message, 'bad'); }
    setBusy(false);
    doctor();
  }
  $('install-all').addEventListener('click', () => install(null));
  $('recheck').addEventListener('click', doctor);
  $('to-setup').addEventListener('click', () => {
    if (S.reached < 3 || S.family.id !== 'bmw-f3x-6wa') prepareSetup();
    show(3);
  });

  // ---- step 3: set-up ----------------------------------------------------
  function resetSetup() {
    $('setup-bar').hidden = true; $('setup-log').replaceChildren(); $('setup-log').hidden = true;
    setStatus($('setup-text'), ''); $('to-run').hidden = true; $('cancel-setup').hidden = true;
  }
  function prepareSetup() {
    const sel = $('variant');
    sel.replaceChildren(el('option', { value: '', text: 'default' }));
    const names = ((S.family && S.family.variants) || []).map((v) => v.name).filter(Boolean);
    names.forEach((n) => sel.append(el('option', { value: n, text: n })));
    const sixWA = S.family && S.family.id === 'bmw-f3x-6wa';
    if (sixWA) {
      const found = (S.family.variants || []).some(v => (v.units || []).some(u => u.present && /^0*110b$/i.test(u.id)));
      const text = 'CT_M_01 without HUD' + (found ? ' (110b)' : ' (110b missing from scan)');
      sel.append(el('option', { value: 'ct-m-01-no-hud', text }));
    }
    $('variant-wrap').hidden = !sixWA && names.length < 2;
  }
  function invalidateSetup() {
    resetSetup();
    if (S.family.id !== 'bmw-f3x-6wa') return;
    S.runVariant = '';
    $('s3').textContent = ''; $('s4').textContent = '';
    S.reached = 3; show(3);
  }
  $('variant').addEventListener('change', () => { if (S.family.id === 'bmw-f3x-6wa') invalidateSetup(); });
  async function setup() {
    invalidateSetup();
    const bar = $('setup-bar'); bar.hidden = false; bar.value = 0; bar.max = 1;
    const log = $('setup-log');
    setStatus($('setup-text'), 'Starting…');
    setBusy(true); $('cancel-setup').hidden = false;
    const args = [S.family.id, '--psdz', S.psdz];
    const variant = $('variant').value;
    if (variant) args.push('--variant', variant);
    try {
      const r = await runJob('setup', args, (ev) => {
        if (ev.event === 'progress') { bar.max = ev.of || 1; bar.value = ev.step || 0; setStatus($('setup-text'), `Step ${ev.step} of ${ev.of}: ${ev.text || ''}`); }
        else if (ev.event === 'log' || ev.event === 'stderr') logTo(log, ev.text);
      });
      const ok = r.done ? r.done.ok : r.code === 0;
      if (ok) {
        S.runVariant = S.family.id === 'bmw-f3x-6wa' ? variant : '';
        bar.value = bar.max;
        setStatus($('setup-text'), 'Set-up finished.', 'ok'); $('to-run').hidden = false; $('s3').textContent = 'done';
      } else setStatus($('setup-text'), 'Set-up failed: ' + ((r.done && r.done.error) || r.error || 'unknown error'), 'bad');
    } catch (e) { setStatus($('setup-text'), e.message, 'bad'); }
    $('cancel-setup').hidden = true;
    setBusy(false);
  }
  $('start-setup').addEventListener('click', setup);
  $('cancel-setup').addEventListener('click', () => api.stop());
  $('to-run').addEventListener('click', () => show(4));

  // ---- step 4: run -------------------------------------------------------
  const shown = { cluster: false, hud: false };
  function setRunState(state, text) {
    const b = $('run-state');
    b.textContent = state; b.className = 'badge ' + (state === 'running' ? 'ok' : state === 'booting' ? 'warn' : '');
    setStatus($('run-text'), text || '');
    $('s4').textContent = state;
  }
  // The pictures of `run --raw-pictures` are drawn with WebGL (every picture the unit finishes, no PNG to decode); the PNG of a
  // `frame` event is used when WebGL is not there or its context is lost (then four pictures a second).
  const raw = { on: false, latest: {}, screens: {}, scheduled: 0 };
  function rawDisplay(f) { return f.display === 'hud' ? 'hud' : f.display === 'cluster' ? 'cluster' : null; }
  function rawOff() {
    raw.on = false; raw.latest = {};
    ['cluster', 'hud'].forEach((d) => { $('gl-' + d).hidden = true; });
  }
  function paintRaw() {
    raw.scheduled = 0;
    for (const d of ['cluster', 'hud']) {
      const f = raw.latest[d]; raw.latest[d] = null;
      if (!f || !raw.on) continue;
      const canvas = $('gl-' + d);
      if (!raw.screens[d]) raw.screens[d] = window.GlScreen.create(canvas);
      if (!raw.screens[d] || !raw.screens[d].draw(f.width, f.height, f.data)) { rawOff(); return; }
      canvas.hidden = false; $('img-' + d).hidden = true; canvas.parentElement.querySelector('.ph').hidden = true;
      $('cap-' + d).textContent = `${f.width}×${f.height} · frame ${f.n}`;
    }
  }
  api.onRaw((f) => {
    const d = rawDisplay(f);
    if (!d || !raw.on) return;
    raw.latest[d] = f;
    if (!raw.scheduled) raw.scheduled = requestAnimationFrame(paintRaw);
  });
  function onFrame(ev) {
    const d = ev.display === 'hud' ? 'hud' : ev.display === 'cluster' ? 'cluster' : null;
    if (!d || !ev.url) return;
    if (raw.on && ev.raw) return;                           // the canvas shows it
    $('gl-' + d).hidden = true;
    const img = $('img-' + d);
    // Reload the file on each event: the URL changes with the frame number.
    img.onload = () => {
      img.hidden = false; img.parentElement.querySelector('.ph').hidden = true;
      $('cap-' + d).textContent = `${img.naturalWidth}×${img.naturalHeight} · frame ${ev.n}`;
    };
    img.src = ev.url + '?n=' + encodeURIComponent(ev.n) + '&t=' + Date.now();
    shown[d] = true;
  }
  function resetScreens() {
    ['cluster', 'hud'].forEach((d) => {
      $('gl-' + d).hidden = true; raw.latest[d] = null;
      const img = $('img-' + d); img.hidden = true; img.removeAttribute('src');
      img.parentElement.querySelector('.ph').hidden = false; $('cap-' + d).textContent = '';
    });
  }
  function updatePortsUi(p) {
    $('power').disabled = !(p && p.power);
    window.ControlsPanel.ports(p);
  }
  async function startRun() {
    resetScreens(); $('run-log').replaceChildren();
    S.running = true; $('start-run').disabled = true; $('stop-run').disabled = false;
    $('power').checked = true;
    window.ControlsPanel.begin(S.family.id);
    setRunState('booting', 'Starting…');
    const finalize = (msg, cls) => {
      S.running = false; $('start-run').disabled = false; $('stop-run').disabled = true;
      $('power').disabled = true;
      window.ControlsPanel.end();
      setRunState('stopped', msg || '');
      if (cls) $('run-text').classList.add(cls);
    };
    try {
      raw.on = !!(window.GlScreen && window.GlScreen.supported());
      const args = raw.on ? [S.family.id, '--raw-pictures'] : [S.family.id];
      if (S.runVariant) args.push('--variant', S.runVariant);
      const r = await runJob('run', args, (ev) => {
        switch (ev.event) {
          case 'ports': updatePortsUi(ev); break;
          case 'state': setRunState(ev.state, ev.text); break;
          case 'frame': onFrame(ev); break;
          case 'log': case 'stderr': logTo($('run-log'), ev.text); break;
          default: break;
        }
      });
      finalize(r.code === 0 || r.signal ? 'Stopped.' : 'The core ended with an error: ' + (r.error || 'code ' + r.code), r.code === 0 || r.signal ? null : 'bad');
    } catch (e) { finalize(e.message, 'bad'); }
  }
  $('start-run').addEventListener('click', startRun);
  $('stop-run').addEventListener('click', () => { $('stop-run').disabled = true; setStatus($('run-text'), 'Stopping…'); api.stop(); });
  $('power').addEventListener('change', (e) => {
    window.HMIPorts.sendPower(e.target.checked).catch((err) => setStatus($('run-text'), err.message, 'bad'));
  });

  // ---- start -------------------------------------------------------------
  $('choose').addEventListener('click', chooseFolder);
  $('rescan').addEventListener('click', () => S.psdz && scan());
  (async function init() {
    show(1);
    try {
      const s = await api.getSettings();
      if (s.psdz) { S.psdz = s.psdz; $('psdz-path').textContent = s.psdz; $('rescan').disabled = false; scan(); }
    } catch (e) { setStatus($('scan-status'), e.message, 'bad'); }
  })();
})();
