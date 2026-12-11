"""A stand-in for a head unit's end of MOST High (the MOST High Protocol, MHP, over the asynchronous packet channel) towards a cluster's
INIC stand-in, and the head unit's packetizer above it ("transmission type 4"). Developer stand-in, used by mipsrun.py with MIPS_INIC_MHP;
docs/families/bmw-6wb.md section 8.8 describes the protocol as the 6WB firmware speaks it (read from its MHP layer and run against it).

Port messages (OS81050 data sheet, section 4.4.3: MOST Data Packets): from the INIC to the host `PML u16, 05, 0C, TgtDevType, SrcDevID u16, filler,
length u16, data`; from the host to the INIC `PML u16, 05, 0C, priority, TgtDevID u16, filler, length u16, data`. The data of an MHP telegram are laid
out as a control message: `FBlockID, InstID, FktID << 4 | OpType (2 bytes), TelID << 12 | TelLen (2 bytes), TelLen bytes`. TelID 9 = command
(first byte the command), TelID 8 = data frame (`frame number, frames in the block, payload`; frame 0 is the block's header). A connection is
named by FBlockID.InstID.FktID.OpType and the two addresses.

The packetizer's block: `length of the records u16`, then records `FktID << 4 | OpType (2 bytes), length u16, data` (each one MOST message for the
connection's FBlockID.InstID). On any other connection a block is one message, the one the connection is named after (the 6WB hands it on so; the MINI F54
sends its answers so: docs/families/mini-f5x-hud.md section 8.7)."""
import os

CA, F2, FA, FD, F1, F3, FC = 0xCA, 0xF2, 0xFA, 0xFD, 0xF1, 0xF3, 0xFC     # request connection, start connection, acknowledge, ready for data, hold (sender), end (sender), end (receiver)
NAMES = {CA: 'RequestConnection', F2: 'StartConnection', FA: 'Acknowledge', FD: 'ReadyForData', F1: 'HoldTx', F3: 'EndTx', FC: 'EndRx',
         0xFB: 'Request', 0xFE: 'HoldRx', 0xFF: 'RequestMulti', 0xF0: 'AdjustRate'}


def records(calls, op=6):
    """[(function, data)] -> the packetizer's records (operation `op` for each; 6 = StartResultAck, as the head unit sends its calls)"""
    return b''.join(bytes([f >> 4, (f & 15) << 4 | op]) + len(d).to_bytes(2, 'big') + bytes(d) for f, d in calls)


def split_records(blob):
    """records -> [(function, operation, data)]; a cut record at the end is left out"""
    out = []; i = 0
    while i + 4 <= len(blob):
        n = blob[i + 2] << 8 | blob[i + 3]
        if i + 4 + n > len(blob): break
        out.append((blob[i] << 4 | blob[i + 1] >> 4, blob[i + 1] & 15, blob[i + 4:i + 4 + n])); i += 4 + n
    return out


def telegram(ident, tel, data):
    fb, inst, fkt, op = ident
    return bytes([fb, inst, fkt >> 4, (fkt & 15) << 4 | op, tel << 4 | len(data) >> 8, len(data) & 255]) + bytes(data)


def port_in(src, tel_bytes):
    """a packet from the network to the host (INIC -> host form), from `src`"""
    body = len(tel_bytes).to_bytes(2, 'big') + tel_bytes
    pm = bytes([5, 0x0C, 0, src >> 8, src & 255, 0]) + body
    return len(pm).to_bytes(2, 'big') + pm


def parse_out(pm):
    """a port message the host sent on the packet FIFO -> (target, ident, tel, data) or None"""
    if len(pm) < 16 or pm[2] != 5 or pm[3] & 0xF8 != 0x08: return None
    n = pm[8] << 8 | pm[9]; t = pm[10:10 + n]
    if len(t) < 6: return None
    ident = (t[0], t[1], t[2] << 4 | t[3] >> 4, t[3] & 15); tl = (t[4] & 15) << 8 | t[5]
    return (pm[5] << 8 | pm[6], ident, t[4] >> 4, t[6:6 + tl])


class MhpPeer:
    """The head unit's end at address `me`: sends batches to the cluster on connection `ident` (FBlockID, InstID, FktID, OpType; the 6WB's
    packetizer takes 82.*.300.0), or single messages on a connection of their own (send_message), and takes the cluster's batches on its back
    connections (OpType C). emit(port message) puts a packet on the cluster's packet receive channel; log(text) notes what happens."""

    def __init__(self, emit, log, me=0x100, ident=(0x82, 0, 0x300, 0), prio=1, frame_size=200):
        self.emit, self.log, self.me, self.ident, self.prio, self.frame_size = emit, log, me, ident, prio, frame_size
        self.con = {}                                            # ident -> {'st': idle/request/open/block, 'q': [(data, end)], 'seq', 'fpb', 'fs', 'left', 'n'}
        self.rx = {}; self.received = []

    def _send(self, ident, tel, data): self.emit(port_in(self.me, telegram(ident, tel, data)))

    def _c(self, ident):
        return self.con.setdefault(ident, {'st': 'idle', 'q': [], 'seq': 0, 'fpb': 1, 'fs': self.frame_size, 'left': b'', 'n': 0, 'end': False})

    def send_batch(self, blob, end=False):
        """queue one batch of records (records()) for the packetizer; it goes as one block (end: EndTx after it, the next batch opens the connection again)"""
        self._c(self.ident)['q'].append((len(blob).to_bytes(2, 'big') + bytes(blob), end)); self._next(self.ident)

    def send_message(self, ident, data, end=False, frame_size=None, prio=None, packet=False):
        """queue one message on connection `ident` (its data as they are, in as many blocks as needed; end: EndTx after the last block; prio: the
        connection's priority: the receiver holds a connection while another of the same or a higher priority is open)"""
        c = self._c(ident)
        if frame_size and c['st'] == 'idle': c['fs_req'] = frame_size
        if prio and c['st'] == 'idle': c['prio'] = prio
        if c['st'] == 'idle': c['packet'] = packet                    # packet: the request's last byte 1 and the block headers marked first / middle / last (1 / 2 / 3; 0 = a single block)
        c['q'].append((bytes(data), end)); self._next(ident)

    def _next(self, ident):
        c = self._c(ident)
        if c['st'] == 'idle' and c['q']:
            c['st'] = 'request'; self._send(ident, 9, bytes([CA, c.get('prio', self.prio)]) + c.get('fs_req', self.frame_size).to_bytes(2, 'big') + (b'\x01' if c.get('packet') else b'\x00'))
        elif c['st'] == 'open' and (c['left'] or c['q']):
            if not c['left']: c['left'], c['end'] = c['q'].pop(0)
            self._block(ident)

    def _block(self, ident):
        c = self._c(ident); n = max(1, c['fpb']) * c['fs']
        first = not c.get('started'); data, c['left'] = c['left'][:n], c['left'][n:]; c['started'] = bool(c['left'])
        parts = [data[i:i + c['fs']] for i in range(0, len(data), c['fs'])]
        c['n'] = len(parts); c['st'] = 'block'
        mark = 0 if not c.get('packet') or (first and not c['left']) else 1 if first else 3 if not c['left'] else 2
        c['blk'] = (parts, mark)                                                            # kept until acknowledged in full: a held block is sent again
        self._emit_block(ident)

    def _emit_block(self, ident):
        c = self._c(ident); parts, mark = c['blk']
        self._send(ident, 8, bytes([0, len(parts), mark, 1, c['seq'] & 255]))            # header: frame 0, frames, packet mark, acknowledge per block, block sequence
        for k, p in enumerate(parts, 1): self._send(ident, 8, bytes([k, len(parts)]) + p)

    def on_out(self, pm):
        """a port message the firmware sent on the packet FIFO"""
        p = parse_out(pm)
        if p is None or p[0] != self.me: return
        tgt, ident, tel, d = p
        c = self.con.get(ident)
        if tel == 9 and d:
            self.log('mhp out: %X.%X.%X.%X %s %s' % (ident + (NAMES.get(d[0], '%02X' % d[0]), d[1:].hex())))
            if c and d[0] == F2 and c['st'] == 'request' and len(d) >= 6:
                # F2: [F2, frames a block, 2, priority, frame size u16, ...]; the receiver grants as many frames a block as its buffer takes
                # (6WB MhpRxTrigger 0x800FD4D0: min(buffer / frame size, 0xFFFF / frame size, 255); C05 on the MINI clusters: 59 to 61, about 60 KB).
                # Byte 2 is always 2: taking it for the frame count (an earlier misreading) cut every message into blocks of 2 frames, which the
                # receiver hands on one by one ("blocks are not joined"). INIC_MHP_FPB=<n> caps the frames a block (developers).
                c['fpb'], c['fs'] = max(1, min(d[1], int(os.environ.get('INIC_MHP_FPB', '255')))), (d[4] << 8 | d[5]) or self.frame_size
                self._send(ident, 9, bytes([FD])); c['st'] = 'open'; self._next(ident)
            elif c and d[0] == FA and c['st'] == 'block' and len(d) >= 4 and d[1] == c['n']:
                c['seq'] += 1; c['st'] = 'open'
                if not c['left'] and c['end']: self._send(ident, 9, bytes([F3])); c['end'] = False; c['st'] = 'idle'; c['seq'] = 0
                self._next(ident)
            elif c and d[0] == 0xFE:                                                            # HoldRx: the receiver is busy (another connection of the same or a higher priority is open) and drops this block's frames
                c['held'] = True
            elif c and d[0] == FA and c['st'] == 'block' and len(d) >= 4 and d[1] < c['n'] and c.get('blk'):
                # a short acknowledge (fewer frames than sent; 00 00 00 when the receiver releases a held connection): the block again, once per acknowledge
                c['held'] = False; c['resent'] = c.get('resent', 0) + 1
                self.log('mhp: block sent again after a short acknowledge (%d of %d frames)' % (d[1], c['n']))
                self._emit_block(ident)
            elif c and d[0] == FC:
                c['st'] = 'idle'; c['seq'] = 0; c['left'] = b''; self._next(ident)
            elif d[0] == CA and len(d) >= 4 and not c:                                          # the cluster opens a connection to us (the packetizer's back connection, or one answer): start it
                self._send(ident, 9, bytes([F2, 1, 2, d[1]]) + d[2:4] + b'\x9c\x40')
        elif tel == 8 and len(d) >= 2:
            k, nf = d[0], d[1]
            if k == 0:
                self.rx[ident] = {'n': nf, 'seq': d[4] if len(d) > 4 else 0, 'parts': {}}
            elif ident in self.rx:
                r = self.rx[ident]; r['parts'][k] = d[2:]
                if k == r['n']:
                    blob = b''.join(r['parts'][i] for i in sorted(r['parts']))
                    self._send(ident, 9, bytes([FA, r['n'], r['n'], r['seq']]))
                    del self.rx[ident]
                    if ident[2] == self.ident[2]:                                                # the packetizer's block: its records
                        for f, op, data in split_records(blob[2:]):
                            self.received.append((ident, f, op, data))
                            self.log('mhp in: %X.%X %03X.%X %s' % (ident[0], ident[1], f, op, data.hex()))
                    else:                                                                        # any other connection: the block is one message named by the connection
                        self.received.append((ident, ident[2], ident[3], blob))
                        self.log('mhp in: %X.%X %03X.%X %s' % (ident[0], ident[1], ident[2], ident[3], blob.hex()))
