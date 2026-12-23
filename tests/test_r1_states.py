"""v0.9.0, the state table of AI_tools/261223_R1_plan.md, section 2, as one
test: each state is made in a hostile folder, simulated and applied. What the
simulation shows is what --apply does, but for the states that only the write
can see (cut, a picture below a page, open in another program). Nothing but a
`written` export changes a byte or its date."""

import contextlib
import json
import os

import numpy as np
import pytest
import tifffile
from r1_help import held, refused
from test_audit_fixes import CRD
from test_jpg_only import jpg_only
from test_photo_origin_tag import (  # noqa: F401 - _isolated is an autouse fixture
    HOSTILE,
    _isolated,
    export_of,
    hostile,
    make_icc,
    make_jpeg,
    make_tiff,
    real,
    run,
    set_tags,
    touch,
)

import photo_origin_tag as pot

pytestmark = [real, pytest.mark.skipif(os.name != "nt", reason="Windows files")]
ADOBE = "Source: JPEG, Adobe RGB (1998)"


class Case:
    """A camera folder to put one state into. `x` is the export."""

    def __init__(self, base, tmp_path):
        self.base, self.tmp_path = base, tmp_path
        self.args, self.root = [], None
        self.holds = contextlib.nullcontext      # what another program does meanwhile

    def orig(self, *exts):
        for e in exts:
            if e == "jpg":
                make_jpeg(self.base / "a.JPG", icc=make_icc("Adobe RGB (1998)"))
            elif e in ("tif", "tif8"):
                make_tiff(self.base / "a.TIF", bits=8 if e == "tif8" else 16, icc=False)
            else:
                touch(self.base / f"a.{e}")
        return self

    def export(self, *tag_args, label=""):
        self.x = export_of(self.base, "a", label)
        if tag_args:
            set_tags(self.x, *tag_args)
        return self

    def pages(self, n=1, **kw):
        self.x = self.base / "_EXPORT" / "a_v1.tif"
        self.x.parent.mkdir(parents=True)
        a = np.random.default_rng(3).integers(0, 65535, (32, 48, 3), np.uint16)
        with tifffile.TiffWriter(self.x, bigtiff=kw.pop("big", False)) as t:
            for _ in range(n):
                t.write(a, photometric="rgb", metadata=None, **kw)
            if kw.get("subifds"):
                t.write(a[::2, ::2], photometric="rgb", metadata=None, subfiletype=1)
        return self

    def web(self):
        self.x = jpg_only(self.base, stem="a")
        return self

    def override(self, origin, path=None):
        ov = self.tmp_path / "ov.csv"
        ov.write_text(f"path,origin\n{path or self.x},{origin}\n", encoding="utf-8")
        self.args = ["--overrides", ov]
        return self

    def hold(self, holds, *args, **kw):
        self.holds = lambda: holds(*args, **kw)
        return self


TRACE = "-ExifIFD:SubjectDistance=3.5"
OK_COMMENT, OK_TOKEN = f"-IFD0:XPComment={ADOBE}", "-XMP-dc:Relation+=jxlphoto-origin:jpeg"


def cut(c):
    c.orig("jpg").pages()
    c.x.write_bytes(c.x.read_bytes()[:-2000])


def not_a_tiff(c):
    c.orig("jpg").pages()
    c.x.write_bytes(b"")


def read_only(c):
    c.orig("jpg").export()
    os.chmod(c.x, 0o444)


def hard_link(c):
    c.orig("jpg").export()
    os.link(c.x, c.base / "elsewhere.bin")


def archive(c):
    c.orig("nef").web()
    touch(c.base / "_EXPORT" / pot.JPG_ARCHIVE_FOLDER / (c.x.stem + ".jxl"))


def archive_unclear(c):
    archive(c)
    c.hold(refused, c.base / "_EXPORT" / pot.JPG_ARCHIVE_FOLDER, "(OI)(CI)(RD,RA,REA,X)")
    c.root = c.x


def damaged_xmp(c):
    c.orig("jpg").pages(extratags=[(700, 1, 40, b"\1rubbish!" * 4 + b"12345678", True)])


def folder_unlisted(c):
    c.orig("nef").export()
    c.hold(refused, c.base)
    c.root = c.x


def lock(ext):
    def make(c):
        c.hold(held, c.base / f"a.{ext}", share=0)
    return make


# state: (how it is made, shown, done, code, exit of the simulation, of --apply)
W, REV, REF, ERR = "write", "review", "refuse", "error"
STATES = {
    # 2a. the export
    "locked": (lambda c: c.orig("jpg").export().hold(held, c.x, share=0),
               ERR, ERR, "unreadable", 1, 1),
    "empty": (not_a_tiff, ERR, ERR, "unreadable", 1, 1),
    "no-decision": (lambda c: c.export(), REV, REV, "no_original", 0, 0),
    "no-decision-tagged": (lambda c: c.export(OK_COMMENT), REV, REV, "no_original", 0, 0),
    "mark": (lambda c: c.orig("jpg").export("-XMP-dc:Relation+=jxlphoto-src:01"),
             "skip", "skip", "mark", 0, 0),
    "tagged": (lambda c: c.orig("jpg").export(OK_COMMENT, OK_TOKEN), "ok", "ok", "", 0, 0),
    "tagged-other-profile": (
        lambda c: c.orig("jpg").export("-IFD0:XPComment=Source: JPEG", OK_TOKEN),
        W, "written", "", 0, 0),
    "tagged-other-origin": (lambda c: c.orig("jpg").export("-IFD0:XPComment=Source: RAW"),
                            REF, REF, "other_origin", 0, 0),
    "token-other-origin": (
        lambda c: c.orig("jpg").export("-XMP-dc:Relation+=jxlphoto-origin:tiff8"),
        REF, REF, "other_origin", 0, 0),
    "tagged-other-origin-override": (
        lambda c: c.orig("jpg").export("-IFD0:XPComment=Source: RAW").override("jpeg"),
        W, "written", "", 0, 0),
    "comment": (lambda c: c.orig("jpg").export("-IFD0:XPComment=0").override("jpeg"),
                REF, REF, "comment", 0, 0),
    "archived": (archive, REF, REF, "archived", 0, 0),
    "archive-unclear": (archive_unclear, REF, REF, "archive_unclear", 0, 0),
    "xmp": (damaged_xmp, REF, REF, "xmp", 0, 0),
    "read-only": (read_only, REF, REF, "read_only", 0, 0),
    "bigtiff": (lambda c: c.orig("jpg").pages(big=True), REF, REF, "bigtiff", 0, 0),
    "new": (lambda c: c.orig("jpg").export(), W, "written", "", 0, 0),
    "new-jpg-only": (lambda c: c.orig("nef").web(), W, "written", "", 0, 0),
    "new-2-pages": (lambda c: c.orig("jpg").pages(2), W, "written", "", 0, 0),
    "new-5-pages": (lambda c: c.orig("jpg").pages(5), W, "written", "", 0, 0),
    "sub-ifd": (lambda c: c.orig("jpg").pages(subifds=1), W, ERR, "check", 0, 1),
    "cut": (cut, W, ERR, "check", 0, 1),
    "hard-link": (hard_link, W, "written", "", 0, 0),
    "viewer": (lambda c: c.orig("jpg").export().hold(held, c.x),
               W, ERR, "open_elsewhere", 0, 1),
    # 2b. the originals
    "override": (lambda c: c.orig("nef").export().override("tiff8"), W, "written", "", 0, 0),
    "override-folder-gone": (
        lambda c: c.orig("nef").export().override("raw", c.base / "old" / "a.tif"),
        None, None, "", 2, 2),
    "override-file-gone": (
        lambda c: c.orig("nef").export().override("jpeg", c.base / "old.tif"),
        W, "written", "", 0, 0),
    "folder-unlisted": (folder_unlisted, ERR, ERR, "folder", 1, 1),
    "sidecar": (lambda c: c.orig("xmp").export(), REV, REV, "no_original", 0, 0),
    "raw": (lambda c: c.orig("nef").export(), W, "written", "", 0, 0),
    "raw-green": (lambda c: c.orig("nef").export(label="Green"),
                  REV, REV, "label_contradicts", 0, 0),
    "raw-heif": (lambda c: c.orig("nef", "hif").export(), REV, REV, "needs_label", 0, 0),
    "raw-heif-blue": (lambda c: c.orig("dng", "heic").export(label="Blue"),
                      W, "written", "", 0, 0),
    "jpeg-blue": (lambda c: c.orig("jpg").export(label="Blue"),
                  REV, REV, "label_contradicts", 0, 0),
    "jpeg-trace-in-both": (lambda c: (c.orig("jpg").export(TRACE),
                                      set_tags(c.base / "a.JPG", TRACE)),
                           W, "written", "", 0, 0),
    "jpeg-trace-not-in-it": (lambda c: c.orig("jpg").export(TRACE, label="Green"),
                             REV, REV, "trace_unclear", 0, 0),
    "jpeg-trace-locked": (lambda c: (c.orig("jpg").export(TRACE), lock("JPG")(c)),
                          REV, REV, "jpeg_unreadable", 0, 0),
    "pair-trace": (lambda c: c.orig("nef", "jpg").export(TRACE), W, "written", "", 0, 0),
    "pair-trace-green": (lambda c: c.orig("nef", "jpg").export(TRACE, label="Green"),
                         REV, REV, "label_contradicts", 0, 0),
    "pair-trace-in-both": (lambda c: (c.orig("nef", "jpg").export(CRD),
                                      set_tags(c.base / "a.JPG", CRD)),
                           REV, REV, "needs_label", 0, 0),
    "pair-trace-locked": (lambda c: (c.orig("nef", "jpg").export(TRACE), lock("JPG")(c)),
                          REV, REV, "jpeg_unreadable", 0, 0),
    "pair-trace-locked-blue": (
        lambda c: (c.orig("nef", "jpg").export(TRACE, label="Blue"), lock("JPG")(c)),
        W, "written", "", 0, 0),
    "pair-no-trace": (lambda c: c.orig("nef", "jpg").export(), REV, REV, "needs_label", 0, 0),
    "pair-no-trace-green": (lambda c: c.orig("nef", "jpg").export(label="Green"),
                            W, "written", "", 0, 0),
    "other-pair": (lambda c: c.orig("raf", "jpg").export(), REV, REV, "needs_label", 0, 0),
    "other-pair-blue": (lambda c: c.orig("orf", "tif").export(label="Blue"),
                        W, "written", "", 0, 0),
    "three-kinds": (lambda c: c.orig("raf", "jpg", "tif").export(label="Blue"),
                    REV, REV, "mix", 0, 0),
    "jpeg-tiff": (lambda c: c.orig("jpg", "tif").export(), REV, REV, "mix", 0, 0),
    "tiff": (lambda c: c.orig("tif8").export(), W, "written", "", 0, 0),
    "tiff-locked": (lambda c: (c.orig("tif").export(), lock("TIF")(c)),
                    REV, REV, "depth", 0, 0),
    "jpeg-locked": (lambda c: (c.orig("jpg").export(), lock("JPG")(c)),
                    ERR, ERR, "original_open", 1, 1),
    "jpeg-unparsable": (lambda c: (c.export(), touch(c.base / "a.JPG")),
                        W, "written", "", 0, 0),
}


@pytest.mark.parametrize("state", STATES)
def test_the_state_table(state, tmp_path, hostile):  # noqa: F811
    make, shown, done, code, exit_shown, exit_done = STATES[state]
    c = Case(tmp_path / hostile / "01_Zf", tmp_path)
    c.base.mkdir(parents=True)
    make(c)
    st = c.x.stat()
    j = tmp_path / "r.json"

    def go(*args):
        with c.holds():
            rc = run(c.root or c.base.parent, *c.args, "--json", j, *args)
        return rc, json.loads(j.read_text("ascii"))["items"]

    before = c.x.read_bytes()
    rc, rows = go()
    assert rc == exit_shown, rows
    if shown is None:
        assert rows == []
    else:
        assert [(r["action"], r["code"]) for r in rows] == [(shown, "" if shown == W else code)]
        assert rows[0]["reason"] or shown == W
    assert c.x.read_bytes() == before                    # a simulation

    rc, applied = go("--apply")
    assert rc == exit_done, applied
    if done is not None:
        assert [(r["action"], r["code"]) for r in applied] == [(done, code)]
        if shown != W:                                   # shown = done, word for word
            for r in (*rows, *applied):
                r.pop("seen")                            # icacls moves the change time
            assert applied == rows
        elif done == "written":
            assert applied == [{**rows[0], "action": "written"}]
    now = c.x.stat()
    if done == "written":
        assert c.x.read_bytes() != before and now.st_mtime_ns != st.st_mtime_ns
    else:
        assert c.x.read_bytes() == before
        assert (now.st_mtime_ns, now.st_ino) == (st.st_mtime_ns, st.st_ino)
    assert not list(c.base.rglob(f"*{pot.TEMP_MARK}*"))
