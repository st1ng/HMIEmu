"""The G30 High HMI's statechart tables, read from the graphics unit's RAM image (docs/families/g30-high.md, section 7.6).

The HMI's logic (which widget is shown when) is a set of state machines ("regions" of statecharts) whose transitions are stored as tables in the image.
This module finds the tables by their shape, decodes the transitions and computes the patch of the developer switch HMIEMU_DEV_NAVI_BOTH. Nothing here is
specific to one software version: the tables are found from the list of event names (it starts with the two names SE_RESET and SE_NOACTION), the
state names from a name the logic needs, and the record area from the structure of the tables themselves.

Layout (all little endian; "word" = 16 bits):

  event names     NUL-terminated, first SE_RESET, SE_NOACTION, then the external events ("ev..."); an event number is the position in this list; numbers
                  from the end of the list on are the machine's internal events (raised by transitions)
  event table     right before the event names: one word per event number plus one; entry e = the number of the first transition of event e, entry
                  e+1 ends it; the last entry is the number of transitions N (it is stored right before the first event name)
  transition      right before the event table: N 32-bit words, the start of transition k as a word offset into the record area (all different;
  index           the records follow each other without gaps, in an order of their own)
  records         end where the transition index starts; header of three words {required states | forbidden states << 8, guards | targets << 8,
                  actions | raised events << 8}, then the lists in the order required, forbidden, guards, targets, raised events, actions; a state is
                  a word, its number the position in the state name list
  state names     NUL-terminated "<statechart>.<regions...>.<state>", in the order of the state numbers; a transition fires on its event when every
                  required state is active and no forbidden one; it leaves the regions of its targets and enters the targets
"""
import struct

EVENT_LIST_START = b'SE_RESET\0SE_NOACTION\0'
SWITCH_KI = b'TS_Navi_Switch.r.KI'
SWITCH_HUD = b'TS_Navi_Switch.r.HUD'
CLUSTER_NAVI = 'Logic_Navi.r.'                 # the chart of the instrument display's own guidance panel


class Chart:
    def __init__(self, image):
        self.image = image
        self.names_events = None
        self._locate()

    # ---- finding the tables ----
    def _u16(self, a): return struct.unpack_from('<H', self.image, a)[0]
    def _u32(self, a): return struct.unpack_from('<I', self.image, a)[0]

    def _locate(self):
        d = self.image
        first = d.find(EVENT_LIST_START)
        if first < 0 or d.find(EVENT_LIST_START, first + 1) >= 0: raise ValueError('the event name list was not found (once)')
        n_trans = self._u16(first - 2)
        # the event table: values do not decrease from its start on; it starts at 0 right after the transition index, whose last entry's upper half is
        # 0 as well, so the first zero found going backwards may be that half: the transition index then fixes which of the two places is right
        z = first - 2
        while z >= 2 and self._u16(z - 2) <= self._u16(z): z -= 2
        for evt in (z, z + 2):
            if self._u16(evt) != 0: continue
            ti = evt - 4 * n_trans
            if ti < 0: continue
            offs = struct.unpack_from('<%dI' % n_trans, d, ti)
            if offs[0] == 0 and len(set(offs)) == n_trans: break
        else:
            raise ValueError('the transition index was not found')
        self.evt, self.ti, self.offs, self.n_trans = evt, ti, offs, n_trans
        self.n_events = (first - evt) // 2 - 1
        # the record area ends where the transition index starts: the last record's length fixes where it starts
        order = sorted(offs); last = order[-1]; pairs = list(zip(order, order[1:])); pairs = pairs[::max(1, len(pairs) // 400)]
        for length in range(3, 80):
            base = ti - 2 * (last + length)
            if base >= 0 and self._record_length(base, last) == length and all(self._record_length(base, a) == b - a for a, b in pairs):
                self.base = base; break
        else:
            raise ValueError('the record area was not found')
        self.names_events = self._strings(first, lambda s: s.startswith(b'ev') or s.startswith(b'SE_'))
        # the state names: find a name the logic needs and walk to the ends of the list
        at = d.find(SWITCH_KI + b'\0')
        if at < 0: raise ValueError('the state name list was not found')
        start = at
        while True:
            e = start - 1; s = e
            while s > 0 and d[s - 1] != 0 and 32 <= d[s - 1] < 127: s -= 1
            if d[e] != 0 or s == e or b'.' not in d[s:e]: break
            start = s
        self.names_states = self._strings(start, lambda s: b'.' in s and all(32 <= c < 127 for c in s))
        top = 0
        for k in range(n_trans):
            t = self.transition(k)
            top = max([top] + t['req'] + t['forb'] + t['tgt'])
        if top + 1 != len(self.names_states): raise ValueError('state names and transition records do not fit (%d names, highest state %d)' % (len(self.names_states), top))

    def _strings(self, at, ok):
        out = []
        while True:
            e = self.image.index(b'\0', at); s = self.image[at:e]
            if not s or not ok(s): return [x.decode() for x in out]
            out.append(s); at = e + 1

    def _record_length(self, base, off):
        w0, w1, w2 = struct.unpack_from('<3H', self.image, base + 2 * off)
        return 3 + (w0 & 255) + (w0 >> 8) + (w1 & 255) + (w1 >> 8) + (w2 & 255) + (w2 >> 8)

    # ---- reading ----
    def transition(self, k):
        """transition number k: {'k', 'req', 'forb', 'grd', 'tgt', 'raise', 'act', 'at': {list name: image offset of its first word}}"""
        off = self.offs[k]; w0, w1, w2 = struct.unpack_from('<3H', self.image, self.base + 2 * off)
        counts = [('req', w0 & 255), ('forb', w0 >> 8), ('grd', w1 & 255), ('tgt', w1 >> 8), ('raise', w2 >> 8), ('act', w2 & 255)]
        t = {'k': k, 'at': {}}; p = self.base + 2 * (off + 3)
        for name, n in counts:
            t[name] = list(struct.unpack_from('<%dH' % n, self.image, p)); t['at'][name] = p; p += 2 * n
        return t

    def transitions(self):
        return (self.transition(k) for k in range(self.n_trans))

    def state(self, name): return self.names_states.index(name)


def navi_both_patches(image):
    """[(image offset, new word)] that keep the navigation switch of the statechart at "instrument display" (KI) for good, so that the head-up display's
    navigation and the instrument display's own guidance panel can both be on (HMIEMU_DEV_NAVI_BOTH): the transitions that move the switch to "head-up
    display" never fire (they require the target state), and the logic of the head-up display's navigation frame, which asks for that state, is
    made to accept the other one. Raises ValueError when the tables are not as expected or the software has no guidance panel of the instrument display (the rr-bo
    image has none); an image that is patched already gives an empty list."""
    c = Chart(image); ki = c.state(SWITCH_KI.decode()); hud = c.state(SWITCH_HUD.decode()); out = []
    if not any(n.startswith(CLUSTER_NAVI) for n in c.names_states): raise ValueError('this software has no guidance panel of the instrument display (no chart %s)' % CLUSTER_NAVI)
    for t in c.transitions():
        if t['tgt'] == [hud] and ki in t['req']:
            out.append((t['at']['req'] + 2 * t['req'].index(ki), hud))
        elif hud in t['req'] and ki not in t['tgt'] and t['tgt'] != [hud]:
            out.append((t['at']['req'] + 2 * t['req'].index(hud), ki))
    if not any(t['tgt'] == [hud] for t in c.transitions()):
        raise ValueError('the transitions of the navigation switch were not found')
    return out                                                                     # empty for an image that is patched already
