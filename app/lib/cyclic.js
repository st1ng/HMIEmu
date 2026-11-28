'use strict';
// Cyclic senders for the main process. Each entry (a signal, or a raw periodic frame) keeps its items sent at their
// own period. The renderer only asks for what to send; these timers do the sending. No Electron here: the send
// function and the timers are given, so the logic can be tested.

class CyclicSenders {
  // send(frame): sends one frame, throws if it cannot (for example the port is closed).
  // onChange(list): called after every change with the list of entries. onError(key, err): a periodic send failed.
  constructor({ send, onChange, onError, timers }) {
    this.send = send;
    this.onChange = onChange || (() => {});
    this.onError = onError || (() => {});
    this.timers = timers || { setInterval, clearInterval };
    this.map = new Map();
  }

  has(key) { return this.map.has(key); }

  entries() { return [...this.map.values()]; }

  list() {
    return this.entries().map((e) => ({
      key: e.key, kind: e.kind, label: e.label, meta: e.meta,
      messages: e.items.map((i) => ({ name: i.name, period_ms: i.period_ms })),
    }));
  }

  // items: [{ name, sender (object with next() and optional setValues()), period_ms }]. Sends the first frames at once.
  // Throws (and leaves nothing running) if the first send fails.
  start(key, { kind, label, meta, items }) {
    this.stop(key, false);
    const e = {
      key, kind, label, meta: meta || {},
      items: items.map((i) => ({ name: i.name, sender: i.sender, period_ms: i.period_ms || 0, timer: null })),
    };
    this.map.set(key, e);
    try {
      for (const it of e.items) {
        this.send(it.sender.next());
        if (it.period_ms > 0) {
          it.timer = this.timers.setInterval(() => this.fire(e, it), it.period_ms);
        }
      }
    } catch (err) {
      this.stop(key, false);
      this.onChange(this.list());
      throw err;
    }
    this.onChange(this.list());
  }

  fire(e, it) {
    if (this.map.get(e.key) !== e) return;
    try {
      this.send(it.sender.next());
    } catch (err) {
      this.stop(e.key);
      this.onError(e.key, err);
    }
  }

  // Change the values of one message of a running entry (its counter keeps going).
  setValues(key, name, values) {
    const e = this.map.get(key);
    const it = e && e.items.find((i) => i.name === name);
    if (!it) throw new Error(`${key} is not sending ${name}`);
    it.sender.setValues(values);
  }

  stop(key, notify = true) {
    const e = this.map.get(key);
    if (!e) return false;
    for (const it of e.items) if (it.timer) this.timers.clearInterval(it.timer);
    this.map.delete(key);
    if (notify) this.onChange(this.list());
    return true;
  }

  stopAll() {
    const keys = [...this.map.keys()];
    keys.forEach((k) => this.stop(k, false));
    if (keys.length) this.onChange(this.list());
  }
}

module.exports = { CyclicSenders };
