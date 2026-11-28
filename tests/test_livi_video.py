"""Tests of the picture-in-picture path of `bridge livi --video`: the TCP proxy of the SOME/IP gateway, the display-sink hand-over, the picture and its
frames. No LIVI, PSdZ data, firmware or emulator is needed; the cluster's side is played by the test."""
import os
import socket
import struct
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hmiemu.ports import someip_gw  # noqa: E402


def csum(b):
    if len(b) & 1: b += b'\0'
    s = sum(struct.unpack('>%dH' % (len(b) // 2), b)); s = (s & 0xFFFF) + (s >> 16); s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


def eth_tcp(sp, dp, seq, ack, flags, data=b''):
    """an Ethernet frame (VLAN 73) of the cluster to the station carrying one TCP segment, with its checksums"""
    t = struct.pack('>HHIIBBHHH', sp, dp, seq, ack, 0x50, flags, 8192, 0, 0) + data
    t = t[:16] + struct.pack('>H', csum(someip_gw.CLUSTER_IP + someip_gw.OWN_IP + struct.pack('>HH', 6, len(t)) + t)) + t[18:]
    h = struct.pack('>BBHHHBBH', 0x45, 0, 20 + len(t), 1, 0, 64, 6, 0) + someip_gw.CLUSTER_IP + someip_gw.OWN_IP
    h = h[:10] + struct.pack('>H', csum(h)) + h[12:]
    return b'\x02\0\0\0\0\x96' + b'\x00\x10\x8d\x22\x33\x44' + struct.pack('>HHH', 0x8100, 73, 0x0800) + h + t


def parse_tcp(frame):
    """(source port, destination port, seq, ack, flags, data, checksums ok) of a frame the station sent"""
    ip = frame[18:]; ihl = (ip[0] & 15) * 4; tl, = struct.unpack_from('>H', ip, 2); t = ip[ihl:tl]
    sp, dp, sq, ak, off, fl = struct.unpack_from('>HHIIBB', t, 0)
    ok = csum(ip[:ihl]) == 0 and csum(ip[12:20] + struct.pack('>HH', 6, len(t)) + t) == 0
    return sp, dp, sq, ak, fl, t[(off >> 4) * 4:], ok


def pump(g, socks, n=20):
    import select
    for _ in range(n):
        r = select.select(socks, [], [], 0.02)[0]
        if not r: break
        for s in r: g.on_readable(s)


def test_tcp_proxy_connects_carries_bytes_and_translates_the_subscription_endpoint():
    g = someip_gw.Gateway(known_ports=(30502,), known_tcp_ports=(30503,))
    q = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); q.bind(('127.0.0.1', 0)); q.settimeout(2); g.qemu_port = q.getsockname()[1]
    lport = g.ports()['tcp']['30503']
    cl = socket.create_connection(('127.0.0.1', lport)); cl.settimeout(2)                # a local program connects to the local port
    pump(g, [s for s in g.sockets() if s in g.tcp_listen])
    sp, dp, seq, ak, fl, d, ok = parse_tcp(q.recv(2048))
    assert fl == 0x02 and dp == 30503 and ok                                            # a SYN to the cluster's port, checksums right
    cseq = 7000; g._from_cluster(eth_tcp(30503, sp, cseq, seq + 1, 0x12))                # the cluster's SYN-ACK
    sp2, dp2, seq2, ak2, fl2, d2, ok2 = parse_tcp(q.recv(2048))
    assert fl2 == 0x10 and ak2 == cseq + 1 and seq2 == seq + 1 and ok2                   # our ACK
    cl.sendall(b'hello'); pump(g, list(g.flows))
    _, _, seq3, ak3, fl3, d3, ok3 = parse_tcp(q.recv(2048))
    assert fl3 & 0x08 and d3 == b'hello' and seq3 == seq2 and ok3                       # the bytes went to the cluster
    g._from_cluster(eth_tcp(30503, sp, cseq + 1, seq3 + 5, 0x18, b'event'))              # an event over the connection
    assert cl.recv(100) == b'event'
    _, _, _, ak4, fl4, _, _ = parse_tcp(q.recv(2048))
    assert fl4 == 0x10 and ak4 == cseq + 1 + 5                                           # acknowledged
    g._from_cluster(eth_tcp(30503, sp, cseq + 1, seq3 + 5, 0x18, b'again'))              # the same bytes again: not delivered twice, our position repeated
    assert parse_tcp(q.recv(2048))[3] == cseq + 1 + 5
    # the subscription: a local program names its connection's end point (127.0.0.1 and the local port of the connection)
    sd = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); sd.bind(('127.0.0.1', 0))
    opt = struct.pack('>HBB', 9, 4, 0) + bytes((127, 0, 0, 1)) + struct.pack('>BBH', 0, 6, cl.getsockname()[1])
    entry = struct.pack('>BBBBHHB', 6, 0, 0, 0x10, 0xB009, 1, 1) + b'\0\0\x1e' + struct.pack('>HH', 0, 1)
    body = b'\xc0\0\0\0' + struct.pack('>I', 16) + entry + struct.pack('>I', len(opt)) + opt
    sd.sendto(struct.pack('>HHIHHBBBB', 0xFFFF, 0x8100, 8 + len(body), 0, 1, 1, 1, 2, 0) + body, ('127.0.0.1', g.ports()['sd_port'])); time.sleep(0.05)
    g.on_readable(g.sd)
    f = q.recv(2048); ip = f[18:]; u = ip[20:]; m = u[8:]
    o = 24 + struct.unpack_from('>I', m, 20)[0] + 4                                      # the option
    assert m[o + 4:o + 8] == someip_gw.OWN_IP and m[o + 9] == 6 and struct.unpack_from('>H', m, o + 10)[0] == sp   # the station's end point of that connection
    # the cluster's offer names its TCP port: the local listening port
    offer_opt = struct.pack('>HBB', 9, 4, 0) + someip_gw.CLUSTER_IP + struct.pack('>BBH', 0, 6, 30503)
    entry = struct.pack('>BBBBHHB', 1, 0, 0, 0x10, 0xB009, 1, 1) + b'\0\0\x03' + struct.pack('>I', 4)
    body = b'\xc0\0\0\0' + struct.pack('>I', len(entry)) + entry + struct.pack('>I', len(offer_opt)) + offer_opt
    offer = struct.pack('>HHIHHBBBB', 0xFFFF, 0x8100, 8 + len(body), 0, 1, 1, 1, 2, 0) + body
    u = struct.pack('>HHHH', 30490, 30490, 8 + len(offer), 0) + offer
    h = struct.pack('>BBHHHBBH', 0x45, 0, 20 + len(u), 1, 0, 64, 17, 0) + someip_gw.CLUSTER_IP + bytes((239, 192, 255, 251))
    g._from_cluster(b'\x02\0\0\0\0\x96' + b'\x00\x10\x8d\x22\x33\x44' + struct.pack('>HHH', 0x8100, 73, 0x0800) + h + u)
    got = sd.recv(2048); o = 24 + struct.unpack_from('>I', got, 20)[0] + 4
    assert got[o + 4:o + 8] == bytes((127, 0, 0, 1)) and struct.unpack_from('>H', got, o + 10)[0] == lport
    # the cluster closes
    g._from_cluster(eth_tcp(30503, sp, cseq + 6, seq3 + 5, 0x11))
    assert cl.recv(100) == b'' and not g.flows                                           # the local connection is closed too


def test_tcp_proxy_resets_the_local_connection_when_the_cluster_refuses():
    g = someip_gw.Gateway(known_tcp_ports=(30503,))
    q = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); q.bind(('127.0.0.1', 0)); q.settimeout(2); g.qemu_port = q.getsockname()[1]
    cl = socket.create_connection(('127.0.0.1', g.ports()['tcp']['30503'])); cl.settimeout(2)
    pump(g, list(g.tcp_listen)); sp, _, seq, _, _, _, _ = parse_tcp(q.recv(2048))
    g._from_cluster(eth_tcp(30503, sp, 0, seq + 1, 0x14))                                # RST
    assert cl.recv(10) == b'' and not g.flows


# ---- the display-sink hand-over

def test_display_sink_finds_connects_subscribes_and_answers_each_request():
    from hmiemu.ports import display_sink as ds
    sd = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); sd.bind(('127.0.0.1', 0)); sd.settimeout(2)         # the gateway's sd_port
    lsn = socket.socket(); lsn.bind(('127.0.0.1', 0)); lsn.listen(1); lsn.settimeout(2)                     # the gateway's local TCP port of 30503
    sink = ds.DisplaySink(sd.getsockname()[1], lsn.getsockname()[1])
    import select
    def pump(t=0.3):
        out = []
        end = time.time() + t
        while time.time() < end:
            r = select.select(sink.sockets(), [], [], 0.02)[0]       # (the list is made anew each time, as the bridge's loop does)
            for s in r: out += sink.on_readable(s, time.time())
        return out
    sink.tick(time.time()); m, client = sd.recvfrom(4096)                                                    # a FindService for B009
    assert ds.sd_entries(m) == [(0, 0xB009, 0xFFFFFF)]
    offer = ds.sd_message(struct.pack('>BBBBHHB', 1, 0, 0, 0x10, 0xB009, 1, 1) + b'\0\0\x03' + struct.pack('>I', 4))
    sd.sendto(offer, client)
    ev = pump()
    assert ev == [('offered',)] and sink.state == 'connecting'
    conn, _ = lsn.accept(); conn.settimeout(2)
    sub, _ = sd.recvfrom(4096)                                                                               # the subscription names our connection
    assert ds.sd_entries(sub)[0][:2] == (6, 0xB009)
    o = 24 + struct.unpack_from('>I', sub, 20)[0] + 4
    assert sub[o + 4:o + 8] == bytes((127, 0, 0, 1)) and sub[o + 9] == 6 and struct.unpack_from('>H', sub, o + 10)[0] == sink.tcp.getsockname()[1]
    sd.sendto(ds.sd_message(struct.pack('>BBBBHHB', 7, 0, 0, 0, 0xB009, 1, 1) + b'\0\0\x1e' + struct.pack('>HH', 0, 1)), client)
    assert pump() == [('subscribed',)] and sink.state == 'subscribed'
    event = struct.pack('>HHIHHBBBB', 0xB009, 0x8001, 8 + 13, 0, 1, 1, 1, 2, 0) + struct.pack('>dHHB', 1.0, 277, 160, 0)
    conn.sendall(event[:20]); time.sleep(0.05); conn.sendall(event[20:])                                       # split anywhere
    assert pump() == [('request', 0, 277, 160, 1.0)]
    got = conn.recv(100)
    assert got == struct.pack('>IIHHBBBB', 0xB0090001, 10, 1, 0, 1, 1, 1, 0) + bytes([0, 0])                # "sink switch complete", selection 0, type: request without answer
    conn.sendall(struct.pack('>HHIHHBBBB', 0xB009, 0x8001, 8 + 13, 0, 2, 1, 1, 2, 0) + struct.pack('>dHHB', 1.0, 620, 313, 1))
    assert pump() == [('request', 1, 620, 313, 1.0)] and conn.recv(100)[-2] == 1
    sink.tick(time.time() + 11); assert ds.sd_entries(sd.recvfrom(4096)[0])[0][0] == 6                      # renewed
    conn.close()
    assert pump()[0][0] == 'lost' and sink.state == 'waiting'                                  # the connection ended: back to finding it
    sink.close()


# ---- the picture and the frames

def test_frame_header_picture_and_pieces():
    from hmiemu.ports import pip_picture as pp
    h = pp.header(0x1234, 0); assert len(h) == 28 and h[:2] == b'\x12\x34' and h[4] == 0 and h[5] == 1 and h[7] == 1 and h[18:20] == b'\x0f\xa1' and set(h[2:4] + h[6:7] + h[8:18] + h[20:]) == {0}
    h = pp.header(1, 1); assert h[4] == 1 and h[5] == 0 and h[18:20] == b'\x0f\xa2'
    for plane, size in ((0, (277, 160)), (1, (620, 313))):
        im = pp.render(7, '300 m', 'Main Street', plane)
        assert im.size == size and im.getchannel('A').getbbox() is not None                              # something is drawn, the rest transparent
        assert im.getpixel((size[0] - 1, size[1] - 1))[3] == 0
    raw = pp.frame(pp.render(7, '300 m', 'Main Street', 0), 9, 0)
    assert len(raw) == 864 * 480 * 4 and raw[:28] == pp.header(9, 0) and any(raw[4 * (864 * y + x) + 3] for y in range(1, 161) for x in range(277))   # picture below the header, alpha last
    ps = list(pp.pieces(raw, 9)); assert len(ps) == -(-len(raw) // 8192) and all(len(p) <= 16 + 8192 for p in ps)
    assert struct.unpack('>IIII', ps[1][:16]) == (864, 480, 9, 8192)


def test_video_feed_sends_changes_and_keepalives_through_the_runs_video_port(tmp_path=None):
    import tempfile
    from hmiemu.ports import endpoints, pip_picture as pp
    v = endpoints.VideoPort(864, 480); d = tempfile.mkdtemp(prefix='lvv'); v.attach(os.path.join(d, 'v.raw'))
    feed = pp.VideoFeed(v.sock.getsockname()[1])
    man = dict(dir=7, unit=3, dist='300', road='Main Street')
    assert feed.update(man, 0.0) is False                                                # the cluster has not asked yet
    feed.request(0); assert feed.update(man, 1.0) is True
    time.sleep(0.2); v.on_datagrams(); assert v.frames == 1
    out = open(os.path.join(d, 'v.raw'), 'rb').read()
    assert out[:2] == b'\x00\x01' and out[4] == 0 and any(out[4 * (864 * y + x) + 3] for y in range(1, 161) for x in range(277))
    def sent(m, t):
        r = feed.update(m, t); time.sleep(0.05); v.on_datagrams(); return r              # (the run's loop drains the port as frames come)
    assert feed.update(man, 1.5) is False                                                # unchanged, less than a second
    assert sent(man, 2.1) is True                                                        # keepalive with a new number
    assert sent(dict(man, dist='290'), 2.2) is False                                     # (the head-up display's picture has no text: the distance does not change it)
    assert sent(dict(man, dir=6), 2.3) is True                                           # a changed manoeuvre does
    assert sent(None, 3.0) is True and feed.update(None, 4.0) is False                   # one transparent frame when guidance ends
    assert v.frames == 4 and feed.n == 4
    feed.request(1); assert sent(man, 5.0) is True and feed.plane == 1                   # a request for the other display redraws at its size, with text
    assert sent(dict(man, dist='290'), 5.1) is True                                      # there the distance changes the picture
    assert v.frames == 6


# ---- the Android Auto cluster map from LIVI's video tap

def test_tap_client_reads_records_split_anywhere_and_reconnects():
    from hmiemu.ports import aa_tap
    srv = socket.socket(); srv.bind(('127.0.0.1', 0)); srv.listen(1); srv.settimeout(2)
    tap = aa_tap.AaTap(srv.getsockname()[1])
    assert tap.tick(time.time()) is True
    conn, _ = srv.accept()
    rec = lambda ch, ts, d: struct.pack('<I', 9 + len(d)) + bytes([ch]) + struct.pack('<Q', ts) + d
    stream = rec(19, 5, b'\0\0\0\1\x67abc') + rec(3, 6, b'xyz')
    got = []
    for i in range(0, len(stream), 7):
        conn.sendall(stream[i:i + 7]); time.sleep(0.01)
        import select
        while select.select(tap.sockets(), [], [], 0.02)[0]: got += tap.on_readable()
    assert got == [(19, 5, b'\0\0\0\1\x67abc'), (3, 6, b'xyz')]
    conn.close()
    for _ in range(20):
        if select.select(tap.sockets(), [], [], 0.05)[0]: tap.on_readable()
        if not tap.sock: break
    assert tap.sock is None and tap.tick(time.time()) is False                 # lost: it waits before the next try
    tap.close()


def test_cluster_decoder_makes_bgra_pictures_of_the_asked_size():
    import shutil
    import subprocess
    from hmiemu.ports import aa_tap
    ff = shutil.which('ffmpeg')
    if not ff: return
    enc = subprocess.run([ff, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=10', '-t', '2', '-pix_fmt', 'yuv420p',
                          '-c:v', 'libx264', '-f', 'h264', 'pipe:1'], capture_output=True)
    if enc.returncode != 0 or not enc.stdout: return                          # this ffmpeg cannot encode H.264: nothing to feed
    d = aa_tap.ClusterDecoder(ff, 277, 160)
    try:
        for i in range(0, len(enc.stdout), 4000): d.feed(enc.stdout[i:i + 4000])
        pic = None
        for _ in range(100):
            pic = d.take()
            if pic: break
            time.sleep(0.05)
        assert pic is not None and len(pic) == 277 * 160 * 4 and len(set(pic[::97])) > 3 and pic[3::4].count(255) == len(pic) // 4   # a picture, opaque
        d.set_size(100, 60)                                                       # restarts ffmpeg: it must get the key frame again from the decoder's own cache
        pic = None
        for _ in range(100):
            pic = d.take()
            if pic: break
            time.sleep(0.05)
        assert pic is not None and len(pic) == 100 * 60 * 4
    finally: d.close()


def test_video_feed_sends_a_raw_picture_under_the_header():
    import tempfile
    from hmiemu.ports import endpoints, pip_picture as pp
    v = endpoints.VideoPort(864, 480); d = tempfile.mkdtemp(prefix='lvv'); v.attach(os.path.join(d, 'v.raw'))
    feed = pp.VideoFeed(v.sock.getsockname()[1])
    pic = bytes([10, 20, 30, 255]) * (277 * 160)
    assert feed.send_picture(pic, 277, 160, 1.0) is False                        # not asked yet
    feed.request(0); assert feed.send_picture(pic, 277, 160, 1.0) is True
    time.sleep(0.2); v.on_datagrams(); assert v.frames == 1
    out = open(os.path.join(d, 'v.raw'), 'rb').read()
    assert out[:28] == pp.header(1, 0) and out[864 * 4:864 * 4 + 4] == bytes([10, 20, 30, 255]) and out[864 * 4 + 277 * 4:864 * 4 + 277 * 4 + 4] == bytes(4)
    assert out[160 * 864 * 4:160 * 864 * 4 + 4] == bytes([10, 20, 30, 255]) and out[161 * 864 * 4:161 * 864 * 4 + 4] == bytes(4)   # rows 1 to 160
    assert feed.send_picture(pic[:-4], 277, 160, 2.0) is False                   # wrong length: nothing
