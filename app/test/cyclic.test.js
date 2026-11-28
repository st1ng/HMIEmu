'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { CyclicSenders } = require('../lib/cyclic');

// Fake timers: run(ms) advances time and fires the intervals that fall due, in order.
function fakeTimers() {
  let now = 0; let seq = 0;
  const t = new Map();
  return {
    setInterval(fn, ms) { const id = ++seq; t.set(id, { fn, ms, next: now + ms }); return id; },
    clearInterval(id) { t.delete(id); },
    count: () => t.size,
    run(ms) {
      const end = now + ms;
      for (;;) {
        let best = null;
        for (const [id, x] of t) if (x.next <= end && (!best || x.next < best.x.next)) best = { id, x };
        if (!best) break;
        now = best.x.next; best.x.next += best.x.ms; best.x.fn();
      }
      now = end;
    },
  };
}
function counter(tag) { let n = 0; return { next: () => ({ id: tag, n: n++ }), setValues(v) { this.v = v; } }; }
function make(opts = {}) {
  const sent = []; const changes = []; const errors = []; const timers = fakeTimers();
  const c = new CyclicSenders({
    send: (f) => { if (opts.fail && opts.fail()) throw new Error('port is not open'); sent.push(f); },
    onChange: (l) => changes.push(l), onError: (k, e) => errors.push([k, e.message]), timers,
  });
  return { c, sent, changes, errors, timers };
}

test('start sends at once, then at each period', () => {
  const { c, sent, timers } = make();
  c.start('a', { kind: 'signal', label: 'A', items: [{ name: 'x', sender: counter('x'), period_ms: 20 }, { name: 'y', sender: counter('y'), period_ms: 100 }] });
  assert.deepStrictEqual(sent.map((f) => f.id), ['x', 'y']);
  timers.run(100);
  assert.strictEqual(sent.filter((f) => f.id === 'x').length, 6);
  assert.strictEqual(sent.filter((f) => f.id === 'y').length, 2);
  assert.deepStrictEqual(sent.filter((f) => f.id === 'x').map((f) => f.n), [0, 1, 2, 3, 4, 5]);
});

test('period 0 sends once and starts no timer', () => {
  const { c, sent, timers } = make();
  c.start('a', { kind: 'raw', label: 'A', items: [{ name: 'x', sender: counter('x'), period_ms: 0 }] });
  assert.strictEqual(timers.count(), 0);
  timers.run(1000);
  assert.strictEqual(sent.length, 1);
});

test('stop clears timers and nothing more is sent; stop of unknown key is false', () => {
  const { c, sent, timers } = make();
  c.start('a', { kind: 'raw', label: 'A', items: [{ name: 'x', sender: counter('x'), period_ms: 10 }] });
  assert.strictEqual(c.stop('a'), true);
  assert.strictEqual(timers.count(), 0);
  const n = sent.length;
  timers.run(100);
  assert.strictEqual(sent.length, n);
  assert.strictEqual(c.stop('a'), false);
  assert.strictEqual(c.list().length, 0);
});

test('starting a key again replaces it without leaving old timers', () => {
  const { c, sent, timers } = make();
  c.start('a', { kind: 'raw', label: 'A', items: [{ name: 'x', sender: counter('old'), period_ms: 10 }] });
  c.start('a', { kind: 'raw', label: 'A', items: [{ name: 'x', sender: counter('new'), period_ms: 10 }] });
  assert.strictEqual(timers.count(), 1);
  sent.length = 0;
  timers.run(30);
  assert.ok(sent.length === 3 && sent.every((f) => f.id === 'new'));
});

test('a failing first send throws and leaves nothing running', () => {
  let bad = true;
  const { c, timers } = make({ fail: () => bad });
  assert.throws(() => c.start('a', { kind: 'raw', label: 'A', items: [{ name: 'x', sender: counter('x'), period_ms: 10 }] }), /not open/);
  assert.strictEqual(timers.count(), 0);
  assert.strictEqual(c.has('a'), false);
  bad = false;
});

test('a send failing later stops that entry and reports the error once', () => {
  let bad = false;
  const { c, errors, timers, sent } = make({ fail: () => bad });
  c.start('a', { kind: 'raw', label: 'A', items: [{ name: 'x', sender: counter('x'), period_ms: 10 }] });
  c.start('b', { kind: 'raw', label: 'B', items: [{ name: 'y', sender: counter('y'), period_ms: 10 }] });
  bad = true;
  timers.run(50);
  assert.strictEqual(c.list().length, 0);
  assert.strictEqual(timers.count(), 0);
  assert.strictEqual(errors.length, 2);
  bad = false;
  const n = sent.length;
  timers.run(100);
  assert.strictEqual(sent.length, n);
});

test('stopAll stops every entry and reports one change', () => {
  const { c, changes, timers } = make();
  c.start('a', { kind: 'raw', label: 'A', items: [{ name: 'x', sender: counter('x'), period_ms: 10 }] });
  c.start('b', { kind: 'signal', label: 'B', items: [{ name: 'y', sender: counter('y'), period_ms: 10 }] });
  const before = changes.length;
  c.stopAll();
  assert.strictEqual(timers.count(), 0);
  assert.strictEqual(changes.length, before + 1);
  assert.deepStrictEqual(changes[changes.length - 1], []);
  c.stopAll();
  assert.strictEqual(changes.length, before + 1); // nothing to stop, no change
});

test('setValues reaches the sender of a running entry; unknown message throws', () => {
  const { c } = make();
  const s = counter('x');
  c.start('a', { kind: 'signal', label: 'A', items: [{ name: 'x', sender: s, period_ms: 10 }] });
  c.setValues('a', 'x', { v: 1 });
  assert.deepStrictEqual(s.v, { v: 1 });
  assert.throws(() => c.setValues('a', 'nope', {}), /not sending/);
  assert.throws(() => c.setValues('zzz', 'x', {}), /not sending/);
});

test('list gives key, kind, label, meta and messages', () => {
  const { c } = make();
  c.start('a', { kind: 'raw', label: 'A', meta: { id: '1A1' }, items: [{ name: 'x', sender: counter('x'), period_ms: 10 }] });
  assert.deepStrictEqual(c.list(), [{ key: 'a', kind: 'raw', label: 'A', meta: { id: '1A1' }, messages: [{ name: 'x', period_ms: 10 }] }]);
});
