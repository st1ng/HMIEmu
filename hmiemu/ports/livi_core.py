"""Client of LIVI's core socket (docs/INTERFACE.md, `bridge livi`; docs/CONTROLS.md, section 3).

LIVI (github.com/f-io/LIVI, GPL-3.0) is an open-source CarPlay and Android Auto head unit. Its core process keeps a state (sessions,
navigation, telemetry, ...) and serves it on a unix socket to its own windows and to tools. The protocol is described here in our own
words, from LIVI's crates `livi-core-proto` (message.rs, frame.rs, patch.rs, runtime.rs; protocol number 11) and `livi-core-client`:

- A message is a 4-byte length (little endian) and that many bytes of JSON; an object whose "type" names the message.
- The client sends {"type":"hello","protocol":11,"client":"<name>"}. The core answers {"type":"welcome","protocol","version","rev",
  "state":{<section>: ...}} with the whole state, or {"type":"refused","reason":...} and closes.
- Then {"type":"patch","rev":N,"ops":[...]} messages: an op is {"op":"set","path":[keys],"value":V} or {"op":"remove","path":[keys]};
  a set with an empty path replaces the whole state. A path that cannot be followed is skipped (LIVI's own client does the same).
- The client may send {"type":"action","id":N,"action":{"kind":"show","screen":"cluster","front":"cluster"}} (and other actions; LIVI's `Action` enum). Other messages
  ("reply", "spectrum", "openPage", "key") are of no use to a bridge and are skipped.
- The socket: $LIVI_CORE_SOCKET, else $XDG_RUNTIME_DIR/livi/core.sock, else <temporary folder>/livi-<user id>/core.sock.

Not checked against a running LIVI (none was available); checked against the test's stand-in of the socket (tests/test_livi_bridge.py)."""
import json
import os
import socket
import struct
import tempfile

PROTOCOL = 11
MAX_FRAME = 16 << 20


def socket_path(environ=None, uid=None):
    env = os.environ if environ is None else environ
    if env.get('LIVI_CORE_SOCKET'): return env['LIVI_CORE_SOCKET']
    if env.get('XDG_RUNTIME_DIR'): return os.path.join(env['XDG_RUNTIME_DIR'], 'livi', 'core.sock')
    tmp = env.get('TMPDIR') or tempfile.gettempdir()
    return os.path.join(tmp, 'livi-%d' % (os.getuid() if uid is None else uid), 'core.sock')


def encode(msg):
    body = json.dumps(msg, separators=(',', ':')).encode()
    return struct.pack('<I', len(body)) + body


class Decoder:
    """Cuts a byte stream into messages; a body that is not JSON is skipped, an oversize length raises ValueError."""

    def __init__(self):
        self.buf = bytearray()

    def push(self, chunk):
        self.buf += chunk
        out = []
        while len(self.buf) >= 4:
            n, = struct.unpack_from('<I', self.buf, 0)
            if n > MAX_FRAME: raise ValueError('a message of %d bytes is larger than %d' % (n, MAX_FRAME))
            if len(self.buf) < 4 + n: break
            body = bytes(self.buf[4:4 + n]); del self.buf[:4 + n]
            try: out.append(json.loads(body))
            except ValueError: continue
        return out


def apply_op(doc, op):
    """Applies one patch op to the state document (a dict) in place; returns the section (first key of the path, '' for the whole
    state) or None when the op could not be applied."""
    path = op.get('path')
    if not isinstance(path, list) or not all(isinstance(k, str) for k in path): return None
    kind = op.get('op')
    if kind == 'set':
        if not path:
            if not isinstance(op.get('value'), dict): return None
            doc.clear(); doc.update(op['value']); return ''
        node = doc
        for k in path[:-1]:
            node = node.get(k) if isinstance(node, dict) else None
        if not isinstance(node, dict): return None
        node[path[-1]] = op.get('value'); return path[0]
    if kind == 'remove':
        if not path: return None
        node = doc
        for k in path[:-1]:
            node = node.get(k) if isinstance(node, dict) else None
        if not isinstance(node, dict) or path[-1] not in node: return None
        del node[path[-1]]; return path[0]
    return None


class Client:
    """One connection to the core. connect() raises OSError when nobody listens. feed() takes what the socket delivered and returns
    (events, changed sections): events are ('welcome', version), ('refused', reason); the mirror of the state is `state`."""

    def __init__(self, name='hmiemu', protocol=PROTOCOL):
        self.name = name; self.protocol = protocol; self.sock = None; self.state = {}; self.dec = Decoder(); self.welcomed = False

    def connect(self, path):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.settimeout(2.0); s.connect(path); s.sendall(encode(dict(type='hello', protocol=self.protocol, client=self.name)))
        except OSError:
            s.close(); raise
        s.setblocking(False); self.sock = s; self.state = {}; self.dec = Decoder(); self.welcomed = False

    def close(self):
        if self.sock:
            try: self.sock.close()
            except OSError: pass
        self.sock = None; self.welcomed = False

    def act(self, kind, **fields):
        """An action for the core (message "action", id, action {kind, ...}); True when it was sent. Answers ("reply") are not waited for."""
        self.action_id = getattr(self, 'action_id', 0) + 1
        try: self.sock.sendall(encode(dict(type='action', id=self.action_id, action=dict(kind=kind, **fields))))
        except (OSError, AttributeError): return False
        return True

    def show(self, screen, front):
        """Which content a screen of LIVI shows: screen main / cluster / aux, front livi / projection / cluster / camera (LIVI's Action::Show)"""
        return self.act('show', screen=screen, front=front)

    def read(self):
        """reads what is waiting; returns (events, changed) or None when the core closed the connection"""
        try: d = self.sock.recv(65536)
        except BlockingIOError: return [], set()
        except OSError: return None
        if not d: return None
        try: return self.feed(d)
        except ValueError: return None

    def feed(self, data):
        events = []; changed = set()
        for m in self.dec.push(data):
            if not isinstance(m, dict): continue
            t = m.get('type')
            if t == 'welcome' and isinstance(m.get('state'), dict):
                self.state = m['state']; self.welcomed = True; changed |= set(self.state) | {''}
                events.append(('welcome', str(m.get('version', ''))))
            elif t == 'refused': events.append(('refused', str(m.get('reason', ''))))
            elif t == 'patch' and self.welcomed:
                for op in m.get('ops') or []:
                    if isinstance(op, dict):
                        sec = apply_op(self.state, op)
                        if sec is not None: changed.add(sec)
        if '' in changed: changed |= set(self.state)
        return events, changed
