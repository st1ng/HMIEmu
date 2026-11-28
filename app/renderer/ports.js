'use strict';
// Small module for other renderer code: talks to the buses through the
// preload bridge (the main process owns the UDP sockets).
// Usage: HMIPorts.sendCan('k-can', '1A1', [0, 17]); HMIPorts.onCan(f => ...)
(function (root) {
  const bridge = () => {
    if (!root.hmiemu) throw new Error('bridge not available');
    return root.hmiemu.ports;
  };

  function toBytes(d) {
    if (d == null) return [];
    if (typeof d === 'string') {
      const h = d.replace(/[\s:,-]/g, '').replace(/^0x/i, '');
      if (h.length % 2 || /[^0-9a-f]/i.test(h)) throw new Error('data must be hex bytes');
      return (h.match(/../g) || []).map((x) => parseInt(x, 16));
    }
    return Array.from(d);
  }

  const HMIPorts = {
    toBytes,
    // bus: name from the ports event (null = first CAN bus); id: hex string or number;
    // dataBytes: array, Uint8Array or hex string, up to 8 bytes.
    sendCan(bus, id, dataBytes, extended) {
      const data = toBytes(dataBytes);
      if (data.length > 8) return Promise.reject(new Error('at most 8 data bytes'));
      return bridge().sendCan(bus || null, id, data, extended);
    },
    // cb({bus, id: 'HEX', data: [bytes], dir}) for each frame the unit sends. Returns an unsubscribe function.
    onCan(cb) {
      return bridge().onCan((ev) => cb({ bus: ev.bus, id: String(ev.id), data: toBytes(ev.data || ''), dir: ev.dir }));
    },
    // msg: {device, fblock, inst, func, op, data}
    sendMost(msgOrDevice, fblock, inst, func, op, data) {
      const m = typeof msgOrDevice === 'object' ? msgOrDevice
        : { device: msgOrDevice, fblock, inst, func, op, data: toBytes(data) };
      return bridge().sendMost(m);
    },
    sendPower(on) { return bridge().sendPower(!!on); },
    getPorts() { return bridge().get(); },
    onPorts(cb) { return bridge().onChanged(cb); },
  };
  root.HMIPorts = HMIPorts;
})(window);
