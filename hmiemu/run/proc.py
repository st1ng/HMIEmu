"""Child processes of a run: each in its own process group, so that stopping it also stops what it started; every child is
ended when the run ends (SIGTERM to the group, SIGKILL after a grace time)."""
import os
import signal
import subprocess
import time


class Child:
    def __init__(self, name, popen, critical):
        self.name = name; self.p = popen; self.critical = critical; self.stopping = False

    def alive(self):
        return self.p.poll() is None


class Children:
    def __init__(self):
        self.all = []

    def start(self, name, argv, env=None, cwd=None, log=None, critical=True, stdout=None):
        """log: file name for standard output and error (appended); stdout=subprocess.PIPE to read it instead"""
        out = open(log, 'ab') if log and stdout is None else stdout
        err = open(log, 'ab') if log else subprocess.DEVNULL
        e = dict(os.environ); e.update(env or {})
        p = subprocess.Popen(argv, env=e, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out if out is not None else subprocess.DEVNULL,
                             stderr=err, start_new_session=True)
        c = Child(name, p, critical); self.all.append(c)
        return c

    def crashed(self):
        """the first critical child that ended by itself, or None"""
        for c in self.all:
            if c.critical and not c.stopping and c.p.poll() is not None: return c
        return None

    def stop(self, child, grace=3.0):
        child.stopping = True
        if child.p.poll() is None:
            try: os.killpg(child.p.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError): pass
        end = time.time() + grace
        while child.p.poll() is None and time.time() < end: time.sleep(0.05)
        if child.p.poll() is None:
            try: os.killpg(child.p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError): pass
            child.p.wait()
        try: os.killpg(child.p.pid, signal.SIGKILL)          # anything the child left in its group
        except (ProcessLookupError, PermissionError): pass

    def stop_all(self):
        for c in self.all: c.stopping = True
        for c in self.all:
            if c.p.poll() is None:
                try: os.killpg(c.p.pid, signal.SIGTERM)
                except (ProcessLookupError, PermissionError): pass
        for c in self.all: self.stop(c)
        self.all = []


def describe_exit(child):
    rc = child.p.returncode
    if rc is None: return 'running'
    if rc < 0:
        try: return 'ended by signal %s' % signal.Signals(-rc).name
        except ValueError: return 'ended by signal %d' % -rc
    return 'ended with exit code %d' % rc
