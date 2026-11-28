'use strict';
const { contextBridge, ipcRenderer } = require('electron');

async function call(channel, ...args) {
  const r = await ipcRenderer.invoke(channel, ...args);
  if (!r.ok) throw new Error(r.error);
  return r.value;
}
function listen(channel, cb) {
  const fn = (_e, payload) => cb(payload);
  ipcRenderer.on(channel, fn);
  return () => ipcRenderer.removeListener(channel, fn);
}

contextBridge.exposeInMainWorld('hmiemu', {
  getSettings: () => call('settings:get'),
  setSettings: (patch) => call('settings:set', patch),
  chooseFolder: (start) => call('dialog:folder', start),
  start: (command, args) => call('core:start', command, args || []),
  stop: () => call('core:stop'),
  onEvent: (cb) => listen('core:event', cb),
  onExit: (cb) => listen('core:exit', cb),
  onRaw: (cb) => listen('core:raw', cb),   // { display, n, width, height, data: Uint8Array R G B } (run --raw-pictures)
  ports: {
    get: () => call('ports:get'),
    onChanged: (cb) => listen('ports:changed', cb),
    sendCan: (bus, id, data, extended) => call('ports:can', bus, id, data, extended),
    sendMost: (msg) => call('ports:most', msg),
    sendPower: (on) => call('ports:power', !!on),
    onCan: (cb) => listen('core:can', cb),
  },
  // The family's controls description (`controls <family> --json`), read through the core.
  controls: (family) => call('controls:get', family),
  // Cyclic senders run in the main process; the renderer only sets what to send.
  cyclic: {
    set: (family, signal, arg) => call('cyclic:set', { family, signal, arg }),
    stop: (key) => call('cyclic:stop', key == null ? null : key),
    list: () => call('cyclic:list'),
    sendRaw: (req) => call('raw:send', req),          // { bus, id, data, extended, period_ms }
    stopRaw: (bus, id) => call('raw:stop', { bus, id }),
    onChanged: (cb) => listen('cyclic:changed', cb),
    onError: (cb) => listen('cyclic:error', cb),
  },
  // Outside senders (probe): they use the announced ports of the run.
  probe: {
    run: (family, args) => call('probe:run', family, args || []),
    stop: (id) => call('probe:stop', id),
    onEvent: (cb) => listen('probe:event', cb),
    onExit: (cb) => listen('probe:exit', cb),
  },
});
