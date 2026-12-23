"""v0.9.0, what the check of the first pass found (AI_tools/261223_R1_checker_report.md).
Real exiftool, hostile folders. [dev1 fails] = seen to fail against v0.9.0-dev1."""

import json
import os

import numpy as np
import pytest
import tifffile
from r1_help import after_the_copy, junction, refused
from test_jpg_only import jpg_only
from test_photo_origin_tag import (  # noqa: F401 - _isolated is an autouse fixture
    HOSTILE,
    _isolated,
    export_of,
    hostile,
    make_jpeg,
    real,
    run,
    set_tags,
    tags,
    touch,
)
from test_r1_cannot_tell import GOOD_XMP

import photo_origin_tag as pot

pytestmark = [real, pytest.mark.skipif(os.name != "nt", reason="Windows files")]
TAGGED = (["jxlphoto-origin:jpeg"], "Source: JPEG, no color profile")


@pytest.fixture
def base(tmp_path, hostile):  # noqa: F811
    return tmp_path / hostile / "01_Zf"


def go(tmp_path, *args):
    j = tmp_path / "r.json"
    rc = run(*args, "--json", j)
    return rc, json.loads(j.read_text("ascii"))


def one(tmp_path, *args):
    rc, doc = go(tmp_path, *args)
    assert len(doc["items"]) == 1, doc["items"]
    return rc, doc["items"][0]


def two_pages(path, *packets):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tifffile.TiffWriter(path) as t:
        for p in packets or (None, None):
            t.write(np.zeros((16, 16, 3), np.uint16), photometric="rgb", metadata=None,
                    extratags=[(700, 1, len(p), p, True)] if p else [])
    return path


# ------------------------------------------------- B1: the same tag on two pages
@pytest.mark.parametrize("ov", [False, True], ids=["rules", "override"])
def test_a_comment_on_both_pages_is_still_the_owners(base, tmp_path, ov):
    """[dev1 fails] the comment of page 1 was not seen, and replaced."""
    make_jpeg(base / "a.JPG")
    p = two_pages(base / "_EXPORT" / "a_v1.tif")
    set_tags(p, "-IFD0:XPComment=my own note", "-IFD1:XPComment=second page")
    f = tmp_path / "ov.csv"
    f.write_text("path,origin\n" + (f"{p},jpeg\n" if ov else ""), encoding="utf-8")
    before = p.read_bytes()
    for args in ((), ("--apply",)):
        rc, r = one(tmp_path, base, "--overrides", f, *args)
        assert (rc, r["action"], r["code"]) == (0, "refuse", "comment")
        assert "my own note" in r["reason"]
    assert p.read_bytes() == before


def test_a_comment_on_page_2_only_does_not_write_every_run(base, tmp_path):
    """[dev1 fails] the tagger never knew its own comment again."""
    make_jpeg(base / "a.JPG")
    p = two_pages(base / "_EXPORT" / "a_v1.tif")
    set_tags(p, "-IFD1:XPComment=second page")
    assert one(tmp_path, base, "--apply")[1]["action"] == "written"
    assert tags(p) == TAGGED and pot.all_tags(p)["IFD1:XPComment"] == "second page"
    before = p.read_bytes(), p.stat().st_mtime_ns
    assert one(tmp_path, base, "--apply")[1]["action"] == "ok"
    assert (p.read_bytes(), p.stat().st_mtime_ns) == before


def test_an_export_with_xmp_on_both_pages_is_tagged(base, tmp_path):
    """[dev1 fails] "the XMP changed", exit 1 in every run."""
    make_jpeg(base / "a.JPG")
    p = two_pages(base / "_EXPORT" / "a_v1.tif", GOOD_XMP % b"", GOOD_XMP % b"")
    assert one(tmp_path, base, "--apply")[1]["action"] == "written"
    assert tags(p) == TAGGED and pot.all_tags(p)["XMP-dc:Rights"] == "me"
    assert one(tmp_path, base, "--apply")[1]["action"] == "ok"


def test_two_pages_that_say_different_things_are_refused(base, tmp_path):
    """[dev1 fails] only page 2 was asked."""
    def rel(s):
        return GOOD_XMP % (b"<dc:relation><rdf:Bag><rdf:li>%s</rdf:li></rdf:Bag></dc:relation>" % s)
    make_jpeg(base / "a.JPG")
    p = two_pages(base / "_EXPORT" / "a_v1.tif", rel(b"jxlphoto-src:01"), rel(b"mine"))
    before = p.read_bytes()
    for args in ((), ("--apply",)):
        rc, r = one(tmp_path, base, *args)
        assert (rc, r["action"], r["code"]) == (0, "refuse", "xmp")
        assert "XMP-dc:Relation is there twice" in r["reason"]
    assert p.read_bytes() == before


# ------------------------------------------------- B2: an _EXPORT of two names
@pytest.fixture
def two_names(base, request):
    """Shoot\\_EXPORT is also <other>\\_EXPORT, a junction."""
    other = base / getattr(request, "param", "Album")
    other.mkdir(parents=True)
    make_jpeg(base / "Shoot" / "a.JPG")
    p = export_of(base / "Shoot", "a")
    junction(other / "_EXPORT", base / "Shoot" / "_EXPORT")
    yield other, p, other / p.relative_to(base / "Shoot")
    if os.path.lexists(other / "_EXPORT"):
        os.rmdir(other / "_EXPORT")


@pytest.mark.parametrize("two_names", ["Album", "Zlbum"], indirect=True)
def test_two_names_with_originals_of_their_own_decide_nothing(base, tmp_path, two_names):
    """[dev1 fails] the first name in the alphabet decided, and the other was
    not in the report."""
    other, p, q = two_names
    touch(other / "a.NEF")
    before = p.read_bytes()
    for args in ((), ("--apply",)):
        rc, doc = go(tmp_path, base, *args)
        rows = {r["path"]: r for r in doc["items"]}
        assert rc == 0 and set(rows) == {str(p), str(q)}
        assert {(r["action"], r["code"]) for r in rows.values()} == {("review", "other_name")}
        assert str(q) in rows[str(p)]["reason"] and str(p) in rows[str(q)]["reason"]
    assert p.read_bytes() == before
    ov = tmp_path / "ov.csv"
    ov.write_text(f"path,origin\n{p},jpeg\n", encoding="utf-8")
    rc, doc = go(tmp_path, base, "--apply", "--overrides", ov)
    assert rc == 0 and tags(p) == TAGGED


@pytest.mark.parametrize("two_names", ["Album", "Zlbum"], indirect=True)
def test_the_only_name_with_originals_decides(base, tmp_path, two_names):
    _, p, q = two_names
    rc, doc = go(tmp_path, base, "--apply")
    assert rc == 0 and tags(p) == TAGGED
    assert {r["path"]: (r["action"], r["code"]) for r in doc["items"]} == \
        {str(p): ("written", ""), str(q): ("review", "no_original")}


def test_a_line_that_names_the_export_by_another_path(base, tmp_path, two_names):
    """[dev1 fails] the line did not match, and the rule decided."""
    other, p, q = two_names
    ov = tmp_path / "ov.csv"
    for line in (q, other / "_EXPORT"):
        ov.write_text(f"path,origin\n{line},raw\n", encoding="utf-8")
        rc, r = one(tmp_path, base / "Shoot", "--apply", "--overrides", ov)
        assert (rc, r["action"], r["code"]) == (0, "review", "other_name")
        assert "line 2" in r["reason"]
    assert tags(p) == ([], None)


# --------------------------------------- minor 1: everything, before every try
@pytest.mark.parametrize("what", ["raw", "archive"])
def test_the_originals_and_the_archive_are_asked_before_every_try(
        base, tmp_path, monkeypatch, what):
    """[dev1 fails] only the export was: tagged as JPEG beside a new RAW."""
    if what == "raw":
        make_jpeg(base / "a.JPG")
        p, new, code = export_of(base, "a"), base / "a.NEF", "originals_changed"
    else:
        touch(base / "DSC_0001.NEF")
        p = jpg_only(base)
        new, code = base / "_EXPORT" / pot.JPG_ARCHIVE_FOLDER / f"{p.stem}.jxl", "archived"
    before = p.read_bytes()
    real_replace, refusals = os.replace, []

    def viewer(a, b):
        if b == p and not refusals:
            refusals.append(touch(new))
            raise PermissionError(13, "in use")
        return real_replace(a, b)
    monkeypatch.setattr(pot.os, "replace", viewer)
    rc, r = one(tmp_path, base, "--apply")
    assert (rc, r["action"], r["code"]) == (1, "error", code)
    assert refusals and p.read_bytes() == before


# --------------------------------------------------------- minor 2: a stop
def test_a_stop_ends_exiftool_before_its_copy_is_deleted(base, monkeypatch):
    """[dev1 fails] it went on writing, and on Python 3.14 the copy stayed."""
    make_jpeg(base / "a.JPG")
    export_of(base, "a")
    real_send, real_drop, seen = pot.ExifToolProcess.run, pot._drop, []

    def stop(self, args, timeout=0):
        if "-o" not in args:
            return real_send(self, args, 60)
        seen.append(self.p)
        raise KeyboardInterrupt
    monkeypatch.setattr(pot.ExifToolProcess, "run", stop)
    monkeypatch.setattr(pot, "_drop", lambda t: (seen.append(seen[0].poll()), real_drop(t))[1])
    assert run(base, "--apply") == pot.EXIT_ABORTED
    assert seen[1] is not None, "exiftool still runs"


def test_a_copy_that_cannot_be_deleted_is_named(base, tmp_path, monkeypatch, capsys):
    """[dev1 fails] leftovers: []."""
    make_jpeg(base / "a.JPG")
    p = export_of(base, "a")
    real_unlink = os.unlink

    def refuse(f, *a, **kw):
        if pot.TEMP_MARK in str(f):
            raise PermissionError(13, "in use")
        return real_unlink(f, *a, **kw)

    def stop():
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        after_the_copy(m, stop)
        m.setattr(pot.os, "unlink", refuse)
        rc, doc = go(tmp_path, base, "--apply")
    left = list(p.parent.glob(f"*{pot.TEMP_MARK}*"))
    assert rc == 3 and len(left) == 1 and doc["leftovers"] == [str(left[0])]
    assert str(left[0]) in capsys.readouterr().out
    assert go(tmp_path, base, "--apply")[1]["leftovers"] == [] and not left[0].exists()


# ------------------------------------------ minor 3: how a path is spelled
def respell(tmp_path, plan, change):
    doc = json.loads(plan.read_text("ascii"))
    doc["items"][0]["path"] = change(doc["items"][0]["path"])
    plan.write_text(json.dumps(doc), encoding="utf-8")


def test_a_plan_never_renames_a_photo(base, tmp_path):
    """[dev1 fails] DSC_1_v1.tif became dsc_1_V1.TIF."""
    make_jpeg(base / "DSC_1.JPG")
    p = export_of(base, "DSC_1")
    plan = tmp_path / "plan.json"
    assert run(base, "--json", plan) == 0
    respell(tmp_path, plan, lambda s: s[:-len(p.name)] + p.name.swapcase())
    rc, r = one(tmp_path, "--apply", "--plan", plan)
    assert (rc, r["action"], r["code"]) == (1, "error", "changed")
    assert os.listdir(p.parent) == [p.name] and tags(p) == ([], None)


def test_a_file_named_by_hand_keeps_its_name(base, tmp_path):
    """[dev1 fails] so did a single file on the command line, also in v0.8.0."""
    make_jpeg(base / "DSC_1.JPG")
    p = export_of(base, "DSC_1")
    rc, r = one(tmp_path, p.with_name(p.name.swapcase()), "--apply")
    assert (rc, r["path"]) == (0, str(p))
    assert os.listdir(p.parent) == [p.name] and tags(p) == TAGGED
    assert pot.listed_name(p.with_name("DSC_1~1.TIF"), [p.name]) is None


def test_a_plan_by_another_path_does_not_pass_the_overrides_by(base, tmp_path):
    """[dev1 fails] RAW was written where the line says JPEG."""
    touch(base / "a.NEF")
    p = export_of(base, "a", "")
    plan, ov = tmp_path / "plan.json", tmp_path / "ov.csv"
    assert run(base, "--json", plan) == 0
    respell(tmp_path, plan, lambda s: "\\\\?\\" + s)
    ov.write_text(f"path,origin\n{base},jpeg\n", encoding="utf-8")
    rc, r = one(tmp_path, "--apply", "--plan", plan, "--overrides", ov)
    assert (rc, r["action"]) == (1, "error") and "another path" in r["reason"]
    assert tags(p) == ([], None)


def test_a_file_named_by_hand_in_a_folder_that_cannot_be_listed(base, capsys):
    make_jpeg(base / "a.JPG")
    p = export_of(base, "a")
    with refused(p.parent):
        assert run(p, "--apply") == pot.EXIT_USAGE
    assert "cannot be listed" in capsys.readouterr().err and tags(p) == ([], None)


# -------------------------------------------- a folder Windows always refuses
def test_a_refused_folder_without_exports_is_a_warning(base, tmp_path, capsys):
    """[dev1 fails] exit 1 in every run over a whole drive."""
    make_jpeg(base / "a.JPG")
    p = export_of(base, "a")
    shut = base / "found.000"
    shut.mkdir()
    with refused(shut):
        rc, doc = go(tmp_path, base, "--apply")
    assert rc == 0 and tags(p) == TAGGED
    assert [(r["path"], r["action"], r["code"]) for r in doc["items"]][1:] == \
        [(str(shut), "skip", "folder")]
    assert doc["warnings"] == [{"code": "folder", "path": str(shut)}]
    out = capsys.readouterr().out
    assert "WARNING: this folder could not be looked into" in out and str(shut) in out


@pytest.mark.parametrize("code", [59, 21, 1117, 23], ids=["network", "not ready", "I/O", "CRC"])
def test_a_folder_that_fails_for_a_moment_is_an_error(base, tmp_path, monkeypatch, code):
    """[dev2 fails] exit 0, and nobody heard of the exports two levels below."""
    root, year = base, base / "2025"
    make_jpeg(year / "0412_Park" / "a.JPG")
    p = export_of(year / "0412_Park", "a")
    real_scandir = os.scandir

    def fails_once(path="."):
        if os.path.normcase(os.fspath(path)) == os.path.normcase(year):
            monkeypatch.setattr(os, "scandir", real_scandir)
            raise OSError(22, "it failed", str(year), code)
        return real_scandir(path)
    monkeypatch.setattr(os, "scandir", fails_once)
    rc, doc = go(tmp_path, root, "--apply")
    assert rc == 1 and [(r["path"], r["action"], r["code"]) for r in doc["items"]] == \
        [(str(year), "error", "folder")]
    assert tags(p) == ([], None)


def test_a_shoot_on_a_disk_that_is_away_is_an_error(base, tmp_path):
    """[dev2 fails] the folder is a junction, and what it points to is not there."""
    make_jpeg(base / "a.JPG")
    p = export_of(base, "a")
    away = tmp_path / "away"
    away.mkdir()
    junction(base / "0412_Park", away)
    away.rmdir()
    rc, doc = go(tmp_path, base, "--apply")
    assert rc == 1 and tags(p) == TAGGED
    assert [(r["path"], r["action"], r["code"]) for r in doc["items"]][1:] == \
        [(str(base / "0412_Park"), "error", "folder")]


@pytest.mark.parametrize("where", ["_EXPORT/TIFF16", "_EXPORT", ".", "camera"])
def test_a_refused_folder_that_may_hold_exports_is_an_error(base, tmp_path, where):
    root = base
    make_jpeg(base / "camera" / "a.JPG")
    p = export_of(base / "camera", "a")
    shut = base / "camera" if where == "camera" else base / "camera" / where
    if where == ".":
        root = shut                                  # the ROOT itself
    with refused(shut):
        rc, r = one(tmp_path, root, "--apply")
    assert (rc, r["action"], r["code"]) == (1, "error", "folder")
    assert tags(p) == ([], None)
