"""The MOST High stand-in (hmiemu/run/mhp_peer.py) against a made-up cluster end: framing, the connection sequence and the batches."""
from hmiemu.run import mhp_peer as m

ID = (0x82, 0, 0x300, 0); BACK = (0x82, 0, 0x300, 0xC)


def out(tel, ident, data, tgt=0x100, prio=1):
    """a port message as the host (the cluster) sends it on the packet FIFO"""
    t = m.telegram(ident, tel, bytes(data))
    pm = bytes([5, 0x0C, prio, tgt >> 8, tgt & 255, 0]) + len(t).to_bytes(2, 'big') + t
    return len(pm).to_bytes(2, 'big') + pm


def sent(pm):
    """a port message the peer emitted -> (source, ident, tel, data)"""
    assert pm[2:4] == b'\x05\x0c' and int.from_bytes(pm[:2], 'big') == len(pm) - 2
    t = pm[10:]; assert int.from_bytes(pm[8:10], 'big') == len(t)
    return (pm[5] << 8 | pm[6], (t[0], t[1], t[2] << 4 | t[3] >> 4, t[3] & 15), t[4] >> 4, t[6:6 + ((t[4] & 15) << 8 | t[5])])


def test_records_round_trip():
    blob = m.records([(0xC04, b'\x00\x13\x01'), (0x204, b'\x00\x13\x00')])
    assert blob == bytes([0xC0, 0x46, 0, 3, 0, 0x13, 1, 0x20, 0x46, 0, 3, 0, 0x13, 0])
    assert m.split_records(blob) == [(0xC04, 6, b'\x00\x13\x01'), (0x204, 6, b'\x00\x13\x00')]
    assert m.split_records(blob + b'\x01\x02\x00\x09') == m.split_records(blob)      # a cut record at the end is left out


def test_batch_goes_through_the_connection_sequence():
    em, log = [], []
    p = m.MhpPeer(em.append, log.append)
    p.send_batch(m.records([(0xC04, b'\x00\x13\x01')]))
    src, ident, tel, d = sent(em.pop(0))
    assert (src, ident, tel, d[0], d[1], d[2:4]) == (0x100, ID, 9, m.CA, 1, (200).to_bytes(2, 'big'))
    p.on_out(out(9, ID, bytes([m.F2, 5, 2, 1, 0, 200, 0x9C, 0x40])))                    # the receiver starts the connection
    msgs = [sent(x) for x in em]; em.clear()
    assert msgs[0][2:] == (9, bytes([m.FD]))
    assert msgs[1][2:] == (8, bytes([0, 1, 0, 1, 0]))                                     # block header: one frame, block 0
    assert msgs[2][2] == 8 and msgs[2][3][:2] == b'\x01\x01' and m.split_records(msgs[2][3][4:]) == [(0xC04, 6, b'\x00\x13\x01')]
    assert int.from_bytes(msgs[2][3][2:4], 'big') == 7                                    # the block's length field
    p.on_out(out(9, ID, bytes([m.FA, 1, 1, 0])))                                          # acknowledged
    p.send_batch(m.records([(0x204, b'\x00\x13\x01')]))                                   # the open connection takes the next block at once
    assert [sent(x)[3][:2] for x in em] == [b'\x00\x01', b'\x01\x01'] and sent(em[0])[3][4] == 1


def test_back_connection_is_started_and_its_blocks_acknowledged():
    em, log = [], []
    p = m.MhpPeer(em.append, log.append)
    p.on_out(out(9, BACK, bytes([m.CA, 1, 0x03, 0xEE, 2]), prio=7))
    assert sent(em.pop(0))[1:] == (BACK, 9, bytes([m.F2, 1, 2, 1, 0x03, 0xEE, 0x9C, 0x40]))
    blob = m.records([(0xC04, b'\x00\x13\x00\xfa\x00\x74')], op=0xD)
    data = len(blob).to_bytes(2, 'big') + blob
    p.on_out(out(8, BACK, bytes([0, 2, 0, 1, 3]), prio=7))
    p.on_out(out(8, BACK, bytes([1, 2]) + data[:5], prio=7))
    assert not em
    p.on_out(out(8, BACK, bytes([2, 2]) + data[5:], prio=7))
    assert sent(em.pop(0))[1:] == (BACK, 9, bytes([m.FA, 2, 2, 3]))
    assert p.received == [(BACK, 0xC04, 0xD, b'\x00\x13\x00\xfa\x00\x74')]
    assert any('C04.D 001300fa0074' in x for x in log)


def test_messages_for_other_addresses_are_ignored():
    em = []
    p = m.MhpPeer(em.append, lambda t: None)
    p.on_out(out(9, BACK, bytes([m.CA, 1, 0, 200, 0]), tgt=0x101))
    p.on_out(b'\x00\x03\x02\x0a\x44')
    assert em == []


def test_single_messages_go_one_block_each_on_their_own_connection():
    em = []
    p = m.MhpPeer(em.append, lambda t: None)
    c05 = (0x82, 0, 0xC05, 6)
    p.send_message(c05, bytes(range(30)), frame_size=10, prio=2)
    p.send_message(c05, bytes(5))
    src, ident, tel, d = sent(em.pop(0))
    assert (ident, tel, d[:2], d[2:4]) == (c05, 9, bytes([m.CA, 2]), (10).to_bytes(2, 'big'))
    p.on_out(out(9, c05, bytes([m.F2, 0x41, 2, 2, 0, 10, 0x9C, 0x40])))                 # 0x41 frames a block granted (byte 1; byte 2 is always 2)
    msgs = [sent(x) for x in em]; em.clear()
    assert [x[3][:2] for x in msgs] == [bytes([m.FD]), b'\x00\x03', b'\x01\x03', b'\x02\x03', b'\x03\x03']   # the whole message in one block of 3 frames
    assert b''.join(x[3][2:] for x in msgs[2:]) == bytes(range(30))
    p.on_out(out(9, c05, bytes([m.FA, 3, 3, 0])))
    msgs = [sent(x) for x in em]
    assert msgs[0][3] == bytes([0, 1, 0, 1, 1]) and msgs[1][3][2:] == bytes(5)                   # the next message on the open connection


def test_a_message_longer_than_a_block_is_split_at_the_granted_frame_count():
    em = []
    p = m.MhpPeer(em.append, lambda t: None)
    c05 = (0x82, 0, 0xC05, 6)
    p.send_message(c05, bytes(range(30)), frame_size=10, prio=2)
    em.clear()
    p.on_out(out(9, c05, bytes([m.F2, 2, 2, 2, 0, 10, 0x9C, 0x40])))                    # 2 frames a block
    msgs = [sent(x) for x in em]; em.clear()
    assert [x[3][:2] for x in msgs] == [bytes([m.FD]), b'\x00\x02', b'\x01\x02', b'\x02\x02']
    p.on_out(out(9, c05, bytes([m.FA, 2, 2, 0])))
    msgs = [sent(x) for x in em]
    assert msgs[0][3] == bytes([0, 1, 0, 1, 1]) and msgs[1][3][2:] == bytes(range(20, 30))

def test_an_ended_batch_closes_the_connection_and_the_next_opens_it_again():
    em = []
    p = m.MhpPeer(em.append, lambda t: None)
    p.send_batch(m.records([(0x210, b'\x00\x02\x01A\x00')]), end=True)
    p.send_batch(m.records([(0x20E, b'\x00\x05\x00\x06')]), end=True)
    assert [sent(x)[3][0] for x in em] == [m.CA]; em.clear()
    p.on_out(out(9, ID, bytes([m.F2, 5, 2, 1, 0, 200, 0x03, 0xE8])))
    em.clear()
    p.on_out(out(9, ID, bytes([m.FA, 1, 1, 0])))
    assert [sent(x)[3][:1] for x in em] == [bytes([m.F3]), bytes([m.CA])]                     # EndTx, then the next batch asks for the connection again


def test_a_held_block_goes_again_after_a_short_acknowledge():
    em, log = [], []
    p = m.MhpPeer(em.append, log.append)
    p.send_batch(m.records([(0xC04, b'\x00\x13\x01')]))
    em.clear()
    p.on_out(out(9, ID, bytes([m.F2, 5, 2, 1, 0, 200, 0x9C, 0x40])))
    first = [sent(x) for x in em][1:]; em.clear()                                         # the block header and its frame
    p.on_out(out(9, ID, bytes([0xFE])))                                                   # HoldRx: the receiver drops the block
    assert em == []
    p.on_out(out(9, ID, bytes([m.FA, 0, 0, 0])))                                          # released with 0 frames received: the same block again
    assert [sent(x) for x in em] == first and any('sent again' in t for t in log)
    em.clear()
    p.on_out(out(9, ID, bytes([m.FA, 1, 1, 0])))                                          # now acknowledged in full: nothing is sent again
    assert all(sent(x)[3][:1] != b'\x00' or sent(x)[2] != 8 for x in em)
