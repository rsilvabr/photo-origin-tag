"""v0.10.0, a JPEG of _EXPORT\\JPG_only that is packed already is never tagged,
wherever jxl-photo put its JXL. The state table first (change it first, then the
code): each state is made in a hostile folder, simulated and applied. [old fails]
= seen to fail against v0.9.0. A JXL here is only its boxes: nobody decodes it."""

import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys

import pytest
from r1_help import between_plan_and_write, held, junction, refused, temps_below
from test_jpg_only import jpg_only, real_icc
from test_photo_origin_tag import (  # noqa: F401 - _isolated is an autouse fixture
    HAVE_CODECS,
    JXL_PHOTO,
    _isolated,
    export_of,
    hostile,
    make_jpeg,
    real,
    run,
    tags,
    touch,
)

import photo_origin_tag as pot

pytestmark = [real, pytest.mark.skipif(os.name != "nt", reason="Windows files")]


def box(kind, data=b""):
    return (8 + len(data)).to_bytes(4, "big") + kind + data


HEAD = box(b"JXL ", b"\r\n\x87\n") + box(b"ftyp", b"jxl \0\0\0\0jxl ")
PACKED = HEAD + box(b"jbrd", b"how the JPEG was") + box(b"jxlc", b"\xff\x0apicture")
MASTER = HEAD + box(b"Exif", b"\0" * 9) + box(b"jxlc", b"\xff\x0apicture")


def md5(path):
    return hashlib.md5(path.read_bytes()).hexdigest()


class Case:
    """A camera folder with one JPEG, `x`, in JPG_only\\AdobeRGB\\day 1."""

    def __init__(self, base):
        self.base, self.ex = base, base / "_EXPORT"
        self.only, self.jj = self.ex / "JPG_only", self.ex / "JXL_jpeg"
        touch(base / "a.NEF")
        self.x = jpg_only(base, "a", sub="AdobeRGB/day 1")
        self.holds, self.root = contextlib.nullcontext, base

    def jxl(self, folder, name=None, data=PACKED):
        p = folder / (name or self.x.stem + ".jxl")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def line(self, folder, of=None, name=None, form="{0}  {1}\n", head=b""):
        """checksums.md5 as jxl-photo writes it: the MD5 of the JPEG, the JXL's name;
        and the JXL's own, when that is there already."""
        name = name or self.x.stem + ".jxl"
        jxl = folder / name
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "checksums.md5", "ab") as f:
            f.write(head + form.format(md5(of or self.x), name).encode("utf-8"))
            if jxl.exists():
                f.write(form.format(md5(jxl), name + ".jxl-md5").encode("utf-8"))
        return folder / "checksums.md5"

    def twin(self, sub, name=None):
        """Another JPEG of the same name in another subfolder of JPG_only."""
        p = make_jpeg(self.only / sub / (name or self.x.name))
        p.write_bytes(p.read_bytes() + b"another picture")
        return p

    def hold(self, holds, *args, **kw):
        self.holds = lambda: holds(*args, **kw)
        self.root = self.x


def renamed(c):
    c.line(c.jj)
    c.jxl(c.jj)
    c.x = c.x.rename(c.x.with_name("a_other name.jpg"))


def accents(c):
    """One and the same name, its accent in one piece and in two."""
    c.x = c.x.rename(c.x.with_name("a_caf\u00e9.jpg"))
    c.jxl(c.jj, "a_cafe\u0301.jxl")


def accents_above(c):
    accents(c)
    (c.jj / "a_cafe\u0301.jxl").rename(c.base.parent / "a_cafe\u0301.jxl")


def edited(c, sub=""):
    c.jxl(c.jj / sub)
    c.line(c.jj / sub)
    c.x.write_bytes(c.x.read_bytes() + b"\0")


def anothers(c, to="sRGB", keep=True, line=True, now=PACKED):
    """The JXL of the JPEG of the same name in JPG_only\\sRGB, with its lines, in
    JXL_jpeg\\<to>. `now`: what the JXL is since."""
    t = c.twin("sRGB")
    c.jxl(c.jj / to)
    if line:
        c.line(c.jj / to, of=t)
    c.jxl(c.jj / to, data=now)
    if not keep:
        t.write_bytes(b"exported again")
        c.root = c.x


def original(c, to=None, line=True):
    """The camera's JPEG is named like the export, packed beside it, and kept."""
    cam = make_jpeg(c.base / (c.x.stem + ".JPG"))
    to = to or c.base
    c.jxl(to)
    if line:
        c.line(to, of=cam)


def of_raw(c, data):
    """The original has the export's very name, and a JXL of it lies beside."""
    touch(c.base / (c.x.stem + ".NEF"))
    c.jxl(c.base, data=data)


def of_the_jpegs(c):
    """md5sum over the JPEGs, by another program."""
    (c.x.parent / "checksums.md5").write_text(f"{md5(c.x)} *{c.x.name}\n", encoding="utf-8")


def away(c):
    there = c.base / "away"
    there.mkdir()
    junction(c.jj, there)
    there.rmdir()
    c.root = c.x


def by_junction(c):
    """JPG_only is a junction, and jxl-photo was given the real folder."""
    pool = c.base.parent / "pool" / "JPEGs"
    pool.parent.mkdir()
    c.only.rename(pool)
    junction(c.only, pool)
    c.jxl(pool.parent)


def in_circles(c):
    junction(c.only / "again", c.ex)
    junction(c.jj, c.ex)
    c.root = c.x                  # the walk that finds the exports goes round 63 times


UTF16 = "\ufeffd41d8cd98f00b204e9800998ecf8427e  a.jxl\r\n".encode("utf-16-le")
D = "AdobeRGB/day 1"
A, U, NO = "archived", "archive_unclear", ""
STATES = {
    # nothing of it anywhere
    "no-jxl": (lambda c: None, NO),
    "other-jxl": (lambda c: c.jxl(c.jj / D, "a_AdobeRGB_v11.jxl"), NO),
    "other-line": (lambda c: c.line(c.jj, of=c.twin("sRGB", "b.jpg"), name="b.jxl"), NO),
    # its name, in each place that a mode of jxl-photo gives it
    "mode-6": (lambda c: c.jxl(c.jj / D), A),
    "flat": (lambda c: c.jxl(c.jj), A),                                # the reported one
    "half-flat": (lambda c: c.jxl(c.jj / "AdobeRGB"), A),
    "mode-0-8": (lambda c: c.jxl(c.x.parent), A),
    "mode-1-3": (lambda c: c.jxl(c.x.parent / "converted_jxl"), A),
    "mode-2-jpg-only": (lambda c: c.jxl(c.only), A),
    "mode-2-export": (lambda c: c.jxl(c.ex), A),
    "mode-2-base-raw": (lambda c: of_raw(c, PACKED), A),
    # (beside the originals its name is the nearest one, and no original: review)
    "mode-2-base": (lambda c: c.jxl(c.base), "no_original"),
    "mode-2-year": (lambda c: c.jxl(c.base.parent), A),
    "mode-4": (lambda c: c.jxl(c.only / "AdobeRGB" / "day 1_JXL"), A),
    "mode-5": (lambda c: c.jxl(c.only / "AdobeRGB" / "JXL_jpeg"), A),
    "real-folder": (by_junction, A),
    # how it is written
    "letter-case": (lambda c: c.jxl(c.ex / "jxl_JPEG", "A_adobergb_V1.JXL"), A),
    "accents": (accents, A),
    "accents-above": (accents_above, A),
    # it speaks against it, but not enough
    "edited-since": (edited, U),
    "edited-mode-6": (lambda c: edited(c, D), U),
    # it holds no JPEG: not its own, but in its own place nothing is changed
    "master-flat": (lambda c: c.jxl(c.jj, data=MASTER), NO),
    "master-base": (lambda c: of_raw(c, MASTER), NO),
    "master-mode-6": (lambda c: c.jxl(c.jj / D, data=MASTER), U),
    # its MD5
    "renamed-since": (renamed, A),
    "line-only": (lambda c: c.line(c.jj / D), A),
    "line-own-folder": (lambda c: c.line(c.ex / "my archive" / "x"), A),
    "line-year": (lambda c: c.line(c.base.parent, name="z.jxl"), A),
    "line-old": (lambda c: (c.line(c.jj), c.line(c.jj, of=c.twin("s"))), A),
    "line-form": (lambda c: c.line(c.jj, form="{0} *{1}\r\n", head=b"\xef\xbb\xbf"), A),
    "line-glued": (lambda c: c.line(c.jj, head=b"0123456789abcdef"), A),
    "line-of-jpegs": (of_the_jpegs, NO),
    # another JPEG of its name
    "original": (original, NO),
    "original-year": (lambda c: original(c, c.base.parent), NO),
    "original-no-line": (lambda c: original(c, line=False), U),
    "twin-flat": (lambda c: anothers(c, ""), NO),
    "twin-flat-no-line": (lambda c: anothers(c, "", line=False), U),
    "twin-flat-changed": (lambda c: anothers(c, "", keep=False), U),
    "twin-flat-replaced": (lambda c: anothers(c, "", now=PACKED + box(b"xml ")), U),
    "twin-mode-6": (lambda c: anothers(c, D), U),
    "x-mode-6-twin": (lambda c: (c.twin("sRGB"), c.jxl(c.jj / D)), A),
    "twin-packed": (anothers, NO),
    "twin-changed": (lambda c: anothers(c, keep=False), U),
    "twin-no-line": (lambda c: (c.twin("sRGB"), c.jxl(c.jj / "sRGB")), U),
    "same-bytes": (lambda c: (shutil.copy2(c.x, c.twin("sRGB")), c.jxl(c.jj / "sRGB"),
                              c.line(c.jj / "sRGB")), A),
    # a JXL of its name in some other folder of _EXPORT
    "elsewhere-packed": (lambda c: c.jxl(c.ex / "my archive"), U),
    "elsewhere-master": (lambda c: c.jxl(c.ex / "16B_JXL", data=MASTER), NO),
    "elsewhere-bare": (lambda c: c.jxl(c.ex / "16B_JXL", data=b"\xff\x0apicture"), NO),
    "elsewhere-cut": (lambda c: c.jxl(c.ex / "16B_JXL", data=MASTER[:-3]), U),
    "elsewhere-empty": (lambda c: c.jxl(c.ex / "16B_JXL", data=b""), U),
    # cannot look
    "refused": (lambda c: (c.jxl(c.jj), c.hold(refused, c.jj, "(OI)(CI)(RD,RA,REA,X)")), U),
    "refused-other": (lambda c: (c.jxl(c.ex / "q" / "x"),
                                 c.hold(refused, c.ex / "q", "(OI)(CI)(RD,RA,REA,X)")), U),
    "away": (away, U),
    "in-circles": (in_circles, NO),
    "sums-locked": (lambda c: c.hold(held, c.line(c.jj, of=c.twin("s")), share=0), U),
    "sums-zeros": (lambda c: touch(c.jj / "checksums.md5").write_bytes(b"\0" * 60), U),
    "sums-utf16": (lambda c: touch(c.jj / "checksums.md5").write_bytes(UTF16), U),
}


def ask(c, tmp_path, *args):
    j = tmp_path / "r.json"
    with c.holds():
        rc = run(c.root, *args, "--json", j)
    rows = {r["path"]: r for r in json.loads(j.read_text("ascii"))["items"]}
    return rc, rows[str(c.x)]


@pytest.mark.parametrize("state", STATES)
def test_the_table_of_packed_jpegs(state, tmp_path, hostile):  # noqa: F811
    """[old fails] every state that is not told by the mirrored place."""
    make, code = STATES[state]
    left = {"": "write", "no_original": "review"}.get(code, "refuse")
    c = Case(tmp_path / hostile / "2025" / "01_Zf")
    make(c)
    before, date = c.x.read_bytes(), c.x.stat().st_mtime_ns
    rc, shown = ask(c, tmp_path)
    assert (rc, shown["action"], shown["code"]) == (0, left, code)
    rc, done = ask(c, tmp_path, "--apply")
    assert (rc, done["action"], done["code"]) == (0, left if code else "written", code)
    if code:
        assert done["reason"] == shown["reason"] != ""
        assert (c.x.read_bytes(), c.x.stat().st_mtime_ns) == (before, date)
    else:
        assert tags(c.x)[0] == [] and tags(c.x)[1].startswith("Source: ")
    assert temps_below(c.x.parent) == []


@pytest.fixture
def case(tmp_path, hostile):  # noqa: F811
    return Case(tmp_path / hostile / "2025" / "01_Zf")


def test_the_reason_names_the_place(case, tmp_path):
    """[old fails]"""
    j = case.jxl(case.jj)
    assert f"already archived, by its name: {j};" in ask(case, tmp_path)[1]["reason"]
    j.unlink()
    j = case.jxl(case.jj / D, data=MASTER)
    assert ask(case, tmp_path)[1]["reason"] == (
        f"its place in JXL_jpeg is taken by a JXL that was not made of it: {j}")
    j.unlink()
    line = case.line(case.jj)
    assert f"already archived: its MD5 is in {line};" in ask(case, tmp_path)[1]["reason"]
    line.unlink()
    j = case.jxl(case.jj / "other")
    assert f"cannot tell whether it is archived: {j} may be its JXL" == \
        ask(case, tmp_path)[1]["reason"]


def test_two_of_one_name_and_two_endings(case, tmp_path):
    """[old fails] x.jpg and x.jpeg go to one JXL: nobody can say whose it is."""
    other = case.x.with_suffix(".jpeg")
    shutil.copy2(case.x, other)
    case.jxl(case.jj)
    before = other.read_bytes(), case.x.read_bytes()
    assert ask(case, tmp_path, "--apply")[0] == 0
    assert before == (other.read_bytes(), case.x.read_bytes())


@pytest.mark.parametrize("what", ["jxl", "line"])
def test_packed_flat_while_the_run_goes(case, tmp_path, monkeypatch, what):
    """[old fails] between the plan and the write, and with the shown plan."""
    plan = tmp_path / "plan.json"
    assert run(case.base, "--json", plan) == 0
    before = case.x.read_bytes()
    pack = {"jxl": lambda: case.jxl(case.jj), "line": lambda: case.line(case.jj)}[what]
    with monkeypatch.context() as m:
        between_plan_and_write(m, pack)
        rc, r = ask(case, tmp_path, "--apply")
    assert (rc, r["action"], r["code"]) == (1, "error", "archived")
    j = tmp_path / "result.json"
    assert run("--apply", "--plan", plan, "--json", j) == 1
    r = json.loads(j.read_text("ascii"))["items"][0]
    assert (r["action"], r["code"]) == ("error", "changed")
    assert case.x.read_bytes() == before and temps_below(case.base) == []


def test_a_tagged_one_that_is_packed_stays_ok(case, tmp_path):
    assert ask(case, tmp_path, "--apply")[1]["action"] == "written"
    case.jxl(case.jj)
    case.line(case.jj)
    assert ask(case, tmp_path, "--apply")[1]["action"] == "ok"


def test_a_tiff_is_not_asked(case, tmp_path):
    """A master beside it is made anew: a TIFF is tagged as before."""
    case.x = export_of(case.base, "a", label="")
    case.jxl(case.x.parent)
    case.line(case.jj)
    assert ask(case, tmp_path, "--apply")[1]["action"] == "written"


def test_no_jpeg_is_read_when_there_is_no_line(case, tmp_path, monkeypatch):
    """What it costs: an MD5 only where a checksums.md5 is, once a run."""
    real_md5, read = pot._md5, []
    monkeypatch.setattr(pot, "_md5", lambda p: (read.append(str(p)), real_md5(p))[1])
    assert ask(case, tmp_path)[1]["action"] == "write"
    assert read == []
    case.line(case.jj, of=case.twin("sRGB", "b.jpg"), name="b.jxl")
    assert ask(case, tmp_path)[1]["action"] == "write"
    assert str(case.x) in read


# --------------------------------------------------- jxl-photo itself, if it is there
WHERE = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import jxl_jpeg_transcoder as t
jobs, out = json.loads(sys.stdin.read()), []
for x, mode, root in jobs:
    p = t.resolve_output_transcode(Path(x), mode, Path(root), False)
    out.append(str(p) if p else None)
print("ANSWER" + json.dumps(out))
"""


def jxl_photo(tmp_path, *args, **kw):
    env = dict(os.environ, JXLPHOTO_LOG_DIR=str(tmp_path / "_jxlogs"), JXLPHOTO_SETTINGS="",
               JXLPHOTO_NO_UPDATE_CHECK="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env, **kw)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    return r.stdout


beside = pytest.mark.skipif(not (JXL_PHOTO / "jxl_jpeg_transcoder.py").exists(),
                            reason="needs jxl-photo beside this repo")


@beside
@pytest.mark.parametrize("sub", [
    "", "AdobeRGB", "AdobeRGB/day 1", "web_JPEG", "x JPEG_a/JPEG", "Export_web/s/t",
    "_EXPORT_again/s"])
def test_every_place_that_jxl_photo_itself_names(tmp_path, hostile, sub):  # noqa: F811
    """All nine modes, given every folder from the JPEG's own up."""
    top = tmp_path / hostile
    c = Case(top / "Lightroom_Export" / "2025" / "01_Zf")
    c.x = jpg_only(c.base, "b", sub=sub)
    ups = [p for p in c.x.parents if p == top or top in p.parents]
    jobs = [(str(c.x), m, str(r)) for m in range(9) for r in ups]
    said = jxl_photo(tmp_path, "-c", WHERE, JXL_PHOTO, input=json.dumps(jobs))
    places = sorted(set(filter(None, json.loads(said.split("ANSWER")[1]))))
    assert len(places) > 8
    assert pot.archived(c.x) is None
    for p in map(type(c.x), places):
        new = [d for d in p.parents if not d.exists()]
        c.jxl(p.parent, p.name)
        stop = pot.archived(c.x)
        assert stop is not None and stop.code == "archived", p
        p.unlink()
        for d in new:
            d.rmdir()


@beside
@pytest.mark.skipif(not HAVE_CODECS, reason="needs cjxl and djxl")
@pytest.mark.parametrize("sub", ["", "AdobeRGB"])
def test_packed_flat_by_jxl_photo_and_then_asked(tmp_path, hostile, sub):  # noqa: F811
    """[old fails for AdobeRGB] packed, not tagged, and jxl-photo's next run has nothing to do."""
    base = tmp_path / hostile / "01_Zf"
    touch(base / "a.NEF")
    p = jpg_only(base, "a", sub=sub, icc=real_icc())
    before = p.read_bytes()
    pack = (JXL_PHOTO / "jxl_jpeg_transcoder.py", p.parent, base / "_EXPORT" / "JXL_jpeg",
            "--mode", "0", "--sync")
    jxl_photo(tmp_path, *pack)
    jxl = base / "_EXPORT" / "JXL_jpeg" / f"{p.stem}.jxl"
    assert jxl.exists()
    assert md5(p) in (jxl.parent / "checksums.md5").read_text("utf-8")
    made = jxl.read_bytes()
    assert run(base, "--apply") == 0
    assert p.read_bytes() == before
    jxl_photo(tmp_path, *pack)
    assert jxl.read_bytes() == made and pot._holds_a_jpeg(jxl) is True


@beside
@pytest.mark.skipif(not HAVE_CODECS, reason="needs cjxl and djxl")
@pytest.mark.parametrize("first, mode, where", [
    ("", "8", ""), ("_EXPORT/JPG_only", "6", "_EXPORT"), ("_EXPORT/JPG_only", "8", "_EXPORT")])
def test_another_photo_packed_by_jxl_photo(tmp_path, hostile, first, mode, where):  # noqa: F811
    """The camera's JPEG, or a first version, packed and kept: a new export of the
    same name is tagged, and what was packed before stays what it was."""
    base = tmp_path / hostile / "01_Zf"
    packed = make_jpeg(base / first / "a.jpg", icc=real_icc())
    if first:
        touch(base / "a.NEF")
    jxl_photo(tmp_path, JXL_PHOTO / "jxl_jpeg_transcoder.py", base / where, "--mode", mode,
              "--force-transcode")
    assert len(list(base.rglob("*.jxl"))) == 1
    p = jpg_only(base, "a", sub="sRGB", name="a.jpg", icc=real_icc())
    before = packed.read_bytes()
    assert run(base, "--apply") == 0
    assert tags(p)[1].startswith("Source: ") and packed.read_bytes() == before
