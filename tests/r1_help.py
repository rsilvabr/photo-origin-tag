"""Helpers of the v0.9.0 tests: what another program does to a photo while the
tagger runs (saves it, holds it open, puts its date back)."""

import contextlib
import ctypes
import os
import shutil
import subprocess
from pathlib import Path

import photo_origin_tag as pot

GENERIC_READ, FILE_SHARE_READ, SHARE_ALL = 0x80000000, 1, 7


def between_plan_and_write(monkeypatch, do):
    """Run do() after the plan is made and before the first write: what a run
    that waits for minutes (or a window that waits for a yes) can meet."""
    real = pot._write_all

    def hook(*a, **kw):
        do()
        return real(*a, **kw)
    monkeypatch.setattr(pot, "_write_all", hook)


def after_the_copy(monkeypatch, do):
    """Run do() once, when exiftool has written the temporary copy."""
    real, done = pot.run_exiftool, []

    def hook(args, **kw):
        r = real(args, **kw)
        if "-o" in args and not done:
            done.append(1)
            do()
        return r
    monkeypatch.setattr(pot, "run_exiftool", hook)


def keep_date(path: Path, do):
    """do(), then the file gets the date it had before: size and date say
    nothing happened."""
    st = path.stat()
    do()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert (path.stat().st_size, path.stat().st_mtime_ns) == (st.st_size, st.st_mtime_ns)


def flip_in_place(path: Path, at=-5):
    """Another program changes bytes inside the file, same size, same file."""
    d = bytearray(path.read_bytes())
    d[at] ^= 0xFF
    with open(path, "r+b") as f:
        f.write(d)


def flip_by_rename(path: Path, at=-5):
    """Another program saves a new file and renames it over the old one."""
    new = path.with_name(path.name + ".new")
    shutil.copy2(path, new)
    flip_in_place(new, at)
    os.replace(new, path)


@contextlib.contextmanager
def held(path: Path, share=SHARE_ALL, access=GENERIC_READ):
    """The file open in another program. SHARE_ALL = a viewer: everybody may
    read it, nobody can put another file in its place. 0 = nobody may open it."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = ctypes.c_void_p
    k.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                              ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                              ctypes.c_void_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.CreateFileW(str(path), access, share, None, 3, 0, None)
    assert h not in (None, ctypes.c_void_p(-1).value), ctypes.get_last_error()
    closed = []

    def close():
        if not closed:
            closed.append(k.CloseHandle(h))
    try:
        yield close
    finally:
        close()


@contextlib.contextmanager
def refused(folder: Path, rights="(RD)"):
    """Windows refuses this account the given rights on the folder (RD: list it)."""
    user = os.environ["USERNAME"]

    def icacls(*a):
        r = subprocess.run(["icacls", str(folder), *a], capture_output=True, check=False)
        assert r.returncode == 0, r.stdout + r.stderr
    icacls("/deny", f"{user}:{rights}")
    try:
        yield
    finally:
        icacls("/remove:d", user)


def junction(link: Path, target: Path):
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                   check=True, capture_output=True)


def temps_below(root: Path):
    return [p.name for p in Path(root).rglob(f"*{pot.TEMP_MARK}*")]
