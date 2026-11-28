"""Family supra-mid (docs/families/supra-mid.md): detection, the recipe's differences from the platform's, and shader subroutines (`call` / `ret`) in both
renderers on instructions made here. No firmware needed."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'hmiemu', 'run'))

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from hmiemu.families import registry, vehicles  # noqa: E402
from hmiemu.families.g30_high import recipe as high  # noqa: E402
from hmiemu.families.supra_mid import recipe  # noqa: E402


def test_registry_matches_the_names_and_units():
    for n in ('IC_MID-BO_G4-IC-APIX_HUD', 'IC_MID-BO_G4-IC-OABR_NO_HUD', 'IC_MID-BO_G4'):
        assert registry.match(n)['id'] == 'supra-mid'
    assert registry.match('IC_MID-JCI-IC-X')['id'] == 'g30-mid' and registry.match('IC_MID-G3_5-IC-X')['id'] == 'mini-digital'
    assert registry.match('nothing', ['00005ffb', '00005ffc'])['id'] == 'supra-mid'
    assert vehicles.name('J29') == 'Toyota GR Supra'


def test_recipe_codes_hud_type_2_and_has_its_own_projector_memory():
    assert recipe.OUTPUTS == high.OUTPUTS and 'hud_a2000.bin' in recipe.OUTPUTS and recipe.HUD_TYPE == 2

    class R:
        dir = '/w/supra-mid'; rd = dir + '/run'; state = dir + '/state'
    e = recipe.kss_env(R)
    assert e['MINIKSS_ARHMEM2'] == 'a2000:/w/supra-mid/hud_a2000.bin' and e['MINIKSS_ARHMEM'].endswith('dfe_17f3000.bin')
    assert recipe.DISPLAYS == {(1280, 480): 'cluster', (480, 240): 'hud'} and recipe.PORTS == high.PORTS
    assert set(recipe.VERIFIED) == set(recipe.UNITS) and set(recipe.NAND_VERSIONS) == set(recipe.VERIFIED.values())


def test_projector_stand_in_memory_passes_the_checks_the_firmware_makes():
    """the blocks' and records' checksums, the limits of block 1's first bytes and the word of block 2 (docs/families/supra-mid.md, section 5)"""
    import importlib.util, os, struct
    from hmiemu.setup.fwcodec import crc32_msb as crc
    spec = importlib.util.spec_from_file_location('supra_hud_mem', os.path.join(os.path.dirname(recipe.__file__), '..', '..', 'setup', 'supra_hud_mem.py'))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    d = m.image(); B = m.BASE
    for at, size in ((0xA2000, 0x10C), (0xA4000, 0x40), (0xA6000, 0x60)):
        assert struct.unpack_from('>I', d, at - B)[0] == crc(d[at - B + 4:at - B + size])
    lo = (0, 0, 0, 0, 0, 0, 0, 0, 0, 3, 0, 1, 0, 0, 0, 0); hi = (1, 1, 1, 3, 3, 2, 4, 0, 3, 10, 2, 1, 0, 0, 0, 0)
    assert all(lo[i] <= d[4 + i] <= hi[i] for i in range(16)) and d[0x0D] < 4
    assert struct.unpack_from('>H', d, 0xA4000 - B + 0x0C)[0] == 10
    assert d[0x22] and d[0x25] <= 128 and d[0x24] == d[0x26]                    # a motor that moves, inside the step tables
    for at, counted, limit in ((0xB8000, 0x40, 0x40), (0xB8040, 0x20, 0x20), (0xB8060, 0xC6, 0xC8), (0xB8128 + 0xB0 * 11, 0xAF, 0xB0)):
        o = at - B
        assert struct.unpack_from('>H', d, o)[0] == counted <= limit and struct.unpack_from('>I', d, o + counted - 4)[0] == crc(d[o:o + counted - 4])


def test_variant_steps_write_the_hud_type_into_area_1():
    import struct
    from hmiemu.families.rr_bo import recipe as rr
    import tempfile, os
    # a made-up unit: the coding description (stamp, sizes, twelve area offsets), the default block 2Ch after the offsets, the time-out
    offs = [0, 0x90] + [0x100 + 0x10 * i for i in range(10)]; size = 0x1C0
    img = bytearray(0x1000)
    t = 0x200; img[t - 20:t - 13] = b'\xff' * 7; img[t - 10:t - 8] = struct.pack('<H', size); img[t - 8:t - 6] = struct.pack('<H', size + 7)
    img[t:t + 24] = struct.pack('<12H', *offs); blk = t + 0x2C; img[blk + size:blk + size + 7] = b'\xff' * 7
    img[blk + 0x90 + 0x1F] = 0x43
    img[0x800:0x804] = rr.thumb_movw(0, 10000); img[0x804:0x806] = struct.pack('<H', 0x2108)
    with tempfile.TemporaryDirectory() as D:
        open(os.path.join(D, 'aaaa.bin'), 'wb').write(img)

        class Ctx:
            dir = D; psdz = D
        found = rr.steps.find_unit; rr.steps.find_unit = lambda psdz, u: (os.path.join(D, u), os.path.join(D, u), '1')
        try: S = rr.variant_steps(Ctx, 'x', ('aaaa', 'b', 'c', 'd'), {}, (0, 0), hud_mem='supra_hud_mem.py', hud_type=2)
        finally: rr.steps.find_unit = found
        k = [s for s in S if s['id'] == 'kss'][0]; assert k['params']['hud_type'] == 2
        k['fn'](); out = open(os.path.join(D, 'k_image.bin'), 'rb').read()
        assert out[blk + 0x90 + 0x1F] == 0x23 and out[blk + 0x59] & 4 and out[blk + 0x31] & 4
        r = [s for s in S if s['id'] == 'remote'][0]; assert r['params'] == dict(tool='supra_hud_mem.py') and 'hud_a2000.bin' in r['outputs']


# ---- shader subroutines -------------------------------------------------------------------------------------------------------------------

def ins(op, dst=None, a=None, b=None, imm=0, cond=0):
    """one instruction as vivrender.decode gives it; a source is ('t' | 'u', register); all four components, no swizzle change"""
    def src(x):
        if x is None: return dict(use=0, reg=0, swiz=0xE4, neg=0, abs=0, amode=0, rg=0)
        return dict(use=1, reg=x[1], swiz=0xE4, neg=0, abs=0, amode=0, rg=0 if x[0] == 't' else 2)
    return dict(op=op, cond=cond, sat=0, dst_use=dst is not None, dst_amode=0, dst=dst or 0, mask=0xF, tex=0, tex_swiz=0xE4, imm=imm, src=[src(a), src(b), src(None)])


MOV, ADD, CALL, RET, BRANCH, NOP = 9, 1, 0x14, 0x15, 0x16, 0
# main program 0..3; a subroutine at 5..6 (t2 = t1 + u1) and one at 7..11 that calls the first and has an early `ret` behind a branch
PROGRAM = {0: ins(MOV, 1, ('u', 0)), 1: ins(CALL, imm=5), 2: ins(MOV, 3, ('t', 2)), 3: ins(CALL, imm=7), 4: ins(NOP),
           5: ins(ADD, 2, ('t', 1), ('u', 1)), 6: ins(RET),
           7: ins(CALL, imm=5), 8: ins(BRANCH, imm=10), 9: ins(RET), 10: ins(ADD, 4, ('t', 2), ('t', 2)), 11: ins(RET)}
UNI = {0: (1.0, 2.0, 3.0, 4.0), 1: (10.0, 20.0, 30.0, 40.0)}


def test_software_renderer_carries_out_calls():
    from vivrender import run_shader, Code, sub_end, reach
    code = Code(PROGRAM.__getitem__)
    assert sub_end(code, 5) == 6 and sub_end(code, 7) == 11            # the `ret` at 9 is jumped over by the branch at 8
    assert reach(code, 0, 3) == [0, 1, 2, 3, 5, 6, 7, 8, 9, 10, 11]    # instruction 4 belongs to nothing
    t = np.zeros((3, 64, 4), np.float32)
    run_shader(code, 0, 3, t, lambda r: np.array(UNI[r], np.float32))
    assert (t[:, 1] == UNI[0]).all() and (t[:, 2] == (11, 22, 33, 44)).all() and (t[:, 3] == (11, 22, 33, 44)).all()
    assert (t[:, 4] == (22, 44, 66, 88)).all()                         # the nested call ran, the branch skipped the early `ret`


def test_software_renderer_skips_a_call_a_branch_jumps_over():
    from vivrender import run_shader, Code
    prog = dict(PROGRAM); prog.update({0: ins(BRANCH, imm=2), 1: ins(CALL, imm=5), 2: ins(MOV, 3, ('u', 0)), 3: ins(NOP)})
    t = np.zeros((2, 64, 4), np.float32)
    run_shader(Code(prog.__getitem__), 0, 3, t, lambda r: np.array(UNI[r], np.float32))
    assert (t[:, 2] == 0).all() and (t[:, 3] == UNI[0]).all()


def test_a_subroutine_without_an_end_is_refused():
    from vivrender import Code, sub_end
    with pytest.raises(SystemExit): sub_end(Code(lambda pc: ins(NOP)), 5)


def test_gl_translation_writes_the_subroutine_out_at_the_call():
    from vivrender import Code, DONE
    from vivgl import glsl
    body, units, nu = glsl(Code(PROGRAM.__getitem__), 0, 3, False)
    assert units == [] and nu == 2
    assert body.count('{ int skip = 0;') == 3                          # the calls at 1, 3 and (inside the second subroutine) 7
    assert body.count('t[2].xyzw = r.xyzw') == 2 and 't[4].xyzw = r.xyzw' in body
    assert 'skip = 10;' in body and 'skip = %d;' % DONE in body        # the branch and the early `ret` of the second subroutine
    lines = body.split('\n')
    assert lines[0].startswith('  { vec4 r = uv[0]') and not any(l.startswith('  if (skip <=') for l in lines if 't[1]' in l)   # the main range has no branch: no guards


# ---- guidance gate and picture size ----------------------------------------------------------------------------------------------------

def test_gate_passes_one_answer_per_request():
    """the Supra's cluster answers a guidance request twice; the writer must see one answer"""
    import select
    import socket
    import struct
    from hmiemu.ports import someip_gate as sg
    svc = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); svc.bind(('127.0.0.1', 0)); svc.settimeout(2)
    gate = sg.TcpGate(svc.getsockname()[1])
    c = socket.create_connection(('127.0.0.1', gate.port)); c.settimeout(0.3)

    def pump(n=6):
        for _ in range(n):
            for s in select.select(gate.sockets(), [], [], 0.05)[0]: gate.on_readable(s)
    try:
        pump()
        got = b''
        for sess in (1, 2):
            req = struct.pack('>HHIHHBBBB', 0xB006, 9, 8 + 4, 0x55, sess, 1, 1, 0, 0) + b'abcd'
            c.sendall(req); pump()
            d, a = svc.recvfrom(65536); assert d == req
            ans = d[:4] + struct.pack('>I', 8) + d[8:14] + b'\x80\x00'
            svc.sendto(ans, a); svc.sendto(ans, a); pump()           # the answer and its second copy
            try: got += c.recv(65536)
            except socket.timeout: pass
        assert len(got) == 32 and got[10:12] == b'\x00\x01' and got[26:28] == b'\x00\x02'
        assert gate.forwarded == 2 and gate.answered == 2
    finally:
        c.close(); gate.close(); svc.close()


def test_video_feed_draws_the_size_the_cluster_names():
    from hmiemu.ports import pip_picture as pp
    feed = pp.VideoFeed(9)
    feed.request(1, 460, 237); assert feed.plane == 1 and feed.size == (460, 237)
    feed.request(1); assert feed.size == pp.SIZES[1]
    feed.request(0, 5000, 100); assert feed.plane == 0 and feed.size == pp.SIZES[0]        # a size that does not fit the frame: the usual one
    pytest.importorskip('PIL')
    assert pp.render(7, '100 m', 'Sample street', 1, size=(460, 237)).size == (460, 237)
