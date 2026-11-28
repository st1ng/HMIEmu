"""Tests of the F-series live bus: the runners' live files (hmiemu/run/livefile.py), the MOST port bridge, the lab port host
(hmiemu/ports/live_ports.py) and the F-series controls files against the lab CAN files. No PSdZ data, firmware or emulator is needed:
every fixture is made up here."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'hmiemu', 'run'))

import livefile  # noqa: E402
from hmiemu import probe  # noqa: E402
from hmiemu.ports import endpoints  # noqa: E402

F_SERIES = ('mini-f5x-hud', 'bmw-f3x-6wa', 'bmw-6wb')


def crc8_reference(data_id, body):
    c = 0
    for x in bytes([data_id & 0xFF, data_id >> 8]) + body:
        c ^= x
        for _ in range(8): c = ((c << 1) ^ 0x1D) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def test_live_file_reads_as_it_grows():
    with tempfile.TemporaryDirectory() as d:
        lf = livefile.LiveFile(os.path.join(d, 'can'))
        assert lf.next() is None
        with open(os.path.join(d, 'can.in'), 'a') as f: f.write('1a1 00c0800c91\n12f 00')
        assert livefile.can_frame(lf.next()) == (0x1A1, bytes.fromhex('00c0800c91'))
        assert lf.next() is None                                  # a line without its end waits
        with open(os.path.join(d, 'can.in'), 'a') as f: f.write('808addf1013006\n# comment\n\n510 0000000000000010\n')
        assert [livefile.can_frame(w) for w in lf.lines()] == [(0x12F, bytes.fromhex('00808addf1013006')), (0x510, bytes.fromhex('0000000000000010'))]
        lf.sent('560', '4060000000000000')
        ms, ident, data = open(os.path.join(d, 'can.out')).read().split()
        assert int(ms) >= 0 and (ident, data) == ('560', '4060000000000000')
        assert livefile.most_msg('100 82 0 210 6 00034142'.split()) == (0x100, 0x82, 0, 0x210, 6, bytes.fromhex('00034142'))
        assert livefile.most_msg('100 82'.split()) is None


def test_most_port_round_trip():
    with tempfile.TemporaryDirectory() as d:
        b = endpoints.MostFileBridge()
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(('127.0.0.1', 0)); s.settimeout(2)
        s.sendto(endpoints.pack_most(0x100, 0x82, 0, 0x210, 6, b'\x00\x03AB'), ('127.0.0.1', endpoints.port_of(b.sock)))
        time.sleep(0.1); b.on_datagrams()                         # before attach: kept
        b.attach(os.path.join(d, 'most'))
        assert open(os.path.join(d, 'most.in')).read() == '100 82 0 210 6 00034142\n'
        with open(os.path.join(d, 'most.out'), 'w') as f: f.write('7 100 52 0 cff 2 00009800cf00\n')
        b.poll()
        assert endpoints.unpack_most(s.recv(2048)) == (0x100, 0x52, 0, 0xCFF, 2, bytes.fromhex('00009800cf00'))
        assert endpoints.unpack_most(b'\x01\x00\x82') is None
        b.detach()


def test_live_ports_announces_and_bridges():
    with tempfile.TemporaryDirectory() as work:
        run = os.path.join(work, 'files')
        p = subprocess.Popen([sys.executable, '-m', 'hmiemu.ports.live_ports', 'bmw-6wb', run, '--work', work, '--json'], cwd=ROOT,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            ports = json.loads(p.stdout.readline())
            assert ports['event'] == 'ports' and ports['can'][0]['bus'] == 'k-can' and 'most' in ports
            pf = os.path.join(work, 'bmw-6wb', 'run', 'ports.json')
            for _ in range(50):
                if os.path.exists(pf): break
                time.sleep(0.05)
            ann = json.load(open(pf)); assert ann['pid'] == p.pid and ann['can'] == ports['can']
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(('127.0.0.1', 0)); s.settimeout(3)
            s.sendto(endpoints.pack_can(0x3FD, bytes.fromhex('00008000ff')), ('127.0.0.1', ports['can'][0]['port']))
            s.sendto(endpoints.pack_most(0x100, 0x82, 2, 0x204, 6, b'\x00\x01\x01'), ('127.0.0.1', ports['most']['port']))
            for _ in range(50):
                time.sleep(0.05)
                if os.path.exists(os.path.join(run, 'most.in')) and open(os.path.join(run, 'most.in')).read(): break
            assert open(os.path.join(run, 'can.in')).read() == '3fd 00008000ff\n'
            assert open(os.path.join(run, 'most.in')).read() == '100 82 2 204 6 000101\n'
            with open(os.path.join(run, 'can.out'), 'a') as f: f.write('5 1b3 0011\n')
            assert endpoints.unpack_can(s.recv(64)) == (0x1B3, False, b'\x00\x11')
        finally:
            p.stdin.close(); p.wait(5)
        assert not os.path.exists(pf)                             # its own announcement is taken away at the end


def test_f_series_controls_match_the_lab_files():
    """the frames probe makes for the F-series signals are the frames the lab CAN files gave the firmware (counter 0 there too)"""
    def frame(fam, signal, value=None):
        c = probe.load_controls(fam); jobs, err = probe.plan(c, signal, [] if value is None else [value])
        assert err is None, err
        return {m['id']: probe.Message(c, m, v).next() for m, v in jobs}
    lab = lambda hexdata, data_id: (lambda b: bytes([crc8_reference(data_id, b[1:])]) + b[1:])(bytes.fromhex(hexdata))
    for fam in F_SERIES:
        on = frame(fam, 'ignition', 'on')
        assert on['510'] == bytes.fromhex('0000000000000010')
        assert on['12F'] == lab('00808ADDF1013006', 0x44)
        assert frame(fam, 'speed', '50')['1A1'] == lab('00C0800C91', 0xA9)
    assert frame('bmw-6wb', 'speed', '120')['1A1'] == lab('00C0001E91', 0xA9)
    assert frame('bmw-6wb', 'rpm', '2500')['0F3'] == lab('00A00F0000000000', 0xA6)
    g = frame('bmw-6wb', 'gear', 'D')
    assert g['3FD'] == lab('00008000FF', 0x39) and g['3A7'] == bytes(8)


def test_jade_flash_merges_like_armrun():
    """interleaved units: of each file only the 4K pages that are not all FF; pokes go into the image"""
    with tempfile.TemporaryDirectory() as d:
        a = bytearray(b'\xff' * 0x3000); a[0:4] = b'AAAA'; a[0x2000:0x2004] = b'aaaa'      # pages 0 and 2 of file a
        b = bytearray(b'\xff' * 0x3000); b[0x1000:0x1004] = b'BBBB'                        # page 1 of file b (both at the same base)
        open(os.path.join(d, 'a.bin'), 'wb').write(a); open(os.path.join(d, 'b.bin'), 'wb').write(b)
        out = subprocess.run([sys.executable, os.path.join(ROOT, 'hmiemu', 'run', 'jade_flash.py'), os.path.join(d, 'f'),
                              os.path.join(d, 'a.bin') + '@10120000', os.path.join(d, 'b.bin') + '@10120000', '--poke', '1011EB44=00112233'],
                             capture_output=True, text=True, check=True).stdout.split('\n')
        assert out[0] == '10100000:100000' and 'addr=0x10100000' in out[1]
        img = open(os.path.join(d, 'f.0.bin'), 'rb').read()
        assert img[0x20000:0x20004] == b'AAAA' and img[0x21000:0x21004] == b'BBBB' and img[0x22000:0x22004] == b'aaaa'
        assert img[0x1EB44:0x1EB48] == bytes.fromhex('00112233') and img[0x1EB48] == 0xFF and img[0x23000] == 0xFF


def test_inic_server_answers_over_its_socket():
    with tempfile.TemporaryDirectory() as d:
        model = os.path.join(d, 'm.py')
        open(model, 'w').write('def sent(ch, d, t): return [(0, d[::-1])]\ndef tick(t): return [(2, bytes([t & 255]))] if t > 5 else []\n')
        s0 = socket.socket(); s0.bind(('127.0.0.1', 0)); port = s0.getsockname()[1]; s0.close()
        p = subprocess.Popen([sys.executable, os.path.join(ROOT, 'hmiemu', 'ports', 'inic_server.py'), str(port), model], stdout=subprocess.PIPE, text=True)
        try:
            assert 'waiting' in p.stdout.readline()
            c = socket.create_connection(('127.0.0.1', port), timeout=5); f = c.makefile('rwb', buffering=0)
            f.write(b's 1 100 0102ab\n'); assert f.readline() == b'1\n' and f.readline() == b'0 ab0201\n'
            f.write(b't 3\n'); assert f.readline() == b'0\n'
            f.write(b't 7\n'); assert f.readline() == b'1\n' and f.readline() == b'2 07\n'
            f.close(); c.close()
            assert p.wait(5) == 0 and 'board gone' in p.stdout.read()
        finally:
            if p.poll() is None: p.kill()


def test_frrun_builds_and_runs_a_made_up_program():
    """the C runner of the FR side (hmiemu/run/fr): built with the machine's C compiler (skipped without one), run on a three-instruction program
    written here (ldi:8 #0,r0; add #1,r0; bra back to the add) for a million ticks"""
    import shutil
    import pytest
    cc = shutil.which('cc')
    if not cc: pytest.skip('no C compiler')
    src = os.path.join(ROOT, 'hmiemu', 'run', 'fr')
    with tempfile.TemporaryDirectory() as d:
        exe = os.path.join(d, 'frrun')
        subprocess.run([cc, '-O2', '-std=gnu11', '-o', exe, os.path.join(src, 'frrun.c'), os.path.join(src, 'frcore.c')], check=True, capture_output=True)
        img = bytearray(0x400); img[0:6] = bytes.fromhex('c000a410e0fe'); open(os.path.join(d, 'p.bin'), 'wb').write(img)
        out = subprocess.run([exe, os.path.join(d, 'p.bin'), '40000', '1000000'], env=dict(os.environ, HUD_ENTRY='40000'), capture_output=True, text=True, timeout=30).stdout
        assert 'stopped after 1000000 ticks at pc 04000' in out and '(step limit)' in out, out
