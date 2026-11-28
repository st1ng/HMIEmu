"""Events of the commands (docs/INTERFACE.md): one JSON object per line on standard output with --json, readable lines on
standard error without it. Thread safe: the run command writes from several threads."""
import json
import sys
import threading


class Events:
    def __init__(self, as_json):
        self.as_json = as_json
        self._lock = threading.Lock()

    def emit(self, event, **fields):
        obj = dict(event=event)
        obj.update(fields)
        with self._lock:
            if self.as_json:
                sys.stdout.write(json.dumps(obj, separators=(',', ':')) + '\n')
                sys.stdout.flush()
            else:
                sys.stderr.write(_readable(obj) + '\n')
                sys.stderr.flush()

    def log(self, text):
        self.emit('log', text=str(text))

    def progress(self, step, of, text):
        self.emit('progress', step=step, of=of, text=text)

    def done(self, ok, error=None):
        if ok: self.emit('done', ok=True)
        else: self.emit('done', ok=False, error=str(error))
        return 0 if ok else 1

    def state(self, state, text):
        self.emit('state', state=state, text=text)


def _readable(o):
    e = o.get('event')
    if e == 'log': return o['text']
    if e == 'progress': return '[%d/%d] %s' % (o['step'], o['of'], o['text'])
    if e == 'done': return 'done' if o.get('ok') else 'failed: %s' % o.get('error')
    if e == 'state': return 'state %s: %s' % (o['state'], o['text'])
    if e == 'frame': return 'frame %s #%d %s' % (o['display'], o['n'], o['path'])
    if e == 'can': return 'can %s %s %s %s' % (o['bus'], o['dir'], o['id'], o['data'])
    return json.dumps(o, separators=(',', ':'))
