"""Tests of `run mini-f5x-hud`'s pieces that need no firmware: the recipe (boot block stand-in, flash loaders), the live renderer
hmiemu/run/jadelive.py on made-up display lists and memory dumps, and the run's readiness."""
import os
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'hmiemu', 'run'))

import jadelive  # noqa: E402
from hmiemu import run_cmd, setup_cmd  # noqa: E402
from hmiemu.families.mini_f5x_hud import recipe  # noqa: E402

VB = 0x100                     # a made-up graphics memory: controller addresses from 0x100, 0x400 bytes


def test_mini_is_ready_for_setup_and_run():
    assert 'mini-f5x-hud' in run_cmd.READY and 'mini-f5x-hud' in setup_cmd.READY
    assert 'mini-f5x-hud' not in run_cmd.NOT_READY and 'mini-f5x-hud' not in setup_cmd.NOT_READY


def test_boot_block_matches_the_lab_script():
    # run_live.sh computes P (the table) and Z (the records) in the shell; the recipe must give the same bytes
    sh = open(os.path.join(ROOT, 'hmiemu', 'families', 'mini_f5x_hud', 'run_live.sh')).read()
    assert '--poke 1011EB44=$P --poke 1011EC00=$Z' in sh
    p = (bytes(8) + b''.join(struct.pack('<I', 0x1011EC00 + i * 0x100) for i in range(8)))
    assert recipe.boot_block_pokes() == [(0x1011EB44, p), (0x1011EC00, bytes(0x800))]


def test_flash_loaders_use_the_folder():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, 'jade'))
        open(os.path.join(d, 'jade', 'flash.txt'), 'w').write('10100000:F00000\n-device loader,file=elsewhere/flash.0.bin,addr=0x10100000,force-raw=on\n')
        ranges, loads = recipe.flash_loaders(d)
        assert ranges == '10100000:F00000'
        assert loads == ['-device', 'loader,file=%s,addr=0x10100000,force-raw=on' % os.path.join(d, 'jade', 'flash.0.bin')]


def lists_record(t, words):
    return struct.pack('<3I', t, 0, len(words)) + struct.pack('<%dI' % len(words), *words)


def fill(fb, colour, y, x, h, w):
    """registers FBR, XRES (stride 16), MDR0 (8 bits a pixel), FC, then a rectangle fill"""
    return [0xF1010110, fb, 0xF1010111, 16, 0xF1010108, 0, 0xF1010120, colour, 0x09410000, y << 16 | x, h << 16 | w]


def test_jadelive_draws_lists_up_to_the_dump_time_and_keeps_its_drawing():
    with tempfile.TemporaryDirectory() as d:
        lists, vram, out = os.path.join(d, 'lists.bin'), os.path.join(d, 'vram.bin'), os.path.join(d, 'frames')
        os.makedirs(out)
        mem = bytearray(0x400); mem[0x300:0x310] = b'\x55' * 16                       # the software's own data at 0x400 (controller address = offset + VB)
        open(vram, 'wb').write(mem); open(vram + '.at', 'w').write('1000\n')
        open(lists, 'wb').write(lists_record(500, fill(0x100, 0x77, 0, 0, 2, 4)) + lists_record(1500, fill(0x200, 0x99, 0, 0, 1, 2)))
        lv = jadelive.Live(lists, vram, VB, out, [jadelive.parse_display('a=100/200'), jadelive.parse_display('b=400:1')])
        assert lv.load_dump() and lv.run_lists()
        assert lv.mem[0x100:0x104] == b'\x77' * 4 and lv.mem[0x200] == 0         # the second list is after the dump's time: not yet
        lv.write()
        assert sorted(os.listdir(out)) == ['a_000001.png']                            # b was never drawn by a list
        mem[0:0x40] = b'\x11' * 0x40; mem[0x300:0x310] = b'\x66' * 16                    # a newer dump: the drawn rows (100..11F) stay, the rest is taken
        open(vram, 'wb').write(mem); open(vram + '.at', 'w').write('2000\n')
        assert lv.load_dump() and lv.run_lists()
        assert lv.mem[0x100:0x104] == b'\x77' * 4 and lv.mem[0x11F] == 0 and lv.mem[0x120] == 0x11 and lv.mem[0x400] == 0x66 and lv.mem[0x200:0x202] == b'\x99\x99'
        lv.write()
        assert 'a_000002.png' in os.listdir(out)                                       # buffer 200 was drawn last: shown
        assert not lv.load_dump()                                                      # nothing new


def test_jadelive_starts_and_stops():
    with tempfile.TemporaryDirectory() as d:
        p = subprocess.Popen([sys.executable, os.path.join(ROOT, 'hmiemu', 'run', 'jadelive.py'), os.path.join(d, 'l'), os.path.join(d, 'v'), '100', d, 'a=100'])
        try: assert p.wait(timeout=1) is None
        except subprocess.TimeoutExpired: pass
        p.terminate(); assert p.wait(timeout=5) is not None


def test_f3x_is_ready_and_holds_the_lab_calibration():
    from hmiemu.families.bmw_f3x_6wa import recipe as f3x
    assert 'bmw-f3x-6wa' in run_cmd.READY and 'bmw-f3x-6wa' in setup_cmd.READY and f3x.MOST and recipe.MOST  # the 6WA's MOST HUDTerminal (FBlock 82, unit 110c)
    sh = open(os.path.join(ROOT, 'hmiemu', 'families', 'bmw_f3x_6wa', 'run_live.sh')).read()
    cal = [l for l in sh.splitlines() if l.startswith('CAL=')][0][4:]
    assert f3x.FR_ENV['HUD_POKE'] == cal                                                 # the same 1:1 speed table as the lab script
    assert [a for a, _, _ in f3x.FR_PARTS] == [0x40000, 0x140000, 0x144000]


def test_jadelive_takes_a_high_memory_base_without_filling_below_it():
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, 'v'), 'wb').write(bytes(16)); open(os.path.join(d, 'v.at'), 'w').write('1\n')
        lv = jadelive.Live(os.path.join(d, 'l'), os.path.join(d, 'v'), 0x50000000, d, [])
        assert lv.load_dump() and len(lv.mem) == 0x50000010                              # (allocated lazily: the pages below are never written)
