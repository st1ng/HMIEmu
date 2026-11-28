"""The live renderer's picture writer (hmiemu/run/liverender.py): files are written in a thread of their own, the newest picture first."""
import json

import pytest

np = pytest.importorskip('numpy')
Image = pytest.importorskip('PIL.Image')


def test_the_newest_picture_is_written_and_close_flushes(tmp_path, capsys):
    from hmiemu.run import liverender
    w = liverender.Writer(str(tmp_path))
    for n in range(1, 40): w.put('cluster', np.full((8, 16, 3), n, np.uint8), 16, 8, n)      # faster than the thread can write
    w.close()
    said = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    ns = [s['n'] for s in said if s.get('display') == 'cluster']
    assert ns and ns == sorted(ns) and ns[-1] == 39, 'the newest picture is the last one written'
    im = Image.open(tmp_path / 'cluster.png')
    assert im.size == (16, 8) and im.getpixel((0, 0)) == (39, 39, 39)
    assert not (tmp_path / 'cluster.png.tmp').exists(), 'a reader never sees a half-written name'


def test_two_displays_are_kept_apart(tmp_path, capsys):
    from hmiemu.run import liverender
    w = liverender.Writer(str(tmp_path))
    w.put('cluster', np.full((4, 6, 3), 10, np.uint8), 6, 4, 1); w.put('hud', np.full((2, 3, 3), 200, np.uint8), 3, 2, 1)
    w.close(); capsys.readouterr()
    assert Image.open(tmp_path / 'cluster.png').size == (6, 4) and Image.open(tmp_path / 'hud.png').getpixel((0, 0)) == (200, 200, 200)


def test_an_older_picture_never_replaces_a_newer_one(tmp_path, capsys):
    import time
    from hmiemu.run import liverender

    class Slow(liverender.Writer):
        def encode(self, rgb, path):
            if rgb[0, 0, 0] == 1: time.sleep(0.4)                        # the first picture is still being encoded when the second one is done
            super().encode(rgb, path)

    w = Slow(str(tmp_path), threads=2)
    w.put('cluster', np.full((4, 6, 3), 1, np.uint8), 6, 4, 1); time.sleep(0.1)
    w.put('cluster', np.full((4, 6, 3), 2, np.uint8), 6, 4, 2)
    w.close()
    said = [json.loads(line)['n'] for line in capsys.readouterr().out.splitlines()]
    assert said == [2], 'the older picture was not announced'
    assert Image.open(tmp_path / 'cluster.png').getpixel((0, 0)) == (2, 2, 2)
    assert sorted(p.name for p in tmp_path.iterdir()) == ['cluster.png'], 'no temporary file is left behind'


def test_raw_pictures_follow_the_header_and_the_png_is_throttled(tmp_path, capsys):
    import struct
    import time
    from hmiemu.run import liverender
    w = liverender.Writer(str(tmp_path), raw=True, png_interval=60)
    a = np.arange(4 * 6 * 3, dtype=np.uint8).reshape(4, 6, 3)
    w.put('cluster', a, 6, 4, 1)
    time.sleep(0.3)                                                      # the first picture goes through, then the PNG waits for its interval
    w.put('cluster', a[::-1], 6, 4, 2)
    w.close()
    said = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [s['n'] for s in said] == [1, 2] and all(s['raw'].endswith('cluster.rgb') for s in said)
    d = (tmp_path / 'cluster.rgb').read_bytes()
    assert struct.unpack('<4sIII', d[:16]) == (b'HMRG', 6, 4, 2) and len(d) == 16 + 6 * 4 * 3
    assert d[16:] == a[::-1].tobytes(), 'R G B, top row first'
    assert Image.open(tmp_path / 'cluster.png').getpixel((0, 0)) == tuple(a[0, 0]), 'the PNG of picture 1 stays: picture 2 came inside its interval'
    assert sorted(p.name for p in tmp_path.iterdir()) == ['cluster.png', 'cluster.rgb']
