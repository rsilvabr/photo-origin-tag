#!/usr/bin/env python3
"""photo-origin-tag: record in each Capture One TIFF export what the photo
came from (RAW, JPEG, 8-bit TIFF or 16-bit TIFF), before jxl-photo turns the
export into a master.

What is written (see SPEC.md):
  * EXIF IFD0 XPComment  "Source: RAW" / "Source: JPEG" / "Source: TIFF 8-bit"
    / "Source: TIFF 16-bit" (Windows Explorer shows it as "Comments"); for a
    JPEG or TIFF original, followed by that original's colour profile name:
    "Source: JPEG, Adobe RGB (1998)", "Source: JPEG, sRGB (EXIF, no ICC)";
  * XMP dc:Relation      jxlphoto-origin:jpeg or jxlphoto-origin:tiff8, only
    where it differs from what jxl-photo's encoder would write by itself
    (tiff16). The encoder inherits a jxlphoto-origin already in its input.

A JPEG export below _EXPORT\\JPG_only (no TIFF of it can be made) gets the
XPComment and nothing else: no XMP, every other JPEG segment byte-identical.
Once it is archived in a JXL, wherever jxl-photo put that, it is refused: tagging
it would make the JPEG differ from what that archive gives back.

The default run is a simulation; --apply writes. A file is only rewritten
through a temporary copy next to it, written by exiftool and checked (image
bytes, ICC profile, every other tag unchanged) before it replaces the original,
and only while the export and its originals are what they were before the run
first read them. Nothing is ever guessed: an export the rules cannot decide is
left alone and listed for review; overrides.csv settles it.
"""

import argparse
import atexit
import contextlib
import csv
import datetime as _dt
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import threading
import time
import traceback
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

# ============================================================================
# SETTINGS (edit here)
# ============================================================================
EXPORT_FOLDER = "_EXPORT"            # exports live below <base>\_EXPORT\...
EXPORT_EXTS = (".tif", ".tiff")
# Folders never entered, at any depth (any case): Windows' own, the recycle
# bin, and Capture One's own folder (its settings and cache, never an export;
# the cache is often a junction to another disk, and the walk follows
# junctions). With them skipped a whole drive (G:\) is a safe root, the same
# scope as a sync that encodes every export on it. On the owner's G: the
# CaptureOne folders were 793 000 of the 1.36 million names the walk listed
# (cold walk 68 s -> 48 s, measured 2026-11-15). And the originals that JXL
# Photo's "Free up space" set aside: each keeps its path there, _EXPORT
# included, but the original it was made from is mostly not beside it.
SKIP_DIRS = ("$RECYCLE.BIN", "System Volume Information", "CaptureOne",
             "jxl-photo set aside")
JPG_ONLY_FOLDER = "JPG_only"         # <base>\_EXPORT\JPG_only: JPEG exports (no TIFF possible)
# Where jxl-photo puts the lossless archives of those (archive_folders): its
# folder of modes 5, 6 and 7, the one of modes 1 and 3, the word that mode 4
# swaps in a folder's name, and the list of the MD5 of each JPEG it packed.
JPG_ARCHIVE_FOLDER = "JXL_jpeg"
JPG_ARCHIVE_SUBFOLDER = "converted_jxl"
JPG_ARCHIVE_WORDS = ("JPEG", "JXL")
CHECKSUMS_FILE = "checksums.md5"
RAW_EXTS = (".nef", ".nrw", ".orf", ".cr2", ".cr3", ".crw", ".arw", ".srf",
            ".sr2", ".dng", ".raf", ".rw2", ".pef", ".srw", ".x3f", ".3fr",
            ".iiq", ".erf", ".kdc", ".dcr", ".mrw", ".mos")
# RAW formats whose export carries a machine-readable RAW signal (XMP-crd or
# ExifIFD:SubjectDistance, taken from the NEF's makernotes): their RAW+JPEG
# pair is decided by it. A JPEG that NX Studio made from the NEF carries the
# XMP-crd too (14 real cases), so the signal only counts while the JPEG beside
# the export does not carry it.
SIGNAL_RAW_EXTS = (".nef", ".nrw")
SIGNAL_TAGS = ["-XMP-crd:all", "-ExifIFD:SubjectDistance"]
# With a question where "no such tag" decides something: was the file read whole?
# Every warning (-a, family 4 numbers them), not only the first (metadata_problem).
WHOLE_TAGS = ["-File:FileType", "-ExifTool:Error", "-ExifTool:Warning"]
WHOLE_ARGS = ["-fast2", "-a", "-G1:4"]
TWICE = "two values"                 # not a tag: the one that _plain_names found twice
# What exiftool must say a readable export is (File:FileType), by extension.
TIFF_FILETYPES = ("TIFF", "BTF")
JPEG_FILETYPES = ("JPEG",)
JPEG_EXTS = (".jpg", ".jpeg")
TIFF_EXTS = (".tif", ".tiff")
HEIF_EXTS = (".heic", ".heif", ".hif")          # an original with no origin of its own:
                                                # it only makes a RAW beside it need a label
ORIGINAL_EXTS = (*RAW_EXTS, *JPEG_EXTS, *TIFF_EXTS, *HEIF_EXTS)
LABEL_RAW = "Blue"                   # C1 colour label: exported from a RAW
LABEL_NOT_RAW = "Green"              # C1 colour label: exported from JPEG/TIFF
# A RAW + JPEG + TIFF trio beside the export with a Blue label counts as RAW
# (--trio-blue-raw turns it on for one run). Off by default: the trio is the
# owner's heuristic (the S5Pro DSCF trios, all Blue), not a fact. Green never
# decides a trio: it cannot tell the JPEG from the TIFF.
TRIO_BLUE_IS_RAW = False
COMMENT_PREFIX = "Source: "
COMMENTS = {
    "raw": COMMENT_PREFIX + "RAW",
    "jpeg": COMMENT_PREFIX + "JPEG",
    "tiff8": COMMENT_PREFIX + "TIFF 8-bit",
    "tiff16": COMMENT_PREFIX + "TIFF 16-bit",
}
# The original's colour profile follows the source type in the comment
# ("Source: JPEG, Adobe RGB (1998)"), for JPEG and TIFF originals only: a RAW
# has no profile of its own (the export's profile is the one C1 chose).
PROFILE_IN_COMMENT = True
PROFILE_SEP = ", "
# No ICC profile in the original: the EXIF colour space tag, when it names one.
PROFILE_EXIF_SRGB = "sRGB (EXIF, no ICC)"            # ColorSpace = 1
PROFILE_EXIF_ADOBE = "Adobe RGB (EXIF, no ICC)"      # ColorSpace = 2, or 65535 + R03
PROFILE_NONE = "no color profile"                    # neither ICC nor EXIF colour space
PROFILE_UNNAMED = "unnamed ICC profile"              # an ICC without a description
PROFILE_MAX_LEN = 120                                # longer descriptions are cut
# jxlphoto-origin value per kind; None = leave it to jxl-photo's encoder,
# which writes tiff16 for a 16-bit TIFF by itself.
ORIGIN_TOKENS = {"raw": None, "tiff16": None, "jpeg": "jpeg", "tiff8": "tiff8"}
ORIGIN_PREFIX = "jxlphoto-origin:"
TOOLKIT_NAMESPACE = "jxlphoto-"
OVERRIDES_FILE = "overrides.csv"     # next to this script unless --overrides
LOG_DIR = "Logs"                     # next to this script; env PHOTO_ORIGIN_TAG_LOG_DIR
EXIFTOOL = "exiftool"                # env PHOTO_ORIGIN_TAG_EXIFTOOL wins over it
EXIFTOOL_TIMEOUT = 600               # seconds, per call
EXIFTOOL_START_TIMEOUT = 120         # seconds for the `exiftool -ver` check every run starts with
READ_BATCH = 200                     # files per planning-time exiftool read
OPEN_AHEAD = 400                     # planning reads: a thread opens (and closes) each
                                     # file up to this many files before exiftool reads
                                     # it; 0 = off. Opening a cold file is what an
                                     # on-access antivirus scans (~19 ms a file on the
                                     # owner's HDD), and exiftool's own work is 5-11 ms
                                     # a file: opened ahead, the two overlap. Cold NEFs
                                     # 36.8 -> 23.4 ms a file, camera JPEGs 25.1 -> 21.6;
                                     # nothing changes when the antivirus already knows
                                     # the file (measured 2026-11-15)
WRITE_WORKERS = 1                    # files written at once (--workers). Measured on
                                     # one HDD, 40 real exports (6.7 GB): 1 worker 66 s,
                                     # 2 workers 74 s; reading 25 files ahead made no
                                     # difference -- the run already moves ~205 MB/s,
                                     # the disk's limit (2026-11-07)
PROGRESS_EVERY = 2                   # seconds between progress updates on a console
PROGRESS_EVERY_LOG = 60              # ... and when the output goes to a file (one line
                                     # each); with --json a program is reading: PROGRESS_EVERY
# --max-rewrites: the most writes that change tags an earlier run wrote (a
# comment whose profile changed, a token an override replaces) before --apply
# refuses to write anything (EXIT_TOO_MANY_REWRITES). None = no limit. New
# exports never count. A scheduled run passes a limit: a changed PROFILE_*
# text or another exiftool would otherwise rewrite hundreds of exports in one
# night, and jxl-photo's sync would rebuild every one of their masters.
MAX_REWRITES = None
# One --apply at a time: a lock in the log folder, held by the running process
# (the OS drops it if the process dies, so nothing goes stale). The file stays;
# it only says who held it last.
LOCK_FILE = "photo_origin_tag.lock"
LOCK_BYTE = 1 << 20                  # the byte locked, past the text (a locked byte cannot be read)
# The temporary copy is <the export's whole name><TEMP_MARK>-<6 hex>x<pid>.tmp,
# next to it: no program takes a .tmp for a photo. Up to v0.8.0 it was
# <stem><TEMP_MARK>-<pid><ext>, which is one more photo to a sync, and with a %
# in the path exiftool's own <that><EXIFTOOL_INPLACE_SUFFIX> beside it: only the
# clean-up still knows those two.
TEMP_MARK = "~origin-tag-tmp"
EXIFTOOL_INPLACE_SUFFIX = "_exiftool_tmp"
# A finished copy that cannot take the export's place (a viewer has it open)
# tries again after these pauses, in seconds: 1.5 s in all.
REPLACE_PAUSES = (0, 0.05, 0.1, 0.2, 0.4, 0.75)
# Tags exiftool may change when it rewrites a TIFF, besides the two we write.
# Anything else differing between the original and the rewritten copy is an
# error and the copy is discarded.
REWRITE_VOLATILE = {
    "XMP-x:XMPToolkit",
    "IFD0:ExifOffset", "IFD0:GPSInfo", "IFD0:XMP", "IFD0:IPTC-NAA",
    "ExifIFD:InteropOffset",
}
# The same on every page, however many the file has: where its data begins.
PAGE_OFFSETS = re.compile(r"IFD\d+:(?:Strip|Tile)Offsets")
# In a JPEG, exiftool reports these as positions in the file, and they move when
# the Exif segment grows. What they point to is checked: the thumbnail is a tag
# of its own, and the images after the scan are in the JPEG fingerprint.
JPEG_POSITION_TAGS = {"ThumbnailOffset", "MPImageStart"}
# A JPEG with no Exif at all gets a new IFD0 when the comment is written, and
# exiftool fills it with these mandatory tags: not a change to the file's data.
JPEG_NEW_EXIF_TAGS = {"IFD0:XResolution", "IFD0:YResolution",
                      "IFD0:ResolutionUnit", "IFD0:YCbCrPositioning"}
# Exit codes (a scheduled task stops at EXIT_USAGE and above).
EXIT_OK = 0
EXIT_FILE_ERRORS = 1                 # some file errored and stayed as it was
EXIT_USAGE = 2                       # bad arguments or configuration, no exiftool,
                                     # another --apply running: nothing ran
EXIT_ABORTED = 3                     # the run was aborted (exception, Ctrl+C)
EXIT_TOO_MANY_REWRITES = 4           # more rewrites than --max-rewrites: nothing written
VERSION = "0.10.1"
# ============================================================================

_KINDS = tuple(COMMENTS)
PROGRAM = "photo-origin-tag"
JSON_FORMAT = 1


def log_dir() -> Path:
    env = os.environ.get("PHOTO_ORIGIN_TAG_LOG_DIR")
    return Path(env) if env else Path(__file__).resolve().parent / LOG_DIR


def exiftool_command() -> str:
    return os.environ.get("PHOTO_ORIGIN_TAG_EXIFTOOL") or EXIFTOOL


def _key(p) -> str:
    """Case-insensitive, separator-normalised key for a Windows path."""
    return os.path.normcase(os.path.normpath(str(p)))


# ---------------------------------------------------------------------------
# What a file was, and whether it still is
# ---------------------------------------------------------------------------
class Look(NamedTuple):
    """What a file is right now. None: this disk (a share) does not say."""
    size: int
    written: int              # ns
    file_id: tuple            # (volume, id): a save by rename changes it
    changed: int              # NTFS's change time: it shows a rewrite in place
                              # whose date was put back, and nobody sets it
    links: int = 1            # names on the disk; more than 1 = hard links
    read_only: bool = False
    is_link: bool = False     # a symbolic link

    def text(self) -> str:
        """For --json: text, because JavaScript rounds numbers this large."""
        fid = "-".join(map(str, self.file_id)) if self.file_id else "-"
        return f"{self.size} {self.written} {fid} {self.changed or '-'}"


def _long_path(p) -> str:
    p = os.path.abspath(p)
    if p.startswith("\\\\?\\"):
        return p
    return "\\\\?\\UNC\\" + p[2:] if p.startswith("\\\\") else "\\\\?\\" + p


_kernel32 = None


def _change_time(path):
    """NTFS's change time, None when it cannot be asked. Python's st_ctime is
    the creation date on Windows. The file is opened for its attributes only:
    that is refused by no other program and reads no data."""
    global _kernel32
    if os.name != "nt":
        return os.stat(path).st_ctime_ns
    import ctypes
    from ctypes import wintypes as w
    if _kernel32 is None:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.restype = w.HANDLE
        k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p,
                                  w.DWORD, w.DWORD, w.HANDLE]
        k.GetFileInformationByHandleEx.argtypes = [w.HANDLE, ctypes.c_int,
                                                   ctypes.c_void_p, w.DWORD]
        k.CloseHandle.argtypes = [w.HANDLE]
        _kernel32 = k
    # FILE_READ_ATTRIBUTES, share everything, OPEN_EXISTING
    h = _kernel32.CreateFileW(_long_path(path), 0x80, 7, None, 3, 0, None)
    if h is None or h == w.HANDLE(-1).value:
        return None
    try:
        info = (ctypes.c_int64 * 5)()    # FILE_BASIC_INFO: created, accessed,
        ok = _kernel32.GetFileInformationByHandleEx(h, 0, info, 40)
        return (info[3] or None) if ok else None      # written, CHANGED, attributes
    finally:
        _kernel32.CloseHandle(h)


def look(path) -> Look:
    """What the file at `path` is now; OSError when it cannot be looked at."""
    is_link = os.path.islink(path)
    st = os.stat(path)
    attributes = getattr(st, "st_file_attributes", None)
    read_only = (bool(attributes & stat.FILE_ATTRIBUTE_READONLY)
                 if attributes is not None else not st.st_mode & stat.S_IWUSR)
    return Look(st.st_size, st.st_mtime_ns,
                (st.st_dev, st.st_ino) if st.st_ino else None,
                _change_time(path), st.st_nlink or 1, read_only, is_link)


def same_file(before: Look, now: Look) -> bool:
    """The file is what it was. A number the first look did not get is not
    compared; one that was there and is not now is a difference."""
    return all(b is None or b == n for b, n in zip(before[:4], now[:4]))


class Stop(Exception):
    """This export is not written, and why: a fixed word (Item.code) and the
    sentence for the report."""

    def __init__(self, code, why):
        super().__init__(why)
        self.code = code


# ---------------------------------------------------------------------------
# exiftool
# ---------------------------------------------------------------------------
_ARG_PREFIX = ["-charset", "filename=utf8", "-api", "WindowsLongPath=1"]


def _check_args(args):
    for a in args:
        if "\n" in str(a) or "\r" in str(a):
            raise ValueError(f"newline in exiftool argument: {a!r}")


_job = None


def _end_with_us(p):
    """Windows ends the process `p` when this program is gone, however it went (a
    kill, a closed console): an exiftool with -stay_open would wait for ever. It
    only ever writes temporary copies. Where there is no job object, as before."""
    global _job
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes as w
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    if _job is None:                      # its handle is ours alone and never closed
        _job = k.CreateJobObjectW(None, None) or 0
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION: LimitFlags, after two 64-bit times
        limits = (w.DWORD * (36 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28))()
        limits[4] = 0x2000                # KILL_ON_JOB_CLOSE
        k.SetInformationJobObject(_job, 9, limits, ctypes.sizeof(limits))
    k.AssignProcessToJobObject(_job, int(p._handle))


class ExifToolProcess:
    """One `exiftool -stay_open True -@ -` kept for the whole run. Each command
    is sent on stdin as UTF-8 argument lines (the same argfile semantics as
    `-@ file`: Japanese, [ ], %, long paths) and ends with -executeN; stdout is
    read up to {readyN} and stderr up to the -echo4 marker. exiftool gives no
    per-command exit code in this mode: an 'Error' line on stderr counts as 1."""

    def __init__(self):
        import queue
        import threading
        self._q = queue
        self.p = subprocess.Popen([exiftool_command(), "-stay_open", "True", "-@", "-"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
        with contextlib.suppress(Exception):
            _end_with_us(self.p)
        self.n = 0
        self.out_q, self.err_q = queue.Queue(), queue.Queue()
        for stream, q in ((self.p.stdout, self.out_q), (self.p.stderr, self.err_q)):
            threading.Thread(target=self._pump, args=(stream, q), daemon=True).start()

    @staticmethod
    def _pump(stream, q):
        for line in iter(stream.readline, b""):
            q.put(line)
        q.put(None)                       # the process ended

    def _collect(self, q, marker, deadline):
        lines = []
        while True:
            left = deadline - time.time()
            if left <= 0:
                raise TimeoutError("exiftool did not answer in time")
            try:
                line = q.get(timeout=left)
            except self._q.Empty:
                continue
            if line is None:
                raise OSError("exiftool stopped")
            text = line.decode("utf-8", "replace")
            if text.strip() == marker:
                return "".join(lines)
            lines.append(text)

    def run(self, args, timeout=EXIFTOOL_TIMEOUT):
        _check_args(args)
        self.n += 1
        n = self.n
        payload = [*_ARG_PREFIX, *[str(a) for a in args],
                   "-echo4", f"{{done{n}}}", f"-execute{n}"]
        self.p.stdin.write(("\n".join(payload) + "\n").encode("utf-8"))
        self.p.stdin.flush()
        deadline = time.time() + timeout
        out = self._collect(self.out_q, f"{{ready{n}}}", deadline)
        err = self._collect(self.err_q, f"{{done{n}}}", deadline)
        rc = 1 if any(ln.startswith("Error") for ln in err.splitlines()) else 0
        return rc, out, err

    def close(self):
        try:
            self.p.stdin.write(b"-stay_open\nFalse\n")
            self.p.stdin.flush()
            self.p.wait(timeout=30)
        except Exception:  # noqa: BLE001
            self.p.kill()


_tls = threading.local()


def _thread_exiftool():
    """This thread's persistent exiftool, started on first use."""
    et = getattr(_tls, "et", None)
    if et is None or et.p.poll() is not None:
        et = ExifToolProcess()
        _tls.et = et
        _ALL_PROCS.append(et)
    return et


_ALL_PROCS = []


def close_exiftools():
    while _ALL_PROCS:
        _ALL_PROCS.pop().close()


# a -stay_open exiftool does not leave when its stdin closes: without this a
# run that ends any other way than main()'s finally leaves it behind
atexit.register(close_exiftools)


def run_exiftool(args, timeout=EXIFTOOL_TIMEOUT):
    """Run one exiftool command. Returns (returncode, stdout, stderr).
    The command goes to this thread's persistent process (a new one per call
    cost ~0.3 s, 3x per file); a process that times out or dies is killed and
    the call raises (the caller reports that file as an error, the next call
    starts a fresh process). So does Ctrl+C: an exiftool that went on writing
    would hold the temporary copy that has to go."""
    et = _thread_exiftool()
    try:
        return et.run(args, timeout)
    except BaseException:
        _tls.et = None
        et.p.kill()
        try:
            et.p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass                          # and the stop goes on all the same
        raise


def exiftool_version() -> str:
    """exiftool's version; UsageError when it cannot be run. Without this check
    a missing or broken exiftool reads as every export being unreadable: exit
    1, and a scheduled task would go on to make masters from untagged exports."""
    try:
        rc, so, se = run_exiftool(["-ver"], timeout=EXIFTOOL_START_TIMEOUT)
    except Exception as e:  # noqa: BLE001 - not found, died, timed out: all the same here
        raise UsageError(f"exiftool cannot be run ({exiftool_command()}): "
                         f"{type(e).__name__}: {e}") from None
    ver = so.strip()
    if rc != 0 or not re.fullmatch(r"\d+(?:\.\d+)+", ver):
        raise UsageError(f"exiftool did not answer with its version ({exiftool_command()}): "
                         f"{(se or so).strip()[:200] or 'no output'}")
    return ver


# ---------------------------------------------------------------------------
# One --apply at a time
# ---------------------------------------------------------------------------
def _lock_byte(fd):
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, LOCK_BYTE, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)       # OSError when someone holds it
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_byte(fd):
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, LOCK_BYTE, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)


def acquire_run_lock():
    """Take the run lock (LOCK_FILE in the log folder) or raise UsageError when
    another process holds it. Returns what release_run_lock needs."""
    path = log_dir() / LOCK_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o666)
    except OSError as e:
        raise UsageError(f"cannot open the run lock {path}: {e}") from None
    try:
        _lock_byte(fd)
    except OSError:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            holder = os.read(fd, 400).decode("utf-8", "replace").strip()
        except OSError:
            holder = ""
        os.close(fd)
        raise UsageError(
            f"another photo-origin-tag --apply is running ({holder or path}): two "
            f"at once compete for the disk and remove each other's temporary "
            f"files. Nothing was done.") from None
    try:
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, f"PID {os.getpid()}, since {_dt.datetime.now():%Y-%m-%d %H:%M:%S}"
                     .encode("utf-8"))
    except OSError:
        pass                                      # only the message would miss it
    return fd


def release_run_lock(fd):
    try:
        _unlock_byte(fd)
    except OSError:
        pass
    os.close(fd)


def _read_chunk(chunk, tags, extra):
    """{key(path): entry} for one exiftool call; raises when the process timed
    out or died, or its answer is not JSON."""
    so = run_exiftool(["-j", "-G1", "-n", *extra, *tags, *[str(p) for p in chunk]])[1]
    data = json.loads(so) if so.strip() else []
    return {_key(e.get("SourceFile", "")): _plain_names(e) for e in data}


_COPY = re.compile(r"(?P<group>.+):Copy\d+(?P<tag>:.+)")


def _plain_names(entry: dict) -> dict:
    """An entry asked with WHOLE_ARGS, each tag under the name it has without
    them. A tag that is on two pages counts as "copies" over the whole file,
    also when only one page was asked for: the comment of page 1 arrives as
    IFD0:Copy1:XPComment. Two different values under one name are noted for
    metadata_problem. Warnings keep their numbers: each is another one."""
    for k in list(entry):
        m = _COPY.fullmatch(k)
        if m and m["group"] != "ExifTool":
            plain = m["group"] + m["tag"]
            if entry.setdefault(plain, entry[k]) != entry[k] and m["group"] != "XMP-crd":
                entry[TWICE] = plain
    return entry


def _open_and_close(path):
    """Open a file for reading and close it, reading nothing: an on-access
    antivirus scans it now, and its file record reaches the cache."""
    with open(path, "rb", buffering=0):
        pass


class _OpenAhead:
    """Open (and close) `paths` in order, in a thread of its own, at most
    `lead` files past the last one exiftool has answered, so that what a cold
    open costs (an antivirus scan, the file record) is paid while exiftool
    parses the files before it. It reads no data and changes no answer: a file
    it cannot open is left to exiftool, which reports it as before."""

    def __init__(self, paths, lead):
        self._paths, self._lead = paths, lead
        self._done, self._stop = 0, False
        self._cv = threading.Condition()
        self._thread = threading.Thread(target=self._run, name="open-ahead", daemon=True)
        self._thread.start()

    def _run(self):
        for i, path in enumerate(self._paths):
            with self._cv:
                while not self._stop and i >= self._done + self._lead:
                    self._cv.wait()
                if self._stop:
                    return
            try:
                _open_and_close(path)
            except Exception:  # noqa: BLE001 - exiftool meets the same file and says why
                pass

    def answered(self, n):
        """exiftool has answered the first n paths."""
        with self._cv:
            self._done = n
            self._cv.notify_all()

    def close(self):
        with self._cv:
            self._stop = True
            self._cv.notify_all()
        self._thread.join()


def read_tags(paths, tags, extra=(), progress=None):
    """{key(path): entry} for every path exiftool answered; a path missing
    from the result could not be read (the caller decides what that means).
    A batch that fails as a whole (timeout, exiftool died, an answer that is
    not JSON) is read again file by file, so one bad file only costs itself.
    The files are opened ahead of exiftool (OPEN_AHEAD) by a thread that
    stops when the read ends, however it ends."""
    out = {}
    paths = list(paths)
    ahead = _OpenAhead(paths, OPEN_AHEAD) if OPEN_AHEAD > 0 and len(paths) > 1 else None
    try:
        for i in range(0, len(paths), READ_BATCH):
            chunk = paths[i:i + READ_BATCH]
            try:
                out.update(_read_chunk(chunk, tags, extra))
            except (TimeoutError, OSError, ValueError):   # ValueError: bad JSON, newline
                if len(chunk) > 1:
                    for p in chunk:
                        try:
                            out.update(_read_chunk([p], tags, extra))
                        except (TimeoutError, OSError, ValueError):
                            pass
            if ahead is not None:
                ahead.answered(i + len(chunk))
            if progress:
                progress(min(i + READ_BATCH, len(paths)), len(paths))
    finally:
        if ahead is not None:
            ahead.close()
    return out


def _as_list(v):
    if v is None:
        return []
    return [str(x) for x in (v if isinstance(v, list) else [v])]


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------
def export_base(path: Path):
    """The folder holding the originals for an export below <base>\\_EXPORT,
    or None when the path has no EXPORT_FOLDER segment."""
    parts = path.parts
    idx = [i for i, s in enumerate(parts[:-1])
           if s.casefold() == EXPORT_FOLDER.casefold()]
    if not idx:
        return None
    return Path(*parts[:idx[-1]])


def _below_export(path: Path):
    """The folder names between the last EXPORT_FOLDER and the file, or None."""
    parts = path.parts
    idx = [i for i, s in enumerate(parts[:-1])
           if s.casefold() == EXPORT_FOLDER.casefold()]
    return list(parts[idx[-1] + 1:-1]) if idx else None


def is_jpg_only_export(path: Path) -> bool:
    """A JPEG directly in, or in a subfolder of, <base>\\_EXPORT\\JPG_only."""
    below = _below_export(path)
    return (path.suffix.lower() in JPEG_EXTS and bool(below)
            and below[0].casefold() == JPG_ONLY_FOLDER.casefold())


def _walk(root: Path, problems=None):
    """(folder, sorted file names) for every folder below root, in a stable
    order, never entering SKIP_DIRS. What Windows refuses to list, and a folder
    whose name ends in a dot or a space (Windows opens the one without it), is
    not entered and is added to the list `problems` as (folder, why, whether
    Windows refused it by its rights: a disk that is away or fails is not that)."""
    skip = {s.casefold() for s in SKIP_DIRS}
    if problems is None:
        problems = []

    def refused(e):
        if getattr(e, "winerror", None) == 1921:  # a junction to a folder above it,
            return                                # 63 times round: all found already
        problems.append((e.filename or str(root), e.strerror or str(e),
                         getattr(e, "winerror", None) == 5))
    for dp, dns, fns in os.walk(root, onerror=refused):
        enter = []
        for d in sorted(dns):
            if d.casefold() in skip:
                continue
            if d[-1] in ". ":
                why = ("its name ends in a dot or a space, and Windows would open "
                       "the folder without it")
                problems.append((os.path.join(dp, d), why, False))
                continue
            enter.append(d)
        dns[:] = enter
        yield Path(dp), sorted(fns)


_TEMP_NAME = re.compile(r"(?P<name>.+)" + re.escape(TEMP_MARK) + r"-[0-9a-f]{6}x\d+\.tmp")
_OLD_TEMP_NAME = re.compile(r"(?P<stem>.+)" + re.escape(TEMP_MARK) + r"-\d+(?P<ext>\.[^.]+?)"
                            r"(?:" + re.escape(EXIFTOOL_INPLACE_SUFFIX) + r")?")


def temp_owner(fn: str, below):
    """The name of the export that the temporary file fn was a copy of, or None
    when fn, whole, is not a name this program gives (`below` as in
    _is_export_name). A photo can carry the mark too: a name that is only
    almost right stays."""
    if TEMP_MARK not in fn:
        return None
    m = _TEMP_NAME.fullmatch(fn)
    if m:
        owner = m["name"]
    else:
        m = _OLD_TEMP_NAME.fullmatch(fn)
        owner = m["stem"] + m["ext"] if m else ""
    return owner if _is_export_name(owner, below) else None


def _find_temps(folder: Path, names, below):
    """The temporary copies in `folder` that a killed run left: regular files,
    each beside the export it was made from."""
    out = []
    for fn in names:
        owner = temp_owner(fn, below)
        try:
            if owner and stat.S_ISREG(os.lstat(folder / fn).st_mode) \
                    and stat.S_ISREG(os.stat(folder / owner).st_mode):
                out.append(folder / fn)
        except OSError:
            pass                                  # cannot be looked at: it stays
    return out


def remove_temps(temps):
    """Delete the temporary copies a killed run left (_find_temps); returns the
    ones that could not be. None is the only copy of anything: an export leaves
    its name only by the rename that puts the finished copy there."""
    left = []
    for t in temps:
        try:
            os.unlink(t)
            print(f"  removed a temporary file left by an interrupted run: {t}")
        except OSError:
            left.append(t)
    return left


# What tiff-workflow writes before it is a photo, both named *.tif: <name>.<8 hex>_<12 hex>.tif
# beside the photo, <8 hex>_<12 hex>_<name>.tif where it stages. A run that was killed leaves one.
# As its own is_leftover_name has it: an id of digits only is a date, and that file a photo.
_UNFINISHED = (re.compile(r"\.([0-9a-f]{8})_([0-9a-f]{12})\.tiff?$", re.IGNORECASE),
               re.compile(r"^([0-9a-f]{8})_([0-9a-f]{12})_.+\.tiff?$", re.IGNORECASE))


def _is_unfinished(fn: str) -> bool:
    found = [m for m in (_UNFINISHED[0].search(fn), _UNFINISHED[1].match(fn)) if m]
    return any(not (m[1] + m[2]).isdigit() for m in found)


def _is_export_name(fn: str, below) -> bool:
    """A file named fn, in a folder whose names below the last EXPORT_FOLDER
    are `below` (None: no EXPORT_FOLDER above it), is an export to tag."""
    if below is None or TEMP_MARK in fn or _is_unfinished(fn):
        return False
    ext = os.path.splitext(fn)[1].lower()
    return ext in EXPORT_EXTS or (ext in JPEG_EXTS and bool(below)
                                  and below[0].casefold() == JPG_ONLY_FOLDER.casefold())


def find_exports(roots, temps=None, problems=None):
    """Every export below the roots. A whole drive is millions of files: the
    names are filtered before any Path is made. The temporary copies a killed
    run left are added to the list `temps`, the folders that could not be
    looked into to `problems` (_walk)."""
    found, seen = [], set()

    def add(p):
        if _key(p) not in seen:
            seen.add(_key(p))
            found.append(p)
    for root in roots:
        root = Path(root)
        if os.path.isfile(root):
            try:
                name = listed_name(root, os.listdir(root.parent))
            except OSError as e:
                raise UsageError(f"its folder cannot be listed ({e}): {root}") from None
            if name is None:
                raise UsageError(f"its folder lists this file under another name: {root}")
            root = root.with_name(name)
            if _is_export_name(root.name, _below_export(root)):
                add(root)
            continue
        for folder, names in _walk(root, problems):
            below = _below_export(folder / "_")      # the same for every file in it
            if below is None:
                continue
            for fn in names:
                if _is_export_name(fn, below):
                    add(folder / fn)
            if temps is not None:
                temps.extend(_find_temps(folder, names, below))
    return found


def drop_repeats(exports, looks):
    """(exports, groups). An export found again on another path (a junction, a
    circle of them) counts once, under the first name, when its originals'
    folder is the same one too. When it is another (the _EXPORT itself is the
    junction) the names stay and are a group: each has originals of its own.
    Hard links are two names on purpose, and links are not files: they stay. A
    volume number does not tell two disks apart (a cloned one carries the
    same), so the path Windows gives has to be the same as well."""
    def real(p):
        return _key(os.path.realpath(p))
    by_id, drop, groups = {}, set(), []
    for x in exports:
        lk = looks.get(x)
        if lk is not None and lk.file_id and not lk.is_link:
            by_id.setdefault(lk.file_id, []).append(x)
    for same_id in by_id.values():
        by_path = {}
        for x in same_id if len(same_id) > 1 else ():
            by_path.setdefault(real(x), []).append(x)
        for names in by_path.values():
            first = {}
            for x in names:
                first.setdefault(real(export_base(x)), x)
            if looks[names[0]].links == 1:
                drop.update(x for x in names if x not in first.values())
            if len(first) > 1:
                groups.append([x for x in names if x not in drop])
    return [x for x in exports if x not in drop], groups


def listed_name(path: Path, names):
    """The file's name as its folder lists it (`names`), None when it does not:
    Windows opens a file by another letter case or its short name too, and the
    rename at the end would give it that name."""
    if path.name in names:
        return path.name
    same = [n for n in names if n.lower() == path.name.lower()]
    return same[0] if len(same) == 1 else None


_sib_cache = {}


def list_originals(base: Path):
    """{stem.lower(): {ext.lower(): (file name, size, date in ns)}} of the files
    directly in base, from one listing of the folder. OSError when it cannot be
    listed, or not to its end: half a list decides nothing."""
    d = {}
    with os.scandir(base) as entries:
        for e in entries:
            if e.is_file():
                st, ext = os.path.splitext(e.name)
                s = e.stat()
                d.setdefault(st.lower(), {})[ext.lower()] = (e.name, s.st_size, s.st_mtime_ns)
    return d


def siblings(base: Path):
    """list_originals(base), listed once a run; None when it cannot be."""
    k = _key(base)
    if k not in _sib_cache:
        try:
            _sib_cache[k] = list_originals(base)
        except OSError:
            _sib_cache[k] = None
    return _sib_cache[k]


def originals_of(export: Path, sibs: dict):
    """({ext: file name}, beside) of the files beside `export` that carry the
    longest name its own begins with. `beside` is what the decision rests on:
    (name, size, date) of each one that is an original."""
    group = sibs.get(match_original(export.stem, sibs), {})
    return ({e: g[0] for e, g in group.items()},
            tuple(sorted(g for e, g in group.items() if e in ORIGINAL_EXTS)))


def beside_text(beside) -> str:
    """For --json: "name/size/date|..." (no file name holds a / or a |)."""
    return "|".join("/".join(map(str, g)) for g in beside)


def match_original(export_stem: str, sibs: dict):
    """The sibling stem that is the LONGEST prefix of the export's stem
    (equal, or followed by '_'), or None."""
    s = export_stem.lower()
    cands = [k for k in sibs if s == k or s.startswith(k + "_")]
    return max(cands, key=len) if cands else None


# ---------------------------------------------------------------------------
# Overrides
# ---------------------------------------------------------------------------
@dataclass
class Override:
    path: str
    origin: str
    note: str
    line: int
    used: int = 0


class UsageError(Exception):
    """Bad arguments or configuration: the run does not start (EXIT_USAGE)."""


def load_overrides(path: Path):
    """overrides.csv: path,origin,note (UTF-8, header row). A path names a
    file or a folder; the most specific match wins. The same path twice is
    fine with the same origin (the first line stays) and an error otherwise."""
    out, seen = [], {}
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            rd = csv.DictReader(f)
            names = rd.fieldnames or []
            missing = {"path", "origin"} - set(names)
            if missing:
                hint = ("; the separator must be a comma"
                        if any(";" in (h or "") for h in names) else "")
                raise UsageError(f"{path}: missing column(s) {sorted(missing)}{hint}")
            for n, row in enumerate(rd, start=2):
                p = (row.get("path") or "").strip()
                o = (row.get("origin") or "").strip().lower()
                if not p or p.startswith("#"):
                    continue
                if o not in _KINDS:
                    raise UsageError(f"{path}:{n}: origin {o!r} is not one of "
                                     f"{', '.join(_KINDS)}")
                k = _key(p)
                if k in seen:
                    first = seen[k]
                    if first.origin != o:
                        raise UsageError(
                            f"{path}: line {first.line} says {first.origin} and line "
                            f"{n} says {o} for the same path: {p}")
                    continue                      # same origin twice: the first stays
                seen[k] = Override(k, o, (row.get("note") or "").strip(), n)
                out.append(seen[k])
    except FileNotFoundError:
        return []                         # one that cannot be looked at is not "none"
    except UnicodeDecodeError:
        raise UsageError(f'{path}: not UTF-8 (save it as "CSV UTF-8")') from None
    except csv.Error as e:
        raise UsageError(f"{path}: not a readable CSV ({e})") from None
    except OSError as e:                          # a folder, locked, no permission
        raise UsageError(f"{path}: cannot be read ({e})") from None
    return out


def is_there(path):
    """True, False, or None: it cannot be looked at. os.path.exists says False
    for the last one, and Path.exists too from Python 3.14 on."""
    try:
        os.stat(path)
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return None


def check_overrides(overrides, source):
    """A line that points nowhere (the disk has another letter now, a folder was
    renamed, a share is away) corrects nothing, and the rules would decide what
    it is there to settle: UsageError. Only the file or folder itself may be
    gone, as long as the folder it was in is there."""
    bad = []
    for ov in overrides:
        there = is_there(ov.path) if os.path.isabs(ov.path) else None
        if not there and not (there is False
                              and is_there(os.path.dirname(ov.path.rstrip("\\/")))):
            bad.append(f"  line {ov.line}: {ov.path}")
    if bad:
        raise UsageError(f"{source}: the path of {len(bad)} line(s) is not there, nor is "
                         f"its folder, or it cannot be looked at. Change it or put # "
                         f"before it:\n" + "\n".join(bad))


def find_override(path: Path, overrides):
    k = _key(path)
    best = None
    for ov in overrides:
        if k == ov.path or k.startswith(ov.path.rstrip("\\/") + os.sep):
            if best is None or len(ov.path) > len(best.path):
                best = ov
    return best


# ---------------------------------------------------------------------------
# Classification (pure: no I/O)
# ---------------------------------------------------------------------------
@dataclass
class Decision:
    kind: str = None          # raw / jpeg / tiff8 / tiff16, None = undecided
    by: str = ""              # how it was decided
    review: str = ""          # why it needs a human, when kind is None
    original: str = ""        # the original's file name(s)
    code: str = ""            # the review in one fixed word


def _depth_kind(bits):
    b = str(bits or "").split()
    if b and b[0] == "16":
        return "tiff16"
    if b and b[0] == "8":
        return "tiff8"
    return None


def _depth_review(bits) -> str:
    """Why an original TIFF's depth decides nothing: not read, or not 8/16."""
    b = " ".join(str(bits or "").split())
    if not b:
        return "cannot read the original TIFF's bit depth"
    return f"the original TIFF is neither 8- nor 16-bit ({b} bits per sample)"


def has_signal(meta: dict) -> bool:
    """The machine-readable RAW signal in an exiftool entry (-G1 keys)."""
    return (any(k.startswith("XMP-crd:") for k in meta)
            or "ExifIFD:SubjectDistance" in meta)


def classify(exts: dict, meta: dict, tiff_bits=None, override=None,
             jpeg_has_signal=False, trio_blue_raw=TRIO_BLUE_IS_RAW) -> Decision:
    """Decide one export.

    exts:            {ext: filename} of the original(s) beside the export (the
                     longest-prefix sibling), {} when none was found.
    meta:            the export's exiftool entry (-G1 keys).
    tiff_bits:       BitsPerSample of the original TIFF, when there is one.
    override:        an Override, which wins over everything.
    jpeg_has_signal: asked when the export carries the RAW signal and a JPEG is
                     beside it. True: that JPEG carries it too (NX Studio copies
                     it, phones write it), so in a NEF+JPEG pair it proves
                     nothing and only the label decides. None: the JPEG could
                     not be read, which is not "it does not carry it".
    trio_blue_raw:   a RAW+JPEG+TIFF trio with a Blue label counts as RAW
                     (TRIO_BLUE_IS_RAW, --trio-blue-raw)."""
    # sidecars (.xmp, ...) beside the original are not originals
    others = sorted(exts.values())
    exts = {e: n for e, n in exts.items()
            if e in ORIGINAL_EXTS}
    names = "+".join(sorted(exts.values()))
    if override is not None:
        return Decision(override.origin, f"override (line {override.line})",
                        original=names)
    label = str(meta.get("XMP-xmp:Label", "") or "")
    raw = sorted(e for e in exts if e in RAW_EXTS)
    jpg = [e for e in exts if e in JPEG_EXTS]
    tif = sorted(e for e in exts if e in TIFF_EXTS)
    heif = [e for e in exts if e in HEIF_EXTS]
    signal = has_signal(meta)

    def review(code, why):
        return Decision(None, "", why, names, code)

    if not exts:
        if others:
            return review("no_original", f"no original found beside the export (only "
                          f"{', '.join(others)}, not a RAW/JPEG/TIFF)")
        return review("no_original", "no original found beside the export")
    if heif:
        if raw and not jpg and not tif:
            if label == LABEL_RAW:
                return Decision("raw", "RAW+HEIF pair, label Blue", original=names)
            return review("needs_label", f"RAW+HEIF pair without a Blue label ({label or 'none'})")
        return review("mix", f"a HEIF beside the export, which no rule covers: {names}")
    if raw and jpg and not tif:
        if all(e in SIGNAL_RAW_EXTS for e in raw):
            if label == LABEL_RAW and not signal:
                return review("label_contradicts",
                              "label Blue but no RAW signal in a NEF+JPEG pair")
            if signal and jpeg_has_signal is None and label != LABEL_RAW:
                return review("jpeg_unreadable", "the JPEG beside could not be read, and "
                              "without it the export's RAW signal is no proof: needs a "
                              "Blue label or a JPEG that can be read")
            if signal and jpeg_has_signal:
                # the signal is no proof: the JPEG beside has it too
                if label == LABEL_NOT_RAW:
                    return Decision("jpeg", "NEF+JPEG pair, the JPEG carries the "
                                    "signal too, label Green", original=names)
                return review("needs_label", "RAW signal, but the JPEG beside carries it too "
                              "(NX Studio?): needs a Blue or Green label")
            if label == LABEL_NOT_RAW and signal:
                return review("label_contradicts",
                              "label Green but the export carries a RAW signal")
            if not signal and label != LABEL_NOT_RAW:
                # a missing signal proves nothing (Capture One's WEB recipe
                # drops it): only a Green label makes it a JPEG
                return review("needs_label",
                              "NEF+JPEG pair without a RAW signal or a Green label")
            return Decision("raw" if signal else "jpeg",
                            "NEF+JPEG pair, RAW signal" if signal
                            else "NEF+JPEG pair, no RAW signal, label Green",
                            original=names)
        if label == LABEL_RAW:
            return Decision("raw", "RAW+JPEG pair, label Blue", original=names)
        if label == LABEL_NOT_RAW:
            return Decision("jpeg", "RAW+JPEG pair, label Green", original=names)
        return review("needs_label",
                      f"RAW+JPEG pair without a Blue/Green label ({label or 'none'})")
    if raw and tif and not jpg:
        if label == LABEL_RAW:
            return Decision("raw", "RAW+TIFF pair, label Blue", original=names)
        if label == LABEL_NOT_RAW:
            k = _depth_kind(tiff_bits)
            if k is None:
                return review("depth", _depth_review(tiff_bits))
            return Decision(k, "RAW+TIFF pair, label Green, TIFF depth",
                            original=names)
        return review("needs_label",
                      f"RAW+TIFF pair without a Blue/Green label ({label or 'none'})")
    if raw and not jpg and not tif:
        if label == LABEL_NOT_RAW:
            return review("label_contradicts", "label Green but only a RAW beside the export")
        return Decision("raw", "only a RAW beside", original=names)
    if jpg and not raw and not tif:
        if label == LABEL_RAW:
            return review("label_contradicts", "label Blue but only a JPEG beside the export")
        if signal and jpeg_has_signal is None:
            return review("jpeg_unreadable", "the export carries a RAW signal, and the JPEG "
                          "beside it could not be read to see whether it comes from there")
        if signal and not jpeg_has_signal:
            return review("trace_unclear", "the export carries a RAW signal that the JPEG "
                          "beside does not: was it made from a RAW that is not here any more?")
        return Decision("jpeg", "only a JPEG beside", original=names)
    if tif and not raw and not jpg:
        k = _depth_kind(tiff_bits)
        if k is None:
            return review("depth", _depth_review(tiff_bits))
        if label == LABEL_RAW and k == "tiff8":
            return review("label_contradicts", "label Blue but the original is an 8-bit TIFF")
        return Decision(k, "only a TIFF beside, TIFF depth", original=names)
    if raw and jpg and tif and trio_blue_raw:
        if label != LABEL_RAW:
            return review("needs_label", "RAW+JPEG+TIFF beside the export: only a Blue "
                          "label decides (Green cannot tell JPEG from TIFF)")
        if all(e in SIGNAL_RAW_EXTS for e in raw) and not signal:
            return review("label_contradicts",
                          "label Blue but no RAW signal in a NEF+JPEG+TIFF trio")
        return Decision("raw", "RAW+JPEG+TIFF trio, label Blue", original=names)
    return review("mix", f"unexpected originals beside the export: {names}")


# ---------------------------------------------------------------------------
# The original's colour profile (pure: no I/O)
# ---------------------------------------------------------------------------
PROFILE_TAGS = ["-ICC_Profile", "-ICC_Profile:ProfileDescription",
                "-ExifIFD:ColorSpace", "-InteropIFD:InteropIndex",
                "-File:FileType", "-ExifTool:Warning", "-ExifTool:Error"]


def source_file(kind, exts: dict):
    """The original file name whose profile the comment names: the JPEG for
    'jpeg', the TIFF for 'tiff8'/'tiff16', None for 'raw' or when no such
    original is beside the export (an override may name a kind that is)."""
    if kind == "jpeg":
        pick = sorted(e for e in exts if e in JPEG_EXTS)
    elif kind in ("tiff8", "tiff16"):
        pick = sorted(e for e in exts if e in TIFF_EXTS)
    else:
        return None
    return exts[pick[0]] if pick else None


def _clean_text(s: str) -> str:
    s = "".join(ch if ch.isprintable() else " " for ch in str(s))
    s = " ".join(s.split())
    if len(s) > PROFILE_MAX_LEN:
        s = s[:PROFILE_MAX_LEN - 3].rstrip() + "..."
    return s


def profile_label(entry):
    """The colour profile name of an original from its exiftool entry (-G1
    -n, PROFILE_TAGS), or None when the original could not be read. The ICC
    profile wins (it is what an application uses); without one, the EXIF
    colour space tag. "No profile" is only said of a file exiftool read
    cleanly: finding nothing in a file it could not parse (wrong type, a
    format error, a truncated file) is None, never a guess."""
    if entry is None:
        return None
    if "ICC_Profile:ICC_Profile" in entry:
        return _clean_text(entry.get("ICC_Profile:ProfileDescription") or "") \
            or PROFILE_UNNAMED
    cs = str(entry.get("ExifIFD:ColorSpace", "")).strip()
    interop = str(entry.get("InteropIFD:InteropIndex", "")).strip().upper()
    if cs == "1":
        return PROFILE_EXIF_SRGB
    if cs == "2" or (cs == "65535" and interop == "R03"):
        return PROFILE_EXIF_ADOBE
    return PROFILE_NONE if not profile_problem(entry) else None


def profile_problem(entry) -> str:
    """Why exiftool's reading of an original cannot say "no profile", or ""
    when it read the file cleanly. Even a [minor] warning counts (decided
    08/11: "no profile" only of a file read cleanly); the report says which."""
    if entry is None:
        return "original unreadable"
    if entry.get("ExifTool:Error"):
        return f"original unreadable ({_clean_text(entry['ExifTool:Error'])[:80]})"
    ftype = str(entry.get("File:FileType", ""))
    if ftype.upper() not in (*JPEG_FILETYPES, *TIFF_FILETYPES):
        return f"original unreadable (File:FileType {ftype or 'missing'})"
    if entry.get("ExifTool:Warning"):
        return f"original read with a warning ({_clean_text(entry['ExifTool:Warning'])[:80]})"
    return ""


def comment_for(kind, profile=None) -> str:
    c = COMMENTS[kind]
    if PROFILE_IN_COMMENT and profile and kind != "raw":
        c += PROFILE_SEP + profile
    return c


def comment_kind(text: str):
    """The kind a comment this script wrote names ('jpeg', ...), or None."""
    for k, c in COMMENTS.items():
        if text == c or text.startswith(c + PROFILE_SEP):
            return k
    return None


# ---------------------------------------------------------------------------
# Planning: what to write
# ---------------------------------------------------------------------------
@dataclass
class Item:
    path: Path
    decision: Decision = field(default_factory=Decision)
    label: str = ""
    model: str = ""
    action: str = ""          # write / ok / review / refuse / skip / error
    reason: str = ""
    relation_add: str = None  # token to add
    relation_remove: list = field(default_factory=list)
    comment: str = None       # XPComment to write
    profile: str = None       # the original's colour profile, None = not read
    rewrite: bool = False     # the write changes tags an earlier run wrote (--max-rewrites)
    code: str = ""            # the reason in one word that never changes (the
                              # sentences may): README, "From another program"
    seen: Look = None         # the export before this run first read it
    beside: tuple = None      # its originals before this run read them
    temp: str = None          # its temporary copy, while there may be one
    big: bool = False         # a BigTIFF


# ---------------------------------------------------------------------------
# Is a JPG_only JPEG packed already?
# ---------------------------------------------------------------------------
def _name(s: str) -> str:
    """A file name to compare: any letter case, accents in one piece or two."""
    return unicodedata.normalize("NFC", s).casefold()


def archive_folders(folder: Path) -> list:
    """Every folder where jxl-photo puts the JXL of a JPEG that is in `folder`,
    by its modes (its docs/modes.md)."""
    old, new = JPG_ARCHIVE_WORDS
    swapped = re.sub(rf"(?i)(?<![^_\- ]){re.escape(old)}(?![^_\- ])", new, folder.name, count=1)
    if swapped == folder.name:
        swapped += "_" + new
    out = [folder, *folder.parents,                        # 0 and 8; 2: the folder it was given
           folder / JPG_ARCHIVE_SUBFOLDER,                 # 1 and 3
           folder.parent / swapped,                        # 4
           folder.parent / JPG_ARCHIVE_FOLDER]             # 5
    # 6 and 7: below a folder that is named like the export folder (jxl-photo
    # takes Lightroom_Export too), without the first folder under it. Flat, or
    # half flat, when a list of jobs names JPG_only's subfolders one by one
    marker = EXPORT_FOLDER.strip("_").casefold()
    for i, part in enumerate(folder.parts):
        if marker in part.casefold():
            to = Path(*folder.parts[:i + 1], JPG_ARCHIVE_FOLDER)
            out += [to, *(to := to / sub for sub in folder.parts[i + 2:])]
    return list(dict.fromkeys(out))


def _listed(path):
    """is_there of the name itself, wherever a link of that name leads."""
    try:
        os.lstat(path)
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return None


def _folder_there(path: Path):
    """is_there, but a link on the way whose disk is away answers "not found"
    too: False only when the first name that is listed leads somewhere."""
    there = is_there(path)
    if there is not False:
        return there
    while (listed := _listed(path)) is False and path != path.parent:
        path = path.parent
    return False if listed and is_there(path) else None


class Tree:
    """The JXLs, JPEGs and checksum lists in an _EXPORT, at any depth."""

    def __init__(self, top: Path):
        self.jxls, self.jpegs = {}, {}            # {_name(stem): [path]}
        self.sums = {}                            # {path: _sums of it, once it was read}
        self.unclear = ""                         # what could not be looked into
        skip = {n.casefold() for n in SKIP_DIRS}
        todo, linked = [str(top)], {_key(os.path.realpath(top))}
        while todo:
            folder = todo.pop()
            try:
                with os.scandir(folder) as entries:
                    for e in entries:
                        self._add(e, todo, linked, skip)
            except OSError:
                self.unclear = self.unclear or folder

    def _add(self, e, todo, linked, skip):
        stem, _, ext = e.name.rpartition(".")
        ext = "." + ext.lower()
        if e.is_dir():                            # a link or a junction to one, too
            if e.name[-1] in ". ":                # Windows would open the one without it
                self.unclear = self.unclear or e.path
            elif e.name.casefold() not in skip:
                if e.is_symlink() or e.is_junction():
                    real = _key(os.path.realpath(e.path))
                    if real in linked:
                        return
                    linked.add(real)
                todo.append(e.path)
        elif ext == ".jxl":
            self.jxls.setdefault(_name(stem), []).append(e.path)
        elif ext in JPEG_EXTS:
            self.jpegs.setdefault(_name(stem), []).append(e.path)
        elif e.name.casefold() == CHECKSUMS_FILE:
            self.sums[e.path] = None
        elif e.is_symlink() and is_there(e.path) is not True:
            self.unclear = self.unclear or e.path


_read_cache = {}                                  # {(what, path): (size and date, answer)}


def _read_once(what, path):
    """what(path), read again only when the file has another size or date."""
    st = os.stat(path)
    was = _read_cache.get((what, str(path)))
    if was is None or was[0] != (st.st_size, st.st_mtime_ns):
        was = _read_cache[what, str(path)] = (st.st_size, st.st_mtime_ns), what(path)
    return was[1]


def _md5(path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "md5").hexdigest()


def _sums(path):
    """(MD5s, {name: its last MD5}) of a checksum list. The MD5s of every line that
    ever was in it: more is taken for one than is, which does no harm. Those of a
    JPEG's name were not written by jxl-photo, which names the JXL."""
    with open(path, "rb") as f:
        data = f.read()
    if b"\0" in data:
        raise OSError("not a list of checksums")   # UTF-16, or what a power cut left
    md5s, last = set(), {}
    for line in data.decode("utf-8", "replace").splitlines():
        for m in re.finditer(r"[0-9a-f]{32,}", line, re.I):
            name = _name(line[m.end():].strip(" \t*"))
            if not name.endswith(JPEG_EXTS):
                run = m[0].lower()                 # longer: glued to a line that was cut
                md5s |= {run[:32], run[-32:]}
                last[name] = run[-32:]
    return md5s, last


def _holds_a_jpeg(path):
    """True when the JXL can give a JPEG back (it has a jbrd box), False when it
    was made of a picture, None when that cannot be told."""
    try:
        with open(path, "rb") as f:
            if (head := f.read(12))[:2] == b"\xff\x0a":
                return False                       # only the picture, no boxes
            if head != b"\0\0\0\x0cJXL \r\n\x87\n":
                return None
            end = os.fstat(f.fileno()).st_size
            while f.tell() < end:
                at, head = f.tell(), f.read(8)
                size = int.from_bytes(head[:4], "big")
                if head[4:] == b"jbrd":
                    return True
                if size == 1:
                    size = int.from_bytes(f.read(8), "big")
                elif size == 0 and len(head) == 8:
                    return False                   # the last box
                if size < 8 or at + size > end:
                    return None
                f.seek(at + size)
            return False
    except OSError:
        return None


def archived(export: Path, trees=None):
    """None for a JPG_only JPEG that jxl-photo has not packed, else a Stop that
    says why not to write into it. "archived": its MD5 is in a checksum list where
    one of the modes puts its JXL or anywhere in the _EXPORT, or a JXL of its name
    is in such a place and nothing speaks against it. "archive_unclear": something
    does, or it cannot be told. A JXL that is proven another photo's does not count
    (_whose). `trees` keeps what was listed, for a whole plan; a write looks anew."""
    trees = {} if trees is None else trees
    below = _below_export(export)
    top = Path(*export.parts[:-1 - len(below)])
    if top not in trees:
        trees[top] = Tree(top)
    if export.parent not in trees:
        trees[export.parent] = _places(export.parent, top)
    tree, (places, outside, away) = trees[top], trees[export.parent]
    unclear = away or tree.unclear
    jxls = list(tree.jxls.get(_name(export.stem), []))
    sums = dict(tree.sums)
    forms = {export.stem} if export.stem.isascii() else {
        export.stem, *(unicodedata.normalize(f, export.stem) for f in ("NFC", "NFD"))}
    for folder in outside:
        for name in (CHECKSUMS_FILE, *(stem + ".jxl" for stem in forms)):
            p = str(folder / name)
            listed = _listed(p)
            if listed is None:
                unclear = unclear or p
            elif listed and name == CHECKSUMS_FILE:
                sums[p] = None
            elif listed:
                jxls.append(p)
    for p in sums:
        try:
            if sums[p] is None:
                sums[p] = _read_once(_sums, p)
                if p in tree.sums:
                    tree.sums[p] = sums[p]
        except OSError:
            unclear, sums[p] = unclear or p, (set(), {})
    try:
        mine = _read_once(_md5, export) if any(md5s for md5s, _ in sums.values()) else ""
    except OSError:
        unclear, mine = unclear or str(export), ""
    differ = "tagging would make the JPEG differ from what its JXL gives back"
    for p, (md5s, _) in sums.items():
        if mine in md5s:
            return Stop("archived", f"already archived: its MD5 is in {p}; {differ}")
    maybe = ""
    if jxls:
        own = _key(top.joinpath(JPG_ARCHIVE_FOLDER, *below[1:]))
        jxls.sort(key=lambda p: _key(os.path.dirname(p)) != own)      # its own place first
        others = _others(export, top, tree, jxls)
        lists = {_key(os.path.dirname(p)): last for p, (_, last) in sums.items()}
    for p in jxls:
        folder = _key(os.path.dirname(p))
        whose = _whose(p, lists.get(folder, {}), others)
        if whose == "another" and folder == own:
            # as before v0.10.0: jxl-photo would not put the JPEG's own there
            return Stop("archive_unclear", f"its place in {JPG_ARCHIVE_FOLDER} is taken by "
                                           f"a JXL that was not made of it: {p}")
        if whose == "" and folder in places and (folder == own or not others):
            return Stop("archived", f"already archived, by its name: {p}; {differ}")
        if whose != "another":
            maybe = maybe or p
    if maybe:
        return Stop("archive_unclear", f"cannot tell whether it is archived: {maybe} "
                                       f"may be its JXL")
    if unclear:
        return Stop("archive_unclear", f"cannot tell whether it is archived: {unclear} "
                                       f"cannot be looked into")
    return None


def _others(export: Path, top: Path, tree: Tree, jxls) -> list:
    """The other JPEGs of this name that such a JXL can have been made of: in the
    _EXPORT, beside the originals, or beside the JXL."""
    found = {_key(p): p for p in tree.jpegs.get(_name(export.stem), [])}
    for folder in {str(top.parent), *map(os.path.dirname, jxls)}:
        for ext in JPEG_EXTS:
            p = os.path.join(folder, export.stem + ext)
            if _key(p) not in found and _listed(p):
                found[_key(p)] = p
    found.pop(_key(export), None)
    return list(found.values())


def _whose(jxl: str, last: dict, others) -> str:
    """What says of a JXL of the JPEG's name, whose MD5 is in no list, that it is
    not its own? "another": it is proven. It holds no JPEG (a TIFF's master), or the
    list beside it (`last`) names the MD5 of another JPEG that is still there, and
    the MD5 of this very JXL, as jxl-photo writes them. "unclear": the list names
    another MD5, of nobody here. "": nothing."""
    if _holds_a_jpeg(jxl) is False:
        return "another"
    name = _name(os.path.basename(jxl))
    made_of = last.get(name)
    if not made_of:
        return ""
    with contextlib.suppress(OSError):
        if (made_of in {_read_once(_md5, p) for p in others}
                and last.get(name + ".jxl-md5") == _read_once(_md5, jxl)):
            return "another"
    return "unclear"


def _places(folder: Path, top: Path):
    """(the keys of the archive_folders of a JPEG in `folder`, those of them that
    are there and not below `top`, one that cannot be looked at or "")."""
    folders = archive_folders(folder)
    real = Path(os.path.realpath(folder))         # jxl-photo may have been given that one
    folders += [p for p in archive_folders(real) if p not in folders]
    there = {p: _folder_there(p) for p in folders if p != top and top not in p.parents}
    return ({_key(p) for p in folders}, [p for p in there if there[p]],
            next((str(p) for p in there if there[p] is None), ""))


_WARNING = re.compile(r"ExifTool:(?:Copy\d+:)?Warning")


def metadata_problem(entry) -> str:
    """What exiftool could not read in a file (WHOLE_TAGS), or "". An XMP it
    cannot parse reads as "no such tag" with only a warning: "[minor] Empty XMP"
    is said of one that is full of something else. So any warning about the XMP
    counts, and any other that is not marked minor in small letters."""
    for k, v in entry.items():
        if _WARNING.fullmatch(k) and ("xmp" in str(v).lower()
                                      or not str(v).startswith("[minor] ")):
            return _clean_text(v)[:100]
    if TWICE in entry:
        return f"{entry[TWICE]} is there twice, with different values"
    return ""


def plan_item(it: Item, meta: dict, overridden: bool, trees=None):
    """Fill it.action and what to write, from the export's current tags.
    it.profile (set by the caller) is the original's colour profile, or None
    when it was not read (RAW, or the original is unreadable). `trees`: see
    archived."""
    d = it.decision
    rel = _as_list(meta.get("XMP-dc:Relation"))
    # JSON turns a comment that looks like a number or a yes/no into one: 0, 0.0
    # and false are somebody's text too, not "no comment"
    cur_c = meta.get("IFD0:XPComment")
    cur_c = "" if cur_c is None else str(cur_c)
    if d.kind is None:
        it.action, it.code, it.reason = "review", d.code, d.review
        has = [repr(cur_c)] if comment_kind(cur_c) else []
        has += [t for t in rel if t.startswith(ORIGIN_PREFIX)]
        if has:
            _add_reason(it, f"it already carries {', '.join(has)}, which stays")
        return
    jpeg_export = is_jpg_only_export(it.path)
    # a JPEG is never given a token, so any token in one came from jxl-photo
    tokens_other = [t for t in rel if t.startswith(TOOLKIT_NAMESPACE)
                    and (jpeg_export or not t.startswith(ORIGIN_PREFIX))]
    if tokens_other:
        it.action, it.code = "skip", "mark"
        it.reason = (f"carries jxl-photo marker(s) {tokens_other[:2]}: "
                     f"not a Capture One export")
        return
    want_tok = None if jpeg_export else ORIGIN_TOKENS[d.kind]
    want_full = ORIGIN_PREFIX + want_tok if want_tok else None
    have = [t for t in rel if t.startswith(ORIGIN_PREFIX)]
    # what jxl-photo would record when no token is written: tiff16
    if want_full is None:
        bad = [t for t in have if t != ORIGIN_PREFIX + "tiff16"]
    else:
        bad = [t for t in have if t != want_full]
    if bad:
        if not overridden:
            it.action, it.code = "refuse", "other_origin"
            it.reason = (f"already carries {bad[0]}, rules say {d.kind}: "
                         f"only an override replaces it")
            return
        it.relation_remove = bad
    if want_full and want_full not in have:
        it.relation_add = want_full
    want_c = comment_for(d.kind, it.profile)
    if cur_c.strip() and cur_c != want_c:
        if comment_kind(cur_c) is None:
            # not exactly a comment of this script (a "Source: ..." the owner
            # wrote is someone else's text too): never replaced, override or not
            it.action, it.code = "refuse", "comment"
            it.reason = f"XPComment already holds someone else's text: {cur_c[:60]!r}"
            return
        same_kind = comment_kind(cur_c) == d.kind
        if same_kind and it.profile is None and d.kind != "raw":
            # the original could not be read this time: keep the profile an
            # earlier run recorded rather than dropping it
            want_c = cur_c
        elif not same_kind and not overridden:
            # the same source type with another profile is a fact read from
            # the original, rewritten freely; another source type is a rule
            # decision, replaced only by an override
            it.action, it.code = "refuse", "other_origin"
            it.reason = (f"XPComment says {cur_c!r}, rules say {want_c!r}: "
                         f"only an override replaces it")
            return
    if cur_c != want_c:
        it.comment = want_c
    unread = metadata_problem(meta)
    if it.comment is None and it.relation_add is None and not it.relation_remove:
        it.action, it.reason = "ok", "already tagged"
    elif jpeg_export and (stop := archived(it.path, trees)):
        it.action, it.code, it.reason = "refuse", stop.code, str(stop)
    elif unread:
        it.action, it.code = "refuse", "xmp"
        it.reason = f"its metadata cannot be read whole: {unread}"
    elif it.seen is not None and it.seen.is_link:
        it.action, it.code = "refuse", "link"
        it.reason = "it is a link: writing would put a file in the link's place"
    elif it.seen is not None and it.seen.read_only:
        it.action, it.code = "refuse", "read_only"
        it.reason = "it is read-only"
    elif it.big:
        it.action, it.code = "refuse", "bigtiff"
        it.reason = "ExifTool cannot write a BigTIFF"
    else:
        it.action = "write"
        # what an earlier run wrote and this write changes (--max-rewrites)
        changed = []
        if it.comment is not None and comment_kind(cur_c) is not None:
            changed.append(f"replaces {cur_c!r}")
        if it.relation_remove:
            changed.append(f"removes {', '.join(it.relation_remove)}")
        if changed:
            it.rewrite = True
            it.reason = "; ".join(changed)
        if it.seen is not None and it.seen.links > 1:
            _add_reason(it, "it has another name on the disk (a hard link), "
                            "which keeps the old file")


def _add_reason(it: Item, why: str):
    it.reason = f"{it.reason}; {why}" if it.reason else why


# ---------------------------------------------------------------------------
# Verified rewrite
# ---------------------------------------------------------------------------
def image_fingerprint(path: Path):
    """(sha256 of every IFD's raw strip/tile bytes, sha256 of the ICC
    profiles): read without decompressing, so a ZIP TIFF costs no decode."""
    import tifffile
    h_img, h_icc = hashlib.sha256(), hashlib.sha256()
    with tifffile.TiffFile(str(path)) as tf, open(path, "rb") as fh:
        for page in tf.pages:
            if 330 in page.tags:
                raise OSError("it holds a picture below a page (a SubIFD), which this "
                              "program does not check")
            for off, cnt in zip(page.dataoffsets, page.databytecounts):
                fh.seek(off)
                left = cnt
                while left:
                    b = fh.read(min(left, 1 << 22))
                    if not b:
                        raise OSError(f"cut: the image data that begins at byte "
                                      f"{off} is not all there")
                    h_img.update(b)
                    left -= len(b)
            icc = page.tags.get(34675)
            h_icc.update(bytes(icc.value) if icc is not None else b"-")
            h_icc.update(b"|")
    return h_img.hexdigest(), h_icc.hexdigest()


def jpeg_fingerprint(path: Path):
    """(sha256 of everything but the Exif segment, sha256 of the ICC segments):
    the XPComment lives in the Exif segment, so every other byte of the file,
    from the XMP to the scan and any trailer, has to come through unchanged."""
    d = Path(path).read_bytes()
    if d[:2] != b"\xff\xd8":
        raise OSError("not a JPEG (no SOI marker)")
    h_all, h_icc = hashlib.sha256(d[:2]), hashlib.sha256()
    i = 2
    while True:
        if i + 4 > len(d) or d[i] != 0xFF:
            raise OSError(f"malformed JPEG segment at byte {i}")
        marker = d[i + 1]
        if marker == 0xFF:                # fill byte before a marker
            h_all.update(d[i:i + 1])
            i += 1
            continue
        if marker == 0xDA:                # start of scan: the rest, whole
            h_all.update(d[i:])
            return h_all.hexdigest(), h_icc.hexdigest()
        end = i + 2 + int.from_bytes(d[i + 2:i + 4], "big")
        if end > len(d):
            raise OSError(f"cut: the JPEG segment at byte {i} is not all there")
        seg = d[i:end]
        if not (marker == 0xE1 and seg[4:10] == b"Exif\0\0"):
            h_all.update(seg)
        if marker == 0xE2 and seg[4:16] == b"ICC_PROFILE\0":
            h_icc.update(seg)
        i = end


def xmp_packets(path: Path):
    """The XMP of every page of a TIFF as stored (tag 700). exiftool may write a
    packet anew that it cannot parse, and no tag it reads would show it."""
    import tifffile
    out = []
    with tifffile.TiffFile(str(path)) as tf, open(path, "rb") as fh:
        for page in tf.pages:
            t = page.tags.get(700)
            if t is not None:
                fh.seek(t.valueoffset)
            out.append(fh.read(t.valuebytecount) if t is not None else None)
    return out


def all_tags(path: Path):
    rc, so, se = run_exiftool(["-j", "-G1", "-a", "-n", "-b",
                               "--File:all", "--System:all",
                               "--Composite:all", "--ExifTool:all",
                               str(path)])
    data = json.loads(so) if so.strip() else []
    if rc != 0 or not data:
        raise OSError(f"exiftool could not read the tags: {se.strip()[:200]}")
    e = data[0]
    e.pop("SourceFile", None)
    return e


def tag_differences(before: dict, after: dict, allowed):
    def same(k):
        # exiftool drops an empty XMP list it meets: nothing was in it
        return before.get(k) == after.get(k) or (
            k.startswith("XMP-") and before.get(k) == "" and k not in after)
    return sorted(k for k in {*before, *after}
                  if k not in allowed and not PAGE_OFFSETS.fullmatch(k) and not same(k))


def check_unchanged(it: Item, last=True):
    """Stop unless the export, its originals and its archive are still what the
    plan rests on. The export comes last: it is what the rename replaces. The
    archive is asked for only right before a rename (`last`)."""
    try:
        beside = originals_of(it.path, list_originals(export_base(it.path)))[1]
    except OSError:
        beside = None
    if beside is None or beside != it.beside:
        raise Stop("originals_changed", "the originals changed while this run was "
                                        "going: nothing was written, run again")
    if last and is_jpg_only_export(it.path) and (stop := archived(it.path)):
        raise stop
    try:
        now = look(it.path)
    except FileNotFoundError:
        raise Stop("gone", "the export is gone") from None
    except OSError as e:
        raise Stop("changed", f"the export cannot be looked at any more ({e}): "
                              f"run again") from None
    if it.seen is None or not same_file(it.seen, now):
        raise Stop("changed", "the export changed while this run was going: "
                              "it was left as it is now, run again")


def replace_patiently(tmp, dst, check=lambda: None):
    """os.replace(tmp, dst), tried for 1.5 s while another program has dst open
    (REPLACE_PAUSES). `check` runs before EVERY try: a program that lets go of
    a file may have just saved it."""
    for i, pause in enumerate(REPLACE_PAUSES):
        time.sleep(pause)
        check()
        try:
            os.replace(tmp, dst)
            return
        except PermissionError:
            if i == len(REPLACE_PAUSES) - 1:
                raise


def write_item(it: Item):
    """Rewrite one export through a verified temporary copy. Sets action to
    'written' or 'error'."""
    src = it.path
    tmp = src.with_name(f"{src.name}{TEMP_MARK}-{secrets.token_hex(3)}x{os.getpid()}.tmp")
    fingerprint = jpeg_fingerprint if src.suffix.lower() in JPEG_EXTS else image_fingerprint
    it.temp = str(tmp)
    try:
        check_unchanged(it, last=False)
        fp0 = fingerprint(src)
        tags0 = all_tags(src)
        is_tiff = fingerprint is image_fingerprint
        xmp0 = xmp_packets(src) if is_tiff else None
        # exiftool reads %d %f %e %c in the name given to -o as format codes, and
        # %% is no escape; %%c is one: it gives a % and no copy number
        args = ["-o", str(tmp).replace("%", "%%c")]
        for t in it.relation_remove:
            args.append(f"-XMP-dc:Relation-={t}")
        if it.relation_add:
            args.append(f"-XMP-dc:Relation+={it.relation_add}")
        if it.comment is not None:
            args.append(f"-IFD0:XPComment={it.comment}")
        args.append(str(src))
        rc, so, se = run_exiftool(args)
        if rc != 0 or not os.path.lexists(tmp):
            raise OSError(f"exiftool failed: {(se or so).strip()[:300]}")
        if fingerprint(tmp) != fp0:
            raise OSError("image data or ICC profile changed in the rewrite")
        # A JPEG's XMP is in its fingerprint. The origin goes into the XMP of every
        # page that has one: then the tags decide, as for everything else
        if (is_tiff and not (it.relation_add or it.relation_remove)
                and xmp_packets(tmp) != xmp0):
            raise OSError("the XMP changed in the rewrite, and nothing was written into it")
        tags1 = all_tags(tmp)
        allowed = REWRITE_VOLATILE | {"XMP-dc:Relation", "IFD0:XPComment"}
        if fingerprint is jpeg_fingerprint:
            allowed |= {k for k in {*tags0, *tags1}
                        if k.rsplit(":", 1)[-1] in JPEG_POSITION_TAGS}
            if not any(k.startswith(("IFD0:", "ExifIFD:")) for k in tags0):
                # no Exif at all: the new IFD0 comes with its mandatory tags
                allowed |= JPEG_NEW_EXIF_TAGS - set(tags0)
        diff = tag_differences(tags0, tags1, allowed)
        if diff:
            raise OSError(f"unexpected tag change(s): {', '.join(diff[:6])}")
        rel1 = _as_list(tags1.get("XMP-dc:Relation"))
        rel0 = [t for t in _as_list(tags0.get("XMP-dc:Relation"))
                if t not in it.relation_remove]
        want_rel = rel0 + ([it.relation_add] if it.relation_add
                           and it.relation_add not in rel0 else [])
        if rel1 != want_rel:
            raise OSError(f"dc:Relation reads back {rel1}, expected {want_rel}")
        want_c = it.comment if it.comment is not None else tags0.get("IFD0:XPComment")
        if tags1.get("IFD0:XPComment") != want_c:
            raise OSError(f"XPComment reads back {tags1.get('IFD0:XPComment')!r}")
        with open(tmp, "r+b") as fh:
            os.fsync(fh.fileno())         # on the disk before it is the only copy
        replace_patiently(tmp, src, lambda: check_unchanged(it))
        it.action = "written"             # a planning note stays in the report
    except Stop as e:
        it.action, it.code, it.reason = "error", e.code, str(e)
    except PermissionError as e:
        it.action, it.code = "error", "open_elsewhere"
        it.reason = (f"it is open in another program, or Windows does not let it be "
                     f"replaced ({e.strerror}): it stayed as it was")
    except Exception as e:  # noqa: BLE001 - every failure is reported per file
        it.action, it.code, it.reason = "error", "check", f"{type(e).__name__}: {e}"
    finally:
        if _drop(tmp):
            it.temp = None


def _drop(tmp) -> bool:
    """Delete a temporary file of this run; another program may be looking at
    it. False: it is still there."""
    for pause in (0, 0.1, 0.4):
        time.sleep(pause)
        try:
            os.unlink(tmp)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            pass
    return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
class Progress:
    """N/total and the time left. On a console one line rewritten in place;
    into a file (a scheduled task's log) a plain line now and then."""

    log_every = PROGRESS_EVERY_LOG

    def __init__(self, label):
        self.label, self.t0, self.last = label, time.time(), 0.0
        try:
            self.tty = sys.stdout.isatty()
        except (AttributeError, ValueError):
            self.tty = False

    def __call__(self, n, total, force=False):
        now = time.time()
        every = PROGRESS_EVERY if self.tty else self.log_every
        if not force and n < total and now - self.last < every:
            return
        self.last = now
        el = now - self.t0
        eta = (el / n * (total - n)) if n else 0
        line = (f"  {self.label}: {n}/{total}  "
                f"{int(el // 60)}:{int(el % 60):02d} elapsed, "
                f"~{int(eta // 60)}:{int(eta % 60):02d} left")
        if not self.tty:
            print(line, flush=True)
            return
        print(f"\r{line}   ", end="", flush=True)
        if n >= total:
            print()


def _unreadable_export(path: Path, entry):
    """Why an export cannot be planned, or "" when exiftool read it as the
    kind of file its extension says. For a file it cannot parse exiftool
    answers with an Error, or with another File:FileType, not with nothing."""
    if entry is None:
        return "open in another program?"
    if entry.get("ExifTool:Error"):
        return str(entry["ExifTool:Error"])[:80]
    expected = (JPEG_FILETYPES if path.suffix.lower() in JPEG_EXTS
                else TIFF_FILETYPES)
    ftype = str(entry.get("File:FileType", ""))
    if ftype.upper() not in expected:
        return f"File:FileType {ftype or 'missing'}, expected {'/'.join(expected)}"
    return ""


def _jpegs_with_signal(items, overrides):
    """{key(export path): True / False / None} for the exports whose RAW signal
    needs a second opinion: one that carries it, with a JPEG beside it (alone,
    or in a NEF+JPEG pair), no override and no Blue label (which decides
    without it). True when a JPEG beside it carries the signal too, None when
    none does but one could not be read whole: that is no "it does not"."""
    suspects, jpegs = {}, {}
    for it, m, exts, _ in items:
        if m is None or find_override(it.path, overrides) is not None:
            continue
        raw = [e for e in exts if e in RAW_EXTS]
        jpg = sorted(e for e in exts if e in JPEG_EXTS)
        if (jpg and not any(e in TIFF_EXTS for e in exts)
                and all(e in SIGNAL_RAW_EXTS for e in raw)
                and has_signal(m) and it.label != LABEL_RAW):
            files = [export_base(it.path) / exts[e] for e in jpg]
            suspects[_key(it.path)] = [_key(f) for f in files]
            jpegs.update({_key(f): f for f in files})
    if not jpegs:
        return {}
    got = read_tags(list(jpegs.values()), [*SIGNAL_TAGS, *WHOLE_TAGS],
                    extra=WHOLE_ARGS,
                    progress=Progress("reading JPEGs beside a RAW signal"))

    def carries(j):
        e = got.get(j)
        if e is not None and has_signal(e):
            return True
        if (e is None or e.get("ExifTool:Error") or metadata_problem(e)
                or str(e.get("File:FileType", "")).upper() not in JPEG_FILETYPES):
            return None
        return False
    out = {}
    for k, js in suspects.items():
        answers = {carries(j) for j in js}
        out[k] = True if True in answers else None if None in answers else False
    return out


def _file_id(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_dev, st.st_ino) if st.st_ino else None


def _line_by_id(path: Path, lines, ids):
    """The override that names this export, or a folder above it, by a path that
    reads otherwise (a junction, a share name, a short name): it was meant for
    it, and the rules must not decide instead. `lines`: {id: override};
    `ids`: the folders asked before."""
    for p in (path, *path.parents):
        if p not in ids:
            ids[p] = _file_id(p)
        if ids[p] is not None and ids[p] in lines:
            return lines[ids[p]]
    return None


def _opens(path) -> bool:
    try:
        _open_and_close(path)
        return True
    except OSError:
        return False


def build_items(exports, overrides, trio_blue_raw=TRIO_BLUE_IS_RAW):
    _sib_cache.clear()                    # what an earlier run listed is old
    _read_cache.clear()
    # before the first read: what is written later rests on what is read from here on
    looks, gone = {}, set()
    for x in exports:
        try:
            looks[x] = look(x)
        except FileNotFoundError:
            gone.add(x)
        except OSError:
            pass
    found = len(exports)
    exports, groups = drop_repeats(exports, looks)
    if len(exports) < found:
        print(f"  {found - len(exports)} of them found again on another path "
              f"(a junction): counted once")
    p = Progress("reading exports")
    meta = read_tags(exports, ["-XMP-xmp:Label", *SIGNAL_TAGS, "-XMP-dc:Relation",
                               "-IFD0:XPComment", "-IFD0:Model", *WHOLE_TAGS],
                     extra=WHOLE_ARGS, progress=p)
    items, origs = [], {}
    for x in exports:
        it = Item(x, seen=looks.get(x))
        m = meta.get(_key(x))
        unreadable = _unreadable_export(x, m)
        if x in gone:
            it.action, it.code, it.reason = "error", "gone", "the export is gone"
        elif unreadable or it.seen is None:
            it.action, it.code = "error", "unreadable"
            it.reason = (f"exiftool could not read the export "
                         f"({unreadable or 'it cannot be looked at'})")
        if it.action:
            items.append((it, None, None, None))
            continue
        it.big = str(m.get("File:FileType", "")).upper() == "BTF"
        it.label = str(m.get("XMP-xmp:Label", "") or "")
        it.model = str(m.get("IFD0:Model", "") or "")
        base = export_base(x)
        sibs = siblings(base)             # listed before the originals are read
        if sibs is None:
            it.action, it.code = "error", "folder"
            it.reason = f"the originals' folder could not be listed: {base}"
            items.append((it, None, None, None))
            continue
        exts, it.beside = originals_of(x, sibs)
        tif = sorted(e for e in exts if e in TIFF_EXTS)
        tpath = base / exts[tif[0]] if tif else None
        if tpath is not None:
            origs[_key(tpath)] = tpath
        items.append((it, m, exts, tpath))
    beside = {it.path: it.beside for it, *_ in items}
    # one file, and more than one of its names has originals (None: not listed)
    several = {x: g for g in groups if sum(beside[y] != () for y in g) > 1 for x in g}
    lines, ids = {_file_id(ov.path): ov for ov in overrides}, {}
    p2 = Progress("reading original TIFFs")
    # one read gives the TIFF's depth (for the rules) and its profile
    orig_meta = read_tags(list(origs.values()),
                          ["-IFD0:BitsPerSample", *PROFILE_TAGS],
                          extra=["-fast2"], progress=p2) if origs else {}
    jpeg_signal = _jpegs_with_signal(items, overrides)
    decided = []
    for it, m, exts, tpath in items:
        if m is None:
            continue
        ov = find_override(it.path, overrides)
        if ov is not None:
            ov.used += 1
        tb = None
        if tpath is not None:
            e = orig_meta.get(_key(tpath))
            tb = e.get("IFD0:BitsPerSample") if e else None
        it.decision = classify(exts, m, tb, ov,
                               jpeg_has_signal=jpeg_signal.get(_key(it.path), False),
                               trio_blue_raw=trio_blue_raw)
        if ov is None:
            other = _line_by_id(it.path, lines, ids) if overrides else None
            if other is not None:
                it.decision = Decision(None, "", f"line {other.line} of the overrides names it by "
                                       f"another path: {other.path}", code="other_name")
            elif it.path in several:
                names = ", ".join(str(x) for x in several[it.path] if x is not it.path)
                it.decision = Decision(None, "", f"the same file is also {names}, and there it "
                                       f"has other originals beside it", code="other_name")
        src = source_file(it.decision.kind, exts) if PROFILE_IN_COMMENT else None
        decided.append((it, m, ov, export_base(it.path) / src if src else None))
    # the profile of the JPEG originals the rules picked (read only for those)
    jpgs = {_key(s): s for _, _, _, s in decided
            if s is not None and _key(s) not in orig_meta}
    if jpgs:
        orig_meta.update(read_tags(list(jpgs.values()), PROFILE_TAGS,
                                   extra=["-fast2"],
                                   progress=Progress("reading original JPEGs")))
    trees = {}
    for it, m, ov, src in decided:
        if src is not None:
            it.profile = profile_label(orig_meta.get(_key(src)))
        plan_item(it, m, ov is not None, trees)
        # no answer at all = exiftool could not open it, even if it is free again now
        if it.action == "write" and src is not None and (
                orig_meta.get(_key(src)) is None or not _opens(src)):
            it.action, it.code = "error", "original_open"
            it.reason = (f"the original is open in another program, so its colour profile "
                         f"cannot be read: run again ({src.name})")
        if src is not None and it.profile is None and it.action in ("write", "ok"):
            final = (it.comment if it.comment is not None
                     else str(m.get("IFD0:XPComment", "") or ""))
            kept = final.startswith(COMMENTS[it.decision.kind] + PROFILE_SEP)
            note = (f"{profile_problem(orig_meta.get(_key(src)))}: "
                    + ("the profile an earlier run recorded is kept" if kept
                       else "its colour profile is not recorded"))
            it.reason = f"{it.reason}; {note}" if it.reason else note
    return [t[0] for t in items]


def write_report(items, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    # backslashreplace: Windows allows names that are no valid Unicode
    with open(path, "w", encoding="utf-8-sig", errors="backslashreplace", newline="") as f:
        w = csv.writer(f)
        w.writerow(["action", "origin", "decided_by", "reason", "label",
                    "model", "original", "profile", "path"])
        for it in items:
            w.writerow([it.action, it.decision.kind or "", it.decision.by,
                        it.reason, it.label, it.model, it.decision.original,
                        it.profile or "", str(it.path)])


# ---------------------------------------------------------------------------
# For another program: --json and --plan
# ---------------------------------------------------------------------------
@dataclass
class Outcome:
    """What a run found and did, however it ended (--json)."""
    items: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    leftovers: list = field(default_factory=list)     # temporary copies still there
    error: str = ""                                   # why it did not run, or stopped
    cannot_write: str = ""                            # why --apply would not start


def _json_row(it: Item) -> dict:
    writes = it.action in ("write", "written")
    return {"path": str(it.path), "action": it.action, "code": it.code,
            "origin": it.decision.kind or "", "decided_by": it.decision.by,
            "reason": it.reason, "label": it.label, "original": it.decision.original,
            "profile": it.profile or "", "rewrite": it.rewrite,
            "comment": it.comment if writes else None,
            "relation_add": it.relation_add if writes else None,
            "relation_remove": it.relation_remove if writes else [],
            "seen": it.seen.text() if it.seen else "", "beside": beside_text(it.beside or ())}


def write_json(path: Path, a, out: Outcome, code: int):
    """The run as JSON, whole or not at all: another program may read `path`
    while this one writes it, or after it was killed."""
    doc = {"program": PROGRAM, "version": VERSION, "format": JSON_FORMAT,
           "apply": a.apply, "exit": code, "error": out.error,
           "can_write": not out.cannot_write, "cannot_write_why": out.cannot_write,
           "options": {"trio_blue_raw": a.trio_blue_raw},
           "warnings": out.warnings, "leftovers": out.leftovers,
           "items": [_json_row(it) for it in out.items]}
    path = Path(os.path.abspath(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}-{secrets.token_hex(3)}x{os.getpid()}.tmp")
    try:
        with open(tmp, "xb") as f:
            f.write(json.dumps(doc, indent=1).encode("ascii"))
            f.flush()
            os.fsync(f.fileno())
        replace_patiently(tmp, path)
    finally:
        _drop(tmp)


def load_plan(path) -> dict:
    """{key(path): row} of a simulation's --json file. UsageError for anything
    else: nothing is written by a list this program did not make."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        raise UsageError(f"--plan: {path} cannot be read ({e})") from None
    if not isinstance(doc, dict) or doc.get("program") != PROGRAM:
        raise UsageError(f"--plan: {path} was not written by {PROGRAM}")
    if doc.get("format") != JSON_FORMAT:
        raise UsageError(f"--plan: {path} has the format {doc.get('format')!r}, this "
                         f"version reads {JSON_FORMAT}: simulate again")
    if doc.get("apply") is not False:
        raise UsageError(f"--plan: {path} is the result of an --apply, not a simulation")
    if doc.get("exit") not in (EXIT_OK, EXIT_FILE_ERRORS):
        raise UsageError(f"--plan: {path} is of a simulation that did not end")
    items, rows = doc.get("items"), {}
    for row in items if isinstance(items, list) else [None]:
        p = row.get("path") if isinstance(row, dict) else None
        if not isinstance(p, str) or os.path.abspath(p) != p:
            raise UsageError(f"--plan: {path} has a row without a full path: {p!r}")
        rows.setdefault(_key(p), row)
    return rows


def _planned_exports(rows, temps):
    """(exports, items) of a plan file: the exports to plan anew, and an error
    for each row to write that is no export. The temporary copies a killed run
    left beside them are added to `temps`."""
    exports, items, listed = [], [], {}
    skip = {s.casefold() for s in SKIP_DIRS}
    for row in rows.values():
        p = Path(row["path"])
        if p.parent not in listed:
            try:
                listed[p.parent] = os.listdir(p.parent)
            except OSError:
                listed[p.parent] = []                 # its exports say so themselves
        why = ""
        if (not _is_export_name(p.name, _below_export(p))
                or any(s.casefold() in skip or s[-1] in ". " for s in p.parts[1:])):
            why = f"it is not an export below {EXPORT_FOLDER}"
        elif listed_name(p, listed[p.parent]) != p.name and is_there(p) is not False:
            why = "its folder lists this file under another name"
        if not why:
            exports.append(p)
        elif row.get("action") == "write":
            items.append(Item(p, action="error", code="changed", reason=why))
    for folder in dict.fromkeys(p.parent for p in exports):
        temps.extend(_find_temps(folder, listed[folder], _below_export(folder / "_")))
    return exports, items


def narrow_to_plan(items, rows):
    """Only what was shown is written: a write that this run plans has to be the
    row's own, for the same export beside the same originals. The row never
    says what is written: it can only take a write away."""
    def same(it, row):
        return (row.get("action"), row.get("comment"), row.get("relation_add"),
                row.get("relation_remove")) == \
            ("write", it.comment, it.relation_add, it.relation_remove)
    for it in items:
        row = rows.get(_key(it.path), {})
        if it.action in ("ok", "error") or "write" not in (it.action, row.get("action")):
            continue                                  # tagged meanwhile; or never to be written
        if row.get("seen") != it.seen.text():
            code, why = "changed", "the export changed since the plan was made"
        elif row.get("beside") != beside_text(it.beside):
            code, why = "originals_changed", "the originals changed since the plan was made"
        elif it.action != "write" or not same(it, row):
            now = it.comment if it.action == "write" else it.reason
            code, why = "changed", f"it would not be written as the plan says any more ({now})"
        else:
            continue
        it.action, it.code = "error", code
        it.reason = f"{why}: nothing was written, simulate again"


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Tag Capture One TIFF exports with what they came from "
                    "(simulation unless --apply).")
    ap.add_argument("roots", nargs="*", metavar="ROOT", help="folders (or files) to scan")
    ap.add_argument("--version", action="version", version=f"{PROGRAM} {VERSION}")
    ap.add_argument("--apply", action="store_true",
                    help="write the tags (default: simulation only)")
    ap.add_argument("--overrides", default=None,
                    help=f"overrides CSV (default: {OVERRIDES_FILE} next to "
                         f"the script)")
    ap.add_argument("--report", default=None, help="report CSV path")
    ap.add_argument("--workers", type=int, default=WRITE_WORKERS,
                    help=f"files written at once (default {WRITE_WORKERS})")
    ap.add_argument("--trio-blue-raw", action="store_true",
                    default=TRIO_BLUE_IS_RAW,
                    help="a RAW+JPEG+TIFF trio beside the export with a Blue "
                         "label counts as RAW (default: review)")
    ap.add_argument("--max-rewrites", type=int, default=MAX_REWRITES, metavar="N",
                    help="with --apply, write nothing (exit 4) when more than N "
                         "writes would change tags an earlier run wrote; new "
                         "exports never count (default: no limit)")
    ap.add_argument("--json", default=None, metavar="FILE",
                    help="write the plan, or the result, there as well (.json): the rows "
                         "of the report, for another program")
    ap.add_argument("--plan", default=None, metavar="FILE",
                    help="with --apply and instead of folders: write only what this "
                         "simulation's --json file shows, and only where nothing changed "
                         "since")
    a = ap.parse_args(argv)
    if not a.roots and not a.plan:
        ap.error("the following arguments are required: ROOT (or --apply --plan FILE)")
    bad = ""
    if a.json and not a.json.lower().endswith(".json"):
        bad = f"--json: the name has to end in .json: {a.json}"
    elif a.json and a.plan and _key(os.path.abspath(a.json)) == _key(os.path.abspath(a.plan)):
        bad = "--json and --plan name the same file: the result would replace the plan"
    if bad:                               # and no JSON: it would replace that file
        print(f"ERROR: {bad}", file=sys.stderr)
        return EXIT_USAGE
    out = Outcome()
    code = _run_and_catch(a, out)
    if a.json:
        try:
            write_json(a.json, a, out, code)
        except OSError as e:
            # whoever reads it would take an older one for this run's
            print(f"ERROR: --json could not be written to {a.json} ({e})", file=sys.stderr)
            code = code or EXIT_FILE_ERRORS
    return code


def _run_and_catch(a, out: Outcome) -> int:
    try:
        return _main(a, out)
    except UsageError as e:
        out.error = str(e)
        print(f"ERROR: {e}", file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        out.error = "interrupted (Ctrl+C)"
        print("\nERROR: interrupted (Ctrl+C): the run was aborted", file=sys.stderr)
        return EXIT_ABORTED
    except Exception as e:  # noqa: BLE001 - the run is over either way: say so, exit 3
        out.error = f"{type(e).__name__}: {e}"
        traceback.print_exc()
        print("ERROR: the run was aborted by an unexpected error", file=sys.stderr)
        return EXIT_ABORTED
    finally:
        close_exiftools()


def _write_all(items, workers, stamp):
    """Write every item the plan marked `write`, logging each. If the run is
    cut short (Ctrl+C, any exception) the items not written keep `write` with
    a reason saying they were not attempted, and the exception goes on."""
    todo = [it for it in items if it.action == "write"]
    if not todo:
        return                                # no empty per-file log
    logf = log_dir() / f"{stamp}_written.log"
    logf.parent.mkdir(parents=True, exist_ok=True)
    p = Progress("writing")
    try:
        with open(logf, "a", encoding="utf-8") as lg:
            def done(n, it):
                lg.write(f"{_dt.datetime.now():%H:%M:%S}\t{it.action}\t"
                         f"{it.decision.kind}\t{it.reason}\t{it.path}\n")
                lg.flush()
                if it.action == "error":
                    print(f"\n  ERROR {it.path}: {it.reason}")
                p(n, len(todo))
            if workers == 1:
                for n, it in enumerate(todo, 1):
                    write_item(it)
                    done(n, it)
            else:
                from concurrent.futures import ThreadPoolExecutor, as_completed
                ex = ThreadPoolExecutor(max_workers=workers)
                try:
                    futs = {ex.submit(write_item, it): it for it in todo}
                    for n, f in enumerate(as_completed(futs), 1):
                        f.result()        # write_item reports its own errors
                        done(n, futs[f])
                except BaseException:
                    # queued files are dropped, the ones running finish
                    ex.shutdown(wait=True, cancel_futures=True)
                    raise
                ex.shutdown(wait=True)
        print(f"  per-file log: {logf}")
    except BaseException:
        for it in todo:
            if it.action == "write":
                it.code, it.reason = "not_attempted", "not attempted: the run was interrupted"
        raise


def _write_report_somewhere(items, report: Path, stamp: str):
    """Write the report; the path written, or None. One that cannot go where
    asked (open in Excel, a folder that is gone) goes to the log folder: a
    report never turns a finished run into an aborted one."""
    try:
        write_report(items, report)
        return report
    except OSError as e:
        print(f"WARNING: the report could not be written to {report} ({e})")
    alt = log_dir() / f"{stamp}_report.csv"
    if _key(alt) == _key(report):
        alt = log_dir() / f"{stamp}_report_{os.getpid()}.csv"
    try:
        write_report(items, alt)
        print(f"WARNING: the report went to {alt} instead")
        return alt
    except OSError as e:
        print(f"ERROR: no report could be written ({e}); the summary above is all "
              f"there is", file=sys.stderr)
        return None


def _finish(items, report, apply, stamp):
    """The summary and the report, whatever happened to the run. The summary
    comes first: it is on the screen (or in the log) even when the report
    cannot be written."""
    from collections import Counter
    c = Counter((it.action, it.decision.kind or "-") for it in items)
    print("\nSummary (action, origin): count")
    for (act, kind), n in sorted(c.items()):
        print(f"  {act:<8} {kind:<7} {n}")
    pc = Counter((it.decision.kind, it.profile or "(not read)") for it in items
                 if it.decision.kind not in (None, "raw")
                 and it.action in ("write", "written", "ok"))
    if pc:
        print("\nColour profile of the originals (origin, profile): count")
        for (kind, prof), n in sorted(pc.items()):
            print(f"  {kind:<7} {prof}  {n}")
    rewrites = sum(1 for it in items if it.rewrite and it.action in ("write", "written"))
    if rewrites:
        print(f"\n{rewrites} of the writes change tags an earlier run wrote "
              f"(the report's reason says what each replaces)")
    rev = [it for it in items if it.action in ("review", "refuse", "error")]
    if rev:
        print(f"\n{len(rev)} file(s) need attention (all in the report):")
        for it in rev[:40]:
            print(f"  {it.action:<7} {it.reason} | {it.path}")
        if len(rev) > 40:
            print(f"  ... {len(rev) - 40} more")
    jpg_review = sum(1 for it in items
                     if it.action == "review" and is_jpg_only_export(it.path))
    if jpg_review:
        print(f"\n{jpg_review} JPEG(s) below {JPG_ONLY_FOLDER} stay without a "
              f"comment; once archived in {JPG_ARCHIVE_FOLDER} they cannot be tagged")
    print()
    written = _write_report_somewhere(items, report, stamp)
    if written is not None:
        print(f"Report: {written}")
    if not apply and any(it.action == "write" for it in items):
        print("Simulation: nothing was written. Run again with --apply.")


def _main(a, out: Outcome) -> int:
    Progress.log_every = PROGRESS_EVERY if a.json else PROGRESS_EVERY_LOG
    if a.workers < 1:
        raise UsageError("--workers must be at least 1")
    if a.max_rewrites is not None and a.max_rewrites < 0:
        raise UsageError("--max-rewrites must be 0 or more")
    if a.plan and not a.apply:
        raise UsageError("--plan goes with --apply: it writes what a simulation showed")
    if a.plan and a.roots:
        raise UsageError("--plan already says which exports: give no folders with it")
    if a.json:
        try:
            Path(os.path.abspath(a.json)).parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise UsageError(f"--json: its folder cannot be made ({e})") from None
    if a.apply or a.json:
        try:
            import tifffile  # noqa: F401 - the write check needs it
        except ImportError:
            out.cannot_write = ("--apply needs the Python package tifffile "
                                "(pip install tifffile)")
            if a.apply:
                raise UsageError(out.cannot_write) from None
    rows = load_plan(a.plan) if a.plan else None
    for r in a.roots:
        if any(s[-1] in ". " and s not in (".", "..") for s in re.split(r"[\\/]+", r) if s):
            raise UsageError(f"a name that ends in a dot or a space, and Windows would "
                             f"open the one without it: {r}")
        if not os.path.exists(r):
            raise UsageError(f"not found: {r}")
    # a file named by hand that is not there is a typo, not "no overrides"
    # (the rules would then decide what the file existed to correct)
    if a.overrides and not os.path.isfile(a.overrides):
        raise UsageError(f"--overrides: no such file: {a.overrides}")
    # absolute, so that the _EXPORT segment and the overrides' paths are seen
    # (abspath, not resolve(): resolve() follows junctions and turns a mapped
    # drive letter into a UNC path, and the overrides' G:\... would not match)
    roots = [os.path.abspath(r) for r in a.roots]
    ov_path = Path(a.overrides) if a.overrides else \
        Path(__file__).resolve().parent / OVERRIDES_FILE
    overrides = load_overrides(ov_path)
    check_overrides(overrides, ov_path)
    ver = exiftool_version()
    lock = acquire_run_lock() if a.apply else None
    try:
        return _run(a, out, roots, rows, ov_path, overrides, ver)
    finally:
        if lock is not None:
            release_run_lock(lock)


def _tell_temps(temps, apply, out: Outcome):
    """Name the temporary copies that are still there."""
    out.leftovers = [str(t) for t in temps]
    for t in temps:
        why = "could not be removed" if apply else "the next --apply removes it"
        print(f"  a temporary file of an interrupted run ({why}): {t}")
        if not str(t).endswith(".tmp"):
            out.warnings.append({"code": "old_leftover", "path": str(t)})
            print("    WARNING: to other programs it looks like one more photo: "
                  "remove it before any sync or backup")


def _run(a, out: Outcome, roots, rows, ov_path, overrides, ver) -> int:
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    report = Path(a.report) if a.report else log_dir() / f"{stamp}_report.csv"
    limit = a.max_rewrites
    print(f"{PROGRAM} {VERSION} | exiftool {ver}"
          f" | {'APPLY' if a.apply else 'SIMULATION'}"
          f" | overrides: {len(overrides)} ({ov_path})"
          f"{' | trio Blue = RAW' if a.trio_blue_raw else ''}"
          f"{f' | max rewrites {limit}' if limit is not None else ''}"
          f"{f' | only what {a.plan} shows' if a.plan else ''}")
    print("  finding exports ...", flush=True)
    temps, problems, strangers = [], [], []
    if rows is None:
        exports = find_exports(roots, temps, problems)
    else:
        exports, strangers = _planned_exports(rows, temps)
    _tell_temps(remove_temps(temps) if a.apply else temps, a.apply, out)
    print(f"  {len(exports)} export(s) below {EXPORT_FOLDER}")
    items = build_items(exports, overrides, trio_blue_raw=a.trio_blue_raw)
    if rows is not None:
        narrow_to_plan(items, rows)
    items += strangers
    for folder, (why, by_right) in {p[0]: p[1:] for p in problems}.items():
        # an export may be missing from this run: an error. Not so a folder that
        # Windows keeps to itself, or every run over a whole drive would end so;
        # but a listing that failed for another reason may work the next minute
        exports_there = (not by_right or _below_export(Path(folder) / "_") is not None
                         or _key(folder) in map(_key, roots)
                         or is_there(os.path.join(folder, EXPORT_FOLDER)) is not False)
        why = f"this folder could not be looked into: {why}"
        items.append(Item(Path(folder), action="error" if exports_there else "skip",
                          code="folder", reason=why))
        if not exports_there:
            out.warnings.append({"code": "folder", "path": folder})
            print(f"  WARNING: {why}: {folder}")
    out.items = items
    # before anything is written: such a line may be meant for one of the writes
    # (the exports of a plan are a part of what the lines are for)
    for ov in overrides if rows is None else ():
        if not ov.used:
            out.warnings.append({"code": "override_unused", "line": ov.line, "path": ov.path})
            print(f"  WARNING: override line {ov.line} matched nothing: {ov.path}")

    rewrites = sum(1 for it in items if it.action == "write" and it.rewrite)
    held = limit is not None and rewrites > limit
    try:
        if a.apply and held:
            for it in items:
                if it.action == "write":
                    it.code = "held"
                    note = f"not written: {rewrites} rewrites, more than --max-rewrites {limit}"
                    it.reason = f"{it.reason}; {note}" if it.reason else note
        elif a.apply:
            _write_all(items, a.workers, stamp)
    finally:
        for t in [it.temp for it in items if it.temp and os.path.lexists(it.temp)]:
            out.leftovers.append(t)
            print(f"  a temporary file could not be removed (the next --apply removes it): {t}")
        _finish(items, report, a.apply, stamp)
    if held:
        msg = (f"{rewrites} planned write(s) change tags an earlier run wrote, "
               f"more than --max-rewrites {limit}")
        if a.apply:
            out.error = f"{msg}: nothing was written"
            print(f"ERROR: {msg}: nothing was written. Check what each one "
                  f"replaces (the report's reason), then run without "
                  f"--max-rewrites, after a backup: the masters made from those "
                  f"exports will be rebuilt.", file=sys.stderr)
            return EXIT_TOO_MANY_REWRITES
        out.warnings.append({"code": "too_many_rewrites", "count": rewrites, "limit": limit})
        print(f"WARNING: {msg}: with --apply and that limit nothing would be written.")
    return EXIT_FILE_ERRORS if any(it.action == "error" for it in items) else EXIT_OK


if __name__ == "__main__":
    # UTF-8 on both streams: a scheduled task sends them to one log file
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())
