"""The MOST interface chip stand-in for the MINI digital cluster's graphics unit (family mini-digital): the F-series stand-in (inic.py, the MediaLB control
channel's port messages) with what this unit's NetServices asks for. Served by inic_server.py to the QEMU board minidig (MINIDIG_INIC=<tcp port>,
the MLB150 engine of boards/qemu/minidig.c); channel numbers are those of inic.py (sent: 1 = control, 3 = packet data; answers: 0 = control, 2 = packet data).
INIC_LOG=1 prints every message of the unit and every answer."""
import os
_HERE = os.path.dirname(os.path.abspath(__file__))
exec(open(os.path.join(_HERE, 'inic.py')).read(), globals())
_jade_sent = sent
_seen = []
_again = [0]


def sent(ch, d, block):
    d = bytes(d)
    _seen.append((block, ch, d))
    out = _jade_sent(ch, d, block) or []
    if len(d) >= 5 and d[3] == 0x18 and d[4] == 0xC0:                  # the unit's first command (the F-series' sync is 80): answered with the status of the same code
        out.append((0, bytes([0, 3, 2, 0x1A, 0xC0])))
    if len(d) >= 10 and d[3] == 0x14 and d[4:6] == bytes([0x30, 0x00]) and d[8:9] == b'\x01' and os.environ.get('INIC_UP', '1') == '1':
        for f_, v_ in ((0x503, b'\1'), (0x506, b'\1'), (0x503, b'\3'), (0x50A, bytes([1, 0, 0, 4]))):          # the network comes up after the report (as inic.py's attach)
            props[f_] = v_; out.append((0, icm(f_, 0xC, v_)))
        props[0x300] = b'\x02'
        _again[0] = int(os.environ.get('INIC_AGAIN', '6'))
    if len(d) >= 13 and d[3] == 0x14 and d[4:6] == bytes([0xE0, 0x01]) and d[6:8] == bytes([0, 5]):          # Memory (FktID E00) Get: address (4) and length (1): the status has them and the bytes
        a_, n_ = d[8:12], d[12]
        v_ = bytes.fromhex(os.environ.get('INIC_MEM', '00')) if os.environ.get('INIC_MEM') else bytes(n_)
        out = [(c_, m_) for c_, m_ in out if not (bytes(m_)[3] == 0x14 and bytes(m_)[4:6] == bytes([0xE0, 0x0C]))]
        out.append((0, icm(0xE00, 0xC, a_ + bytes([n_]) + (v_ + bytes(n_))[:n_])))
    if LOG:
        print('inic-minidig: block %d channel %d from the unit: %s' % (block, ch, d.hex()), flush=True)
        for c, m in out: print('inic-minidig:    answer on %d: %s' % (c, bytes(m).hex()), flush=True)
    return out


_jade_tick = tick
_next = [0]


def tick(block):
    out = _jade_tick(block) or []
    if _again[0] > 0 and block >= _next[0]:                          # the chip's own reports again, a second apart: the unit's layers take them when they wait for them
        _again[0] -= 1; _next[0] = block + 1000000
        for f_, v_ in report: out.append((0, icm(f_, 0xC, props.get(f_, v_))))
        for f_ in (0x003, 0x004, 0x005, 0x007): out.append((0, mcm(1, 0, f_, 0xC, netblock[f_])))
    return out
