"""Tests of the run's ports, the probe's encodings and the controls files. No PSdZ data, firmware or emulator is needed: every
fixture is made up here."""
import glob
import json
import os
import socket
import struct
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hmiemu import probe  # noqa: E402
from hmiemu.ports import endpoints, someip_gw  # noqa: E402
from hmiemu.setup import steps  # noqa: E402


def crc8_reference(data_id, body):
    """CRC-8, polynomial 1D, bit by bit (not the table form of probe.py)"""
    c = 0
    for x in bytes([data_id & 0xFF, data_id >> 8]) + body:
        c ^= x
        for _ in range(8): c = ((c << 1) ^ 0x1D) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def controls_files():
    return sorted(glob.glob(os.path.join(ROOT, 'hmiemu', 'families', '*', 'controls.json')))


def test_controls_files_are_consistent():
    assert controls_files(), 'no controls.json found'
    for p in controls_files():
        c = json.load(open(p))
        assert c['schema'] == 1 and c['family'] == os.path.basename(os.path.dirname(p)).replace('_', '-')
        msgs = {m['name']: m for m in c['messages']}
        for m in c['messages']:
            assert len(bytes.fromhex(m['init'])) == m['length'], m['name']
            for f in m.get('fields', []):
                assert f['start_bit'] + f['length'] <= 8 * m['length'], (m['name'], f['name'])
            if 'checksum' in m: assert m['checksum']['algorithm'] in c['checksums']
        for s in c['signals']:
            assert isinstance(s['verified'], bool)
            if s['kind'] == 'enum':
                for st in s['states'].values():
                    for x in st['send']:
                        assert x['message'] in msgs
                        names = {f['name'] for f in msgs[x['message']].get('fields', [])}
                        assert set(x.get('fields', {})) <= names
            else:
                assert s['field'] in {f['name'] for f in msgs[s['message']]['fields']}


def test_probe_encoding_counter_and_checksum():
    c = {'checksums': {'k': {'polynomial': '0x1D'}}}
    m = dict(name='m', id='123', length=8, init='0000000000000000', cycle_ms=100,
             fields=[dict(name='v', start_bit=12, length=12, byte_order='little', factor=10, offset=0)],
             counter=dict(start_bit=8, length=4, min=0, max=14), checksum=dict(algorithm='k', byte=0, data_id='0x00A6'))
    e = probe.Message(c, m, {'v': 3000})
    frames = [e.next() for _ in range(16)]
    for k, f in enumerate(frames):
        assert f[1] & 0x0F == k % 15                              # counter 0..14
        assert (f[2] << 4 | f[1] >> 4) == 300                     # 3000 / 10 at bits 12..23
        assert f[0] == crc8_reference(0xA6, f[1:])


def test_probe_ascii_and_big_fields():
    c = {'checksums': {}}
    m = dict(name='t', id='380', length=7, init='00' * 7, fields=[dict(name='s', start_bit=0, length=56, byte_order='big', kind='ascii', default='ABC')])
    assert probe.Message(c, m, {}).next() == b'ABC    '


def test_can_bridge_files_and_frames():
    class Ev:
        def __init__(self): self.got = []
        def emit(self, e, **f): self.got.append((e, f))
    with tempfile.TemporaryDirectory() as d:
        ev = Ev(); b = endpoints.CanFileBridge('k-can', ev); b.attach(os.path.join(d, 'can'))
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(('127.0.0.1', 0)); s.settimeout(2)
        s.sendto(endpoints.pack_can(0x1A1, bytes([1, 2, 3])), ('127.0.0.1', endpoints.port_of(b.sock)))
        time.sleep(0.1); b.on_datagrams()
        assert open(os.path.join(d, 'can.in')).read() == '1a1 010203\n'
        with open(os.path.join(d, 'can.out'), 'w') as f: f.write('12 560 4060000000000000\n')
        b.poll()
        ident, ext, data = endpoints.unpack_can(s.recv(64))
        assert (ident, ext, data) == (0x560, False, bytes.fromhex('4060000000000000'))
        assert ev.got[0] == ('can', dict(bus='k-can', id='560', data='4060000000000000', dir='tx'))
        b.detach()


def test_video_port_assembles_pieces():
    with tempfile.TemporaryDirectory() as d:
        v = endpoints.VideoPort(8, 4); v.attach(os.path.join(d, 'v.raw'))
        px = bytes(range(256))[:6 * 3 * 4]                        # a 6 x 3 picture
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for off in range(0, len(px), 20):
            s.sendto(struct.pack('>IIII', 6, 3, 7, off) + px[off:off + 20], ('127.0.0.1', endpoints.port_of(v.sock)))
        time.sleep(0.1); v.on_datagrams()
        out = open(os.path.join(d, 'v.raw'), 'rb').read()
        assert len(out) == 8 * 4 * 4 and v.frames == 1
        for y in range(3): assert out[y * 32:y * 32 + 24] == px[y * 24:y * 24 + 24] and out[y * 32 + 24:y * 32 + 32] == bytes(8)
        assert out[96:] == bytes(32)


def _sd_offer(port):
    entry = struct.pack('>BBBBHHB', 1, 0, 0, 0x10, 0xB006, 1, 1) + b'\0\0\x03' + struct.pack('>I', 4)
    opt = struct.pack('>HBB', 9, 4, 0) + someip_gw.CLUSTER_IP + struct.pack('>BBH', 0, 17, port)
    body = b'\xc0\0\0\0' + struct.pack('>I', len(entry)) + entry + struct.pack('>I', len(opt)) + opt
    return struct.pack('>HHIHHBBBB', 0xFFFF, 0x8100, 8 + len(body), 0, 1, 1, 1, 2, 0) + body


def _eth_udp(sp, dp, data, dst_ip):
    u = struct.pack('>HHHH', sp, dp, 8 + len(data), 0) + data
    ip = struct.pack('>BBHHHBBH', 0x45, 0, 20 + len(u), 1, 0, 64, 17, 0) + someip_gw.CLUSTER_IP + dst_ip
    return b'\x02\0\0\0\0\x96' + b'\x00\x10\x8d\x22\x33\x44' + struct.pack('>HHH', 0x8100, 73, 0x0800) + ip + u


def test_someip_gateway_rewrites_offers_and_routes_answers():
    g = someip_gw.Gateway(known_ports=(30502,))
    q = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); q.bind(('127.0.0.1', 0)); q.settimeout(2)
    g.qemu_port = q.getsockname()[1]
    cl = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); cl.bind(('127.0.0.1', 0)); cl.settimeout(2)
    sd = g.ports()['sd_port']; svc = g.ports()['ports']['30502']
    cl.sendto(b'\xff\xff\x81\x00' + bytes(24), ('127.0.0.1', sd)); time.sleep(0.05); g.on_readable(g.sd)
    q.recv(2048)                                                   # the discovery message went to the cluster side
    g._from_cluster(_eth_udp(30490, 30490, _sd_offer(30502), bytes((239, 192, 255, 251))))
    m = cl.recv(2048)
    assert m[-8:-4] == bytes((127, 0, 0, 1)) and struct.unpack('>H', m[-2:])[0] == svc
    cl.sendto(b'request', ('127.0.0.1', svc)); time.sleep(0.05); g.on_readable(g.svc[30502])
    f = q.recv(2048); ip = f[18:]; sport, dport = struct.unpack('>HH', ip[20:24])
    assert dport == 30502 and ip[12:16] == someip_gw.OWN_IP and ip[28:] == b'request'
    g._from_cluster(_eth_udp(30502, sport, b'answer', someip_gw.OWN_IP))
    assert cl.recv(2048) == b'answer'


def test_setup_steps_skip_when_up_to_date():
    class Ev:
        def __init__(self): self.t = []
        def progress(self, i, n, t): self.t.append(t)
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, 'in.bin'); open(src, 'wb').write(b'abc'); calls = []
        def fn(): calls.append(1); open(os.path.join(d, 'out.bin'), 'wb').write(b'x')
        st = [dict(id='a', text='make', inputs=[src], outputs=['out.bin'], fn=fn)]
        ev = Ev(); steps.Runner(ev, d, st).run(); steps.Runner(ev, d, st).run()
        assert calls == [1] and ev.t[1].endswith('(up to date)')
        os.utime(src, (time.time() + 5, time.time() + 5)); steps.Runner(ev, d, st).run()
        assert calls == [1, 1]


def test_find_unit_takes_newest_version():
    with tempfile.TemporaryDirectory() as d:
        s = os.path.join(d, 'psdzdata', 'swe', 'swfl'); os.makedirs(s)
        for v in ('004_039_004', '005_010_007'):
            for k in ('bin', 'xml'): open(os.path.join(s, 'swfl_00003313.%s.%s' % (k, v)), 'w').close()
        f = steps.find_unit(d, '3313')
        assert f[2] == '005_010_007' and f[0].endswith('swfl_00003313.bin.005_010_007')
        assert steps.find_unit(d, '3314') is None


def test_commands_fail_honestly(capsys):
    import argparse
    from hmiemu import run_cmd, setup_cmd
    with tempfile.TemporaryDirectory() as d:
        a = argparse.Namespace(json=True, work=d, family='bmw-6wb', psdz=d, variant=None)
        assert setup_cmd.main(a) == 1 and run_cmd.main(a) == 1
        a.family = 'g30-high'
        assert run_cmd.main(a) == 1                                # not set up
        assert setup_cmd.main(a) == 1                              # no units in the folder
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert all(x['event'] == 'done' and not x['ok'] and x['error'] for x in lines) and len(lines) == 4
    assert 'run setup first' in lines[2]['error'] and 'swfl_00003313' in lines[3]['error']
