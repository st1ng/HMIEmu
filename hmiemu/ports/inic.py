"""A stand-in for the MOST interface controller (INIC) behind the cluster's MediaLB control channel: armrun.py --mlb ... --inic inic.py.
sent(channel, data, block) is called with every port message the firmware transmits (channel 1 = control, 3 = packet data) and returns
the messages to put into its receive channels (0 = control, 2 = packet data).

Port message: PML u16 (bytes after it), PMHL (header bytes after it), FPH (bits 5:3 FIFO: 0 MCM, 1 MDP, 2 ICM, 3 all; bits 2:1 type:
0 command, 1 status, 2 data), then for a command / status one byte (80 = sync; status 20 = sent), for data the message.
ICM message (to FBlock INIC): FktID << 4 | OpType (u16), length u16, data."""
import os
state = {'ehci': 0}
LOG = bool(os.environ.get('INIC_LOG'))           # INIC_LOG=1: every data message of the firmware and every one delivered to it, on standard output
def pm(fph, body): return bytes([0, 2 + len(body) - 1 if False else 0]) and bytes([(len(body) + 2) >> 8, (len(body) + 2) & 0xFF, 1, fph]) + bytes(body)
def status(fifo, code): return bytes([0, 3, 2, (fifo << 3) | 2, code])
def icm(fkt, op, data=b''): return pm(0x14, bytes([(fkt >> 4) & 0xFF, ((fkt & 0xF) << 4) | op, len(data) >> 8, len(data) & 0xFF]) + bytes(data))
# A message for an FBlock (MCM): the longer header FPH 05, SCF0 01, SCF1 (bit 6: a 16-bit address follows, bit 4: FBlock and instance
# follow), then FktID << 4 | OpType, length, data. Without an address it is the chip's own NetBlock (FBlock 01).
_scf0 = [int(x, 0) for x in os.environ.get('INIC_SCF0', '').split(',') if x]      # developers: INIC_SCF0=0,1,2,..: the flags byte SCF0 of the messages for FBlock 0x82, one value after the other (the default is 1 for every message)
_scf0_at = [0]
def mcm(fblock, inst, fkt, op, data=b'', addr=None, telid=0):
    scf0 = 1
    if _scf0 and fblock == 0x82:
        scf0 = _scf0[_scf0_at[0] % len(_scf0)]; _scf0_at[0] += 1
        if LOG: print('inic: SCF0 %02x for %02x/%02x fkt %03x op %x' % (scf0, fblock, inst, fkt, op), flush=True)
    h = bytes([5, scf0, 0x10 | (0x40 if addr is not None else 0)]) + (bytes([addr >> 8, addr & 0xFF]) if addr is not None else b'') + bytes([fblock, inst])
    body = bytes([(fkt >> 4) & 0xFF, ((fkt & 0xF) << 4) | op, telid << 4 | len(data) >> 8, len(data) & 0xFF]) + bytes(data)
    n = 1 + len(h) + len(body)
    return bytes([n >> 8, n & 0xFF, len(h)]) + h + body
netblock = {0x003: bytes([0x01, 0x60]), 0x004: bytes([0x03, 0x60]), 0x005: b'\0', 0x007: bytes([0x14, 0x0A])}
def sent(ch, d, block):
    out = []
    if os.environ.get('INIC_LOG') == '2': print('inic: block %d channel %d: %s' % (block, ch, bytes(d).hex()), flush=True)      # INIC_LOG=2: every port message, commands too
    if len(d) < 5: return out
    fph = d[3]; fifo, typ = (fph >> 3) & 7, (fph >> 1) & 3
    if typ == 0 and d[4] == 0x80: out.append((0, bytes([0, 3, 2, 0x1A, 0x80])))       # sync command -> sync status
    elif typ == 2:
        out.append((2 if ch == 3 else 0, status(fifo, 0x20)))                         # sent; a packet's status comes back on the packet channel
        if mhp is not None and fifo == 1:
            mhp.on_out(bytes(d)); out += [(2, m) for m in mhp_out]; del mhp_out[:]
        body = d[3 + d[2]:]
        if LOG: print('inic: block %d from the firmware, channel %d fifo %d: %s' % (block, ch, fifo, bytes(d).hex()), flush=True)
        if fifo == 0 and len(d) >= 6:                                # MCM: decode the header as the firmware does (0x4C2300)
            q = 4; scf0 = d[q] if fph & 1 else 0; q += fph & 1
            scf1 = d[q] if scf0 & 1 else 0; q += scf0 & 1
            q += (4 if scf0 & 0x80 else 0) + (1 if scf0 & 0x40 else 0) + (1 if scf1 & 0x80 else 0)
            addr = (d[q] << 8 | d[q + 1]) if scf1 & 0x40 else None; q += 2 if scf1 & 0x40 else 0
            fb, inst = (d[q], d[q + 1]) if scf1 & 0x10 else (0, 0)
            if not fph & 1 and d[2] >= 5:                            # the short header (FPH 04): target address, FBlock, instance (the firmware's own messages to other devices)
                addr, fb, inst = d[4] << 8 | d[5], d[6], d[7]
            fkt, op, data = (body[0] << 4) | (body[1] >> 4), body[1] & 0xF, body[4:]
            asked.append(('mcm', addr, fb, inst, fkt, op, bytes(data)))
            if live is not None and not (fb == 1 and addr is None):           # to another device: out through the run's MOST port
                live.sent('%x' % (addr or 0), '%x' % fb, '%x' % inst, '%x' % fkt, '%x' % op, bytes(data).hex())
            if fb == 1 and addr is None:                             # the chip's own NetBlock
                if op in (0, 2) and data: netblock[fkt] = bytes(data)
                if op in (1, 2) or (op == 0 and False): out.append((0, mcm(1, 0, fkt, 0xC, netblock.get(fkt, b''))))
        if fifo == 2 and len(body) >= 4:
            fkt, op, data = (body[0] << 4) | (body[1] >> 4), body[1] & 0xF, body[4:]
            for m in icm_call(fkt, op, data): out.append((0, m))
    return out
# FBlock INIC, as named in the cluster's firmware (table at 0x5D3160 of the application): 200 VersionInfo, 300 EHCIState, 301
# FBlockIDsInternal, 303 MidLevelRetry, 305 MCMRxBufSize, 306 AbilityToSegment, 308 RemoteAccess, 309 Watchdog (trigger), 30A
# WatchdogMode, 30B RetryOptions, 500 NWStartup, 501 NWShutdown, 502 DeviceMode, 503 NIState, 505 NWChangeEvent, 506 LockState,
# 50A NCState, 50C NIEvent, 512 NetOnTimer ...  OpTypes: 0 Set / Start, 1 Get, 2 SetGet / StartResult, C Status / Result, F Error.
props = {0x300: bytes([0]), 0x30A: bytes([0, 0x01, 0xF4, 0xFF, 0xFF])}
# What the chip reports by itself once the host has gone to the semi-protected state: the start-up layer of the firmware waits for each of
# these (its "ready" bits, struct 0x94D9D4 +0C against the mask at +34). Lengths from the handlers; the values are plausible guesses.
report = [(0x200, bytes.fromhex('0000081050 0f0402 011007 000000 000000 000000'.replace(' ', ''))),   # an OS81050, firmware 01.10.07 (table 0x5D0890)
           (0x40E, bytes([0x0A, 0x0A, 0x0F, 0, 0])), (0x407, b'\0'), (0x40F, b'\0'), (0x503, b'\0'), (0x502, b'\0'), (0x506, b'\1'),
          (0x50A, bytes([1, 0, 0, 4])), (0x304, bytes([0, 1, 0, 1, 0, 1])), (0x30B, bytes(2)), (0x306, b'\1'), (0x50E, bytes(2)),
          (0x303, bytes([0, 0x14, 3])), (0x508, b'\0'), (0x510, bytes([0, 0x64]))]
asked = []
def icm_call(fkt, op, data):
    asked.append((fkt, op, bytes(data)))
    if fkt == 0x309: return []                                    # the watchdog trigger: no answer
    if op in (0, 2):
        if fkt == 0x300:                                         # EHCIState: the state asked for is taken; semi-protected: the version is reported
            props[fkt] = bytes(data[:1]); out = [icm(fkt, 0xC, props[fkt])]
            if data[:1] == b'\x02':                                  # attached: the network comes up (as when the head unit starts it)
                for f_, v_ in ((0x503, b'\1'), (0x506, b'\1'), (0x503, b'\3'), (0x50A, bytes([1, 0, 0, 4]))): props[f_] = v_; out.append(icm(f_, 0xC, v_))
            if data[:1] == b'\x01':
                for f_, v_ in report: props[f_] = v_; out.append(icm(f_, 0xC, v_))
                for f_ in (0x003, 0x004, 0x005, 0x007): out.append(mcm(1, 0, f_, 0xC, netblock[f_]))
            return out
        if data: props[fkt] = bytes(data)
        return [icm(fkt, 0xC, props.get(fkt, b''))]
    if op == 1: return [icm(fkt, 0xC, props.get(fkt, b''))]
    return []

# INIC_SCRIPT=<file>: messages that arrive from the network once the host is attached, a line each:
#   <block> <source address hex> <FBlock hex> <instance hex> <FktID hex> <OpType hex> [<payload hex>]
script = []
if os.environ.get('INIC_SCRIPT'):
    for l in open(os.environ['INIC_SCRIPT']):
        q = l.split('#')[0].split()
        if len(q) >= 6: script.append((int(q[0]), int(q[1], 16), int(q[2], 16), int(q[3], 16), int(q[4], 16), int(q[5], 16), bytes.fromhex(q[6]) if len(q) > 6 else b''))
# INIC_LIVE=<prefix>: the run's MOST port (hmiemu/run/livefile.py): messages from the network as they come, in the same form without the
# block ('<source> <FBlock> <instance> <FktID> <OpType> [<payload>]'), delivered one a call once the host is attached; the firmware's messages to
# other devices are written to <prefix>.out. Messages sent much closer together than the terminal's task rate mostly get an error (docs/PORTS.md 4.3).
live = None
# INIC_SEGMENT=<n> (developers): a message from the run's MOST port (or INIC_SCRIPT) with more than n data bytes is delivered as MOST segments of at most n bytes (TelID 1 first, 2 middle,
# 3 last; data byte 0 = TelCnt). The control channel's page holds 50 data bytes; the MINI digital cluster does not take such segments (mini-digital-guidance.md section 13)
_segment = int(os.environ.get('INIC_SEGMENT', '0') or 0)
if os.environ.get('INIC_LIVE'):
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'run'))     # hmiemu/run (armrun.py sets __file__)
    import livefile
    live = livefile.LiveFile(os.environ['INIC_LIVE'], 16)
# INIC_MHP=<file> (developers): the stand-in is also the head unit's end of MOST High at 0x100 (hmiemu/run/mhp_peer.py; docs/families/mini-f5x-hud.md section 8.7):
# it starts the connections the firmware opens to it and acknowledges their blocks, and sends the file's entries once the host is attached, a line each:
#   <block> h <records hex>                            a batch for the packetizer connection 82.00.300.0 (H: the connection ended (EndTx) after it)
#   <block> g <fblock>.<instance>.<fkt>.<op> <hex>      one message on a connection of its own, ended (EndTx) after it (G: sent as one packet over several blocks) (priority INIC_MHP_PRIO, default 2; frames of INIC_MHP_GFS bytes, default 1006)
# what comes back is printed on standard output (mhp in / mhp out)
mhp = None; mhp_out = []; mhp_script = []
if os.environ.get('INIC_MHP'):
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'run'))
    import mhp_peer
    mhp = mhp_peer.MhpPeer(mhp_out.append, lambda t: print('inic: ' + t, flush=True), frame_size=int(os.environ.get('INIC_MHP_FS', '200')))     # INIC_MHP_FS: the batches' frame size (a block is the receiver's frames per block times it)
    for l in open(os.environ['INIC_MHP']):
        q = l.split('#')[0].split()
        if len(q) >= 3: mhp_script.append((int(q[0]), q[1], q[2:]))
    mhp_script.sort(key=lambda e: e[0])
def tick(block):
    out = []
    while mhp is not None and mhp_script and block >= mhp_script[0][0] and props.get(0x300) == b'\x02':
        _, k, a = mhp_script.pop(0)
        if k in 'hH': mhp.send_batch(bytes.fromhex(a[0]), end=(k == 'H'))
        else: mhp.send_message(tuple(int(x, 16) for x in a[0].split('.')), bytes.fromhex(a[1]), end=True, frame_size=int(os.environ.get('INIC_MHP_GFS', '1006')), prio=int(os.environ.get('INIC_MHP_PRIO', '2')), packet=(k == 'G'))
    if mhp_out: out += [(2, m) for m in mhp_out]; del mhp_out[:]
    while script and block >= script[0][0] and props.get(0x300) == b'\x02':
        at, addr, fb, inst, fkt, op, data = script.pop(0)
        if _segment and len(data) > _segment:                       # developers: segmented as the live messages are (INIC_SEGMENT)
            parts = [data[i:i + _segment - 1] for i in range(0, len(data), _segment - 1)]
            for k, part in enumerate(parts): out.append((0, mcm(fb, inst, fkt, op, bytes([k & 0xFF]) + part, addr, 1 if k == 0 else 3 if k == len(parts) - 1 else 2)))
        else: out.append((0, mcm(fb, inst, fkt, op, data, addr)))
    if live is not None and props.get(0x300) == b'\x02':
        w = live.next(); m = livefile.most_msg(w) if w else None
        if m:
            src, fb, inst, fkt, op, data = m
            if _segment and len(data) > _segment:               # developers: a long message as MOST segments (TelID 1 first, 2 middle, 3 last; data byte 0 = TelCnt)
                parts = [data[i:i + _segment - 1] for i in range(0, len(data), _segment - 1)]
                for k, part in enumerate(parts):
                    out.append((0, mcm(fb, inst, fkt, op, bytes([k & 0xFF]) + part, src, 1 if k == 0 else 3 if k == len(parts) - 1 else 2)))
            else: out.append((0, mcm(fb, inst, fkt, op, data, src)))
            if LOG: print('inic: block %d to the firmware: %x %x/%x %x.%x %s' % (block, src, fb, inst, fkt, op, data.hex()), flush=True)
    return out
