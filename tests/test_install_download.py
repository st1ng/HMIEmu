"""The QEMU download keeps the certificate check on and still works when the Python in use has no root certificates (the python.org
macOS installers): certifi or the system's CA file first, curl last.  No network: the opener and curl are replaced."""
import hashlib
import ssl
import urllib.error

import pytest

from hmiemu import install

URL = 'https://download.qemu.org/qemu-0.0.0.tar.xz'
DATA = b'archive bytes' * 1000
SHA = hashlib.sha256(DATA).hexdigest()


class Out:
    def __init__(self): self.lines = []
    def log(self, t): self.lines.append(t)


def cert_error():
    return urllib.error.URLError(ssl.SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] unable to get local issuer certificate'))


def test_cert_error_is_recognised():
    assert install._is_cert_error(cert_error())
    assert not install._is_cert_error(urllib.error.URLError(OSError('connection refused')))


def test_open_https_retries_with_a_ca_file_and_never_turns_the_check_off(monkeypatch):
    seen = []

    def fake_urlopen(req, timeout=None, context=None):
        seen.append(context)
        if context is None: raise cert_error()
        return 'response'
    monkeypatch.setattr(install.urllib.request, 'urlopen', fake_urlopen)
    monkeypatch.setattr(install, '_ca_files', lambda: ['/some/ca.pem'])
    made = []
    monkeypatch.setattr(install.ssl, 'create_default_context', lambda cafile=None: made.append(cafile) or 'ctx')
    out = Out()
    assert install.open_https(out, object()) == 'response'
    assert seen == [None, 'ctx'] and made == ['/some/ca.pem']              # the default context first, then one that checks against the file
    assert any('/some/ca.pem' in l for l in out.lines)


def test_open_https_passes_other_errors_on(monkeypatch):
    def fake_urlopen(req, timeout=None, context=None): raise urllib.error.URLError(OSError('connection refused'))
    monkeypatch.setattr(install.urllib.request, 'urlopen', fake_urlopen)
    monkeypatch.setattr(install, '_ca_files', lambda: pytest.fail('a network error must not try other CA files'))
    with pytest.raises(urllib.error.URLError): install.open_https(Out(), object())


def test_open_https_raises_the_first_error_when_no_file_verifies(monkeypatch):
    def fake_urlopen(req, timeout=None, context=None): raise cert_error()
    monkeypatch.setattr(install.urllib.request, 'urlopen', fake_urlopen)
    monkeypatch.setattr(install, '_ca_files', lambda: ['/a.pem'])
    monkeypatch.setattr(install.ssl, 'create_default_context', lambda cafile=None: 'ctx')
    with pytest.raises(urllib.error.URLError) as e: install.open_https(Out(), object())
    assert install._is_cert_error(e.value)


def _no_roots(monkeypatch):
    def fail(out, req): raise cert_error()
    monkeypatch.setattr(install, 'open_https', fail)


def test_download_falls_back_to_curl_and_checks_the_checksum(tmp_path, monkeypatch):
    _no_roots(monkeypatch)
    calls = []

    def fake_curl(out, url, part, timeout):
        calls.append(url)
        with open(part, 'wb') as f: f.write(DATA)
    monkeypatch.setattr(install, 'download_with_curl', fake_curl)
    dest = str(tmp_path / 'dl' / 'qemu.tar.xz')
    install.download(Out(), URL, dest, SHA, 60)
    assert calls == [URL] and open(dest, 'rb').read() == DATA and not (tmp_path / 'dl' / 'qemu.tar.xz.part').exists()


def test_download_by_curl_still_refuses_a_wrong_file(tmp_path, monkeypatch):
    _no_roots(monkeypatch)
    monkeypatch.setattr(install, 'download_with_curl', lambda out, url, part, timeout: open(part, 'wb').write(b'something else'))
    dest = str(tmp_path / 'qemu.tar.xz')
    with pytest.raises(install.Fail, match='pinned checksum'): install.download(Out(), URL, dest, SHA, 60)
    assert not (tmp_path / 'qemu.tar.xz').exists() and not (tmp_path / 'qemu.tar.xz.part').exists()


def test_download_says_what_to_do_when_nothing_verifies(tmp_path, monkeypatch):
    _no_roots(monkeypatch)

    def no_curl(out, url, part, timeout): raise install.Fail('curl is not installed')
    monkeypatch.setattr(install, 'download_with_curl', no_curl)
    with pytest.raises(install.Fail) as e: install.download(Out(), URL, str(tmp_path / 'x'), SHA, 60)
    assert 'Install Certificates.command' in str(e.value) and 'CERTIFICATE_VERIFY_FAILED' in str(e.value)


def test_download_refuses_other_hosts(tmp_path):
    with pytest.raises(install.Fail, match='refusing'): install.download(Out(), 'https://example.org/x.tar.xz', str(tmp_path / 'x'), SHA, 60)
    with pytest.raises(install.Fail, match='refusing'): install.download(Out(), 'http://download.qemu.org/x.tar.xz', str(tmp_path / 'x'), SHA, 60)


def _tar(path, members):
    import io
    import tarfile
    with tarfile.open(path, 'w:xz') as tf:
        for name, kind, data in members:
            ti = tarfile.TarInfo(name)
            if kind == 'file': ti.size = len(data); tf.addfile(ti, io.BytesIO(data))
            elif kind == 'dir': ti.type = tarfile.DIRTYPE; tf.addfile(ti)
            else: ti.type = tarfile.SYMTYPE; ti.linkname = data; tf.addfile(ti)


def test_extract_leaves_out_links_that_point_outside_the_tree(tmp_path):
    """QEMU's source holds one absolute link (roms/edk2/.../X11IncludeHack -> /opt/X11/include): it is not created, the rest unpacks."""
    arc = str(tmp_path / 'q.tar.xz')
    _tar(arc, [('q-1/', 'dir', None), ('q-1/VERSION', 'file', b'1.2.3\n'), ('q-1/a/', 'dir', None), ('q-1/a/real', 'file', b'x'),
               ('q-1/a/ok', 'link', 'real'), ('q-1/a/abs', 'link', '/opt/X11/include'), ('q-1/a/up', 'link', '../../../etc')])
    out = Out(); dest = str(tmp_path / 'src')
    install.extract(out, arc, dest, '1.2.3', 60)
    import os
    assert os.path.islink(os.path.join(dest, 'a', 'ok')) and open(os.path.join(dest, 'a', 'real')).read() == 'x'
    assert not os.path.lexists(os.path.join(dest, 'a', 'abs')) and not os.path.lexists(os.path.join(dest, 'a', 'up'))
    assert any('left out 2 link(s)' in l and '/opt/X11/include' in l for l in out.lines)


def test_extract_still_refuses_paths_that_climb_out(tmp_path):
    arc = str(tmp_path / 'q.tar.xz')
    _tar(arc, [('q-1/VERSION', 'file', b'1.2.3\n'), ('q-1/../evil', 'file', b'x')])
    with pytest.raises(install.Fail, match='unsafe path'): install.extract(Out(), arc, str(tmp_path / 'src'), '1.2.3', 60)
    assert not (tmp_path / 'evil').exists()
