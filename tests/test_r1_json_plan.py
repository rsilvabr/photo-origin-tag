"""v0.9.0, what another program (a window) needs: --json, --apply --plan,
--version, PHOTO_ORIGIN_TAG_EXIFTOOL (section 4 of AI_tools/261223_R1_plan.md).
Real exiftool, hostile folders."""

import csv
import json
import os
import re
import shutil
import subprocess
import sys

import pytest
from r1_help import (
    after_the_copy,
    between_plan_and_write,
    flip_in_place,
    keep_date,
    temps_below,
)
from test_photo_origin_tag import (  # noqa: F401 - _isolated is an autouse fixture
    HOSTILE,
    REPO,
    _isolated,
    export_of,
    hostile,
    make_jpeg,
    real,
    report_rows,
    run,
    set_tags,
    tags,
    touch,
)

import photo_origin_tag as pot

pytestmark = real
TAGGED = (["jxlphoto-origin:jpeg"], "Source: JPEG, no color profile")


@pytest.fixture
def shown(tmp_path, hostile):  # noqa: F811
    """Three new exports, a simulation of them, and its JSON."""
    base = tmp_path / hostile / "01_Zf"
    out = []
    for s in ("DSC_0001", "DSC_0002", "DSC_0003"):
        make_jpeg(base / f"{s}.JPG")
        out.append(export_of(base, s))
    plan = tmp_path / hostile / "plan of today.json"
    assert run(base, "--json", plan) == 0
    return base, out, plan


def read(path):
    return json.loads(path.read_text(encoding="ascii"))


def edit(plan, change):
    doc = read(plan)
    change(doc)
    plan.write_text(json.dumps(doc), encoding="utf-8")


def apply(plan, *args):
    return run("--apply", "--plan", plan, *args)


# ------------------------------------------------------------ --version, exiftool
def test_version_needs_nothing_else(capsys, monkeypatch):
    monkeypatch.setenv("PHOTO_ORIGIN_TAG_EXIFTOOL", "not there")
    with pytest.raises(SystemExit) as e:
        run("--version")
    assert e.value.code == 0
    assert capsys.readouterr().out == f"photo-origin-tag {pot.VERSION}\n"
    text = (REPO / "photo_origin_tag.py").read_text(encoding="utf-8")
    assert re.findall(r'(?m)^VERSION = "([^"]+)"$', text) == [pot.VERSION]


def test_the_variable_names_another_exiftool(shown, monkeypatch, capsys):
    base, exports, _ = shown
    monkeypatch.setenv("PHOTO_ORIGIN_TAG_EXIFTOOL", r"Z:\nowhere\exiftool.exe")
    assert run(base, "--apply") == pot.EXIT_USAGE
    assert r"Z:\nowhere\exiftool.exe" in capsys.readouterr().err
    monkeypatch.setenv("PHOTO_ORIGIN_TAG_EXIFTOOL", shutil.which("exiftool"))
    monkeypatch.setattr(pot, "EXIFTOOL", "not this one")
    assert run(base, "--apply") == 0
    assert all(tags(p) == TAGGED for p in exports)


# ------------------------------------------------------------------------ --json
def test_the_json_says_what_the_report_says(shown, tmp_path):
    base, exports, plan = shown
    touch(base / "DSC_0009.xmp")
    orphan = export_of(base, "DSC_0009")
    assert run(base, "--json", plan, "--trio-blue-raw") == 0
    doc = read(plan)
    items = doc.pop("items")
    assert doc == {"program": "photo-origin-tag", "version": pot.VERSION, "format": 1,
                   "apply": False, "exit": 0, "error": "", "can_write": True,
                   "cannot_write_why": "", "options": {"trio_blue_raw": True},
                   "warnings": [], "leftovers": []}
    with open(max((tmp_path / "_logs").glob("*_report.csv")), encoding="utf-8-sig") as f:
        report = list(csv.DictReader(f))
    shared = ("path", "action", "origin", "decided_by", "reason", "label", "original", "profile")
    assert [{k: i[k] for k in shared} for i in items] == \
        [{k: r[k] for k in shared} for r in report]
    first = items[0]
    assert first == {**first, "path": str(exports[0]), "action": "write", "code": "",
                     "comment": TAGGED[1], "relation_add": TAGGED[0][0],
                     "relation_remove": [], "rewrite": False,
                     "seen": pot.look(exports[0]).text()}
    st = (base / "DSC_0001.JPG").stat()
    assert first["beside"] == f"DSC_0001.JPG/{st.st_size}/{st.st_mtime_ns}"
    last = next(i for i in items if i["path"] == str(orphan))
    assert (last["action"], last["code"], last["comment"]) == ("review", "no_original", None)


def test_the_json_of_an_apply_and_of_an_error(shown, tmp_path):
    base, exports, _ = shown
    exports[1].write_bytes(b"x")
    result = tmp_path / "new folder" / "result.json"
    assert run(base, "--apply", "--json", result) == 1
    doc = read(result)
    assert (doc["apply"], doc["exit"], doc["error"]) == (True, 1, "")
    assert [(i["action"], i["code"]) for i in doc["items"]] == \
        [("written", ""), ("error", "unreadable"), ("written", "")]


def test_a_run_that_did_not_start_says_why_in_the_json(shown, tmp_path):
    base, _, plan = shown
    held = pot.acquire_run_lock()
    try:
        assert run(base, "--apply", "--json", plan) == 2
    finally:
        pot.release_run_lock(held)
    doc = read(plan)
    assert (doc["exit"], doc["items"]) == (2, []) and "--apply is running" in doc["error"]
    assert run(base, "--workers", 0, "--json", plan) == 2
    assert "--workers" in read(plan)["error"]


def test_the_json_of_a_run_that_was_stopped(shown, monkeypatch):
    base, _, plan = shown
    real_write, calls = pot.write_item, []

    def stop(it):
        calls.append(it)
        if len(calls) == 2:
            raise KeyboardInterrupt
        real_write(it)
    monkeypatch.setattr(pot, "write_item", stop)
    assert run(base, "--apply", "--json", plan) == 3
    doc = read(plan)
    assert doc["exit"] == 3 and "interrupted" in doc["error"]
    assert [(i["action"], i["code"]) for i in doc["items"]] == \
        [("written", ""), ("write", "not_attempted"), ("write", "not_attempted")]


def test_the_json_of_too_many_rewrites(shown):
    base, exports, plan = shown
    for p in exports[:2]:
        set_tags(p, "-IFD0:XPComment=Source: JPEG, old words")
    assert run(base, "--max-rewrites", 1, "--json", plan) == 0
    doc = read(plan)
    assert doc["warnings"] == [{"code": "too_many_rewrites", "count": 2, "limit": 1}]
    assert [i["rewrite"] for i in doc["items"]] == [True, True, False]
    assert run(base, "--apply", "--max-rewrites", 1, "--json", plan) == 4
    doc = read(plan)
    assert doc["exit"] == 4 and "nothing was written" in doc["error"]
    assert {(i["action"], i["code"]) for i in doc["items"]} == {("write", "held")}


def test_warnings_and_leftovers_are_in_the_json(shown, tmp_path):
    base, exports, plan = shown
    p = exports[0]
    new = touch(p.with_name(f"{p.name}{pot.TEMP_MARK}-0a1b2cx1.tmp"))
    old = touch(p.with_name(f"{p.stem}{pot.TEMP_MARK}-42{p.suffix}"))
    ov = tmp_path / "ov.csv"
    ov.write_text(f"path,origin\n{base / 'gone.tif'},raw\n", encoding="utf-8")
    assert run(base, "--json", plan, "--overrides", ov) == 0
    doc = read(plan)
    assert set(doc["leftovers"]) == {str(new), str(old)}
    assert {"code": "old_leftover", "path": str(old)} in doc["warnings"]
    assert {"code": "override_unused", "line": 2,
            "path": pot._key(base / "gone.tif")} in doc["warnings"]
    assert run(base, "--apply", "--json", plan, "--overrides", ov) == 0
    assert read(plan)["leftovers"] == []


def test_without_tifffile_the_window_knows_before_it_asks(shown, monkeypatch):
    base, _, plan = shown
    monkeypatch.setitem(sys.modules, "tifffile", None)
    assert run(base, "--json", plan) == 0
    doc = read(plan)
    assert doc["can_write"] is False and "tifffile" in doc["cannot_write_why"]
    assert apply(plan) == 2


@pytest.mark.parametrize("breaks", ["fsync", "replace"])
def test_the_old_json_is_whole_when_the_new_one_was_cut(shown, monkeypatch, breaks):
    base, _, plan = shown
    before = plan.read_bytes()

    def stop(*a):
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(pot.os, breaks, stop)
        with pytest.raises(KeyboardInterrupt):
            run(base, "--json", plan)
    assert plan.read_bytes() == before
    assert [f.name for f in plan.parent.iterdir() if f.is_file()] == [plan.name]


def test_a_killed_program_leaves_the_old_json(shown, tmp_path):
    base, _, plan = shown
    before = plan.read_bytes()
    code = (f"import sys, os; sys.path.insert(0, {str(REPO)!r})\n"
            "import photo_origin_tag as pot\n"
            "real = os.fsync\n"
            "def die(fd):\n    real(fd); os._exit(9)\n"
            "pot.os.fsync = die\npot.main(sys.argv[1:])\n")
    r = subprocess.run([sys.executable, "-c", code, str(base), "--json", str(plan)],
                       capture_output=True, check=False,
                       env=dict(os.environ, PYTHONIOENCODING="utf-8",
                                PYTHONDONTWRITEBYTECODE="1"))
    assert r.returncode == 9
    assert plan.read_bytes() == before


def test_a_json_that_cannot_be_written_is_no_success(shown, tmp_path, capsys):
    """Whoever reads it would take the old one for this run's."""
    base, _, _ = shown
    folder = tmp_path / "a folder.json"
    folder.mkdir()
    assert run(base, "--json", folder) == 1
    assert "--json could not be written" in capsys.readouterr().err


def test_the_json_never_lands_on_a_photo_or_on_its_own_plan(shown):
    base, exports, plan = shown
    before = exports[0].read_bytes(), plan.read_bytes()
    assert run(base, "--json", exports[0]) == 2
    assert apply(plan, "--json", plan) == 2
    assert (exports[0].read_bytes(), plan.read_bytes()) == before


def test_a_reading_program_hears_more_often(shown):
    base, _, plan = shown
    assert run(base, "--json", plan) == 0
    assert pot.Progress.log_every == pot.PROGRESS_EVERY == 2
    assert run(base) == 0
    assert pot.Progress.log_every == pot.PROGRESS_EVERY_LOG == 60


# ------------------------------------------------------------------------ --plan
def test_a_plan_writes_what_it_shows_and_nothing_beside_it(shown):
    base, exports, plan = shown
    neighbour = export_of(base, "DSC_0001_again")          # not in FILE
    edit(plan, lambda d: d["items"].pop(1))                # the window took one out
    before = exports[1].read_bytes(), neighbour.read_bytes()
    assert apply(plan) == 0
    assert tags(exports[0]) == tags(exports[2]) == TAGGED
    assert (exports[1].read_bytes(), neighbour.read_bytes()) == before


def edits():
    def item(**kw):
        return lambda d, p: d["items"][0].update(kw)

    def drop(key):
        return lambda d, p: d["items"][0].pop(key)
    return {
        "comment": item(comment="Source: RAW"),
        "no-comment": item(comment=None),
        "relation": item(relation_add=None),
        "remove": item(relation_remove=["jxlphoto-origin:tiff8"]),
        "review": item(action="review"),
        "ok": item(action="ok"),
        "seen": lambda d, p: d["items"][0].update(seen="1 " + d["items"][0]["seen"][2:]),
        "seen-gone": drop("seen"),
        "seen-dashes": lambda d, p: d["items"][0].update(
            seen=" ".join([*d["items"][0]["seen"].split()[:2], "-", "-"])),
        "beside": item(beside=""),
        "beside-gone": drop("beside"),
        "a-list": item(comment=["Source: JPEG"]),
    }


@pytest.mark.parametrize("name", edits())
def test_a_row_that_says_something_else_is_not_written(shown, tmp_path, name):
    """The file is never the source of what is written."""
    _, exports, plan = shown
    before = exports[0].read_bytes()
    edit(plan, lambda d: edits()[name](d, exports[0]))
    assert apply(plan) == 1
    assert exports[0].read_bytes() == before
    r = report_rows(tmp_path)[exports[0].name]
    assert r["action"] == "error" and "simulate again" in r["reason"]
    assert tags(exports[1]) == TAGGED


def test_a_path_added_to_the_plan_is_not_written(shown, tmp_path):
    base, exports, plan = shown
    added = [export_of(base, "DSC_0002_added"), base / "DSC_0001.JPG",
             base / "_EXPORT" / "CaptureOne" / "x.tif", base / "_EXPORT" / "none.tif"]
    shutil.copytree(exports[0].parent, added[2].parent)
    shutil.copy2(exports[0], added[2])
    before = [p.read_bytes() for p in added[:3]]
    edit(plan, lambda d: d["items"].extend(
        {**d["items"][0], "path": str(p)} for p in added))
    assert apply(plan) == 1
    assert [p.read_bytes() for p in added[:3]] == before
    rows = report_rows(tmp_path)
    assert all(rows[p.name]["action"] == "error" for p in added)
    assert all(tags(p) == TAGGED for p in exports)


@pytest.mark.parametrize("change,code", [
    (lambda b, p: set_tags(p, "-IFD0:XPComment=a note"), "changed"),
    (lambda b, p: keep_date(p, lambda: flip_in_place(p)), "changed"),
    (lambda b, p: p.unlink(), "gone"),
    (lambda b, p: touch(b / "DSC_0001.NEF"), "originals_changed"),
    (lambda b, p: (b / "DSC_0001.JPG").unlink(), "originals_changed"),
], ids=["comment", "in-place", "gone", "raw-added", "jpeg-gone"])
def test_hours_between_shown_and_yes(shown, tmp_path, change, code):
    base, exports, plan = shown
    p = exports[0]
    change(base, p)
    now = p.read_bytes() if p.exists() else None
    result = tmp_path / "r.json"
    assert apply(plan, "--json", result) == 1
    assert (p.read_bytes() if p.exists() else None) == now
    assert [(i["action"], i["code"]) for i in read(result)["items"]] == \
        [("error", code), ("written", ""), ("written", "")]


def test_a_change_after_the_second_plan_is_seen_too(shown, monkeypatch):
    _, exports, plan = shown
    p = exports[0]
    between_plan_and_write(monkeypatch, lambda: set_tags(p, "-IFD0:XPComment=a note"))
    assert apply(plan) == 1
    assert tags(p) == ([], "a note")


def test_tagged_meanwhile_is_done(shown, tmp_path):
    base, exports, plan = shown
    assert run(base, "--apply") == 0
    before = [p.read_bytes() for p in exports]
    assert apply(plan) == 0
    assert [p.read_bytes() for p in exports] == before
    assert {r["action"] for r in report_rows(tmp_path).values()} == {"ok"}


def test_another_answer_now_is_not_what_was_shown(shown, tmp_path):
    _, exports, plan = shown
    ov = tmp_path / "ov.csv"
    ov.write_text(f"path,origin\n{exports[0]},raw\n", encoding="utf-8")
    assert apply(plan, "--overrides", ov) == 1
    assert tags(exports[0]) == ([], None) and tags(exports[1]) == TAGGED


@pytest.mark.parametrize("change,says", [
    (lambda d: d.update(program="another"), "was not written by"),
    (lambda d: d.update(format=2), "format 2"),
    (lambda d: d.pop("format"), "format None"),
    (lambda d: d.update(apply=True), "result of an --apply"),
    (lambda d: d.pop("apply"), "result of an --apply"),
    (lambda d: d.update(exit=3), "did not end"),
    (lambda d: d["items"][0].update(path="_EXPORT\\a.tif"), "without a full path"),
    (lambda d: d["items"][0].pop("path"), "without a full path"),
    (lambda d: d.update(items="x"), "without a full path"),
], ids=["program", "format", "no-format", "applied", "no-apply", "stopped",
        "relative", "no-path", "no-rows"])
def test_what_is_no_plan_starts_nothing(shown, capsys, change, says):
    _, exports, plan = shown
    before = [p.read_bytes() for p in exports]
    edit(plan, change)
    assert apply(plan) == pot.EXIT_USAGE
    assert says in capsys.readouterr().err
    assert [p.read_bytes() for p in exports] == before


def test_how_a_plan_is_given(shown, tmp_path, capsys):
    base, exports, plan = shown
    before = [p.read_bytes() for p in exports]
    assert run("--plan", plan) == 2                         # no --apply
    assert run(base, "--apply", "--plan", plan) == 2        # and a folder
    assert apply(tmp_path / "none.json") == 2
    plan.write_text("[1, 2", encoding="utf-8")
    assert apply(plan) == 2
    plan.write_text("[1, 2]", encoding="utf-8")
    assert apply(plan) == 2
    for args in ((), ("--apply",)):
        with pytest.raises(SystemExit) as e:
            run(*args)
        assert e.value.code == 2
    assert [p.read_bytes() for p in exports] == before


def test_a_plan_cleans_up_only_beside_its_own_exports(shown):
    base, exports, plan = shown
    name = f"{pot.TEMP_MARK}-0a1b2cx1.tmp"
    mine = touch(exports[0].with_name(exports[0].name + name))
    touch(base / "sub" / "a.JPG")
    other = export_of(base / "sub", "a")
    theirs = touch(other.with_name(other.name + name))
    assert apply(plan) == 0
    assert not mine.exists() and theirs.exists()


def test_the_limit_of_rewrites_holds_for_a_plan(shown):
    base, exports, plan = shown
    set_tags(exports[0], "-IFD0:XPComment=Source: JPEG, old words")
    assert run(base, "--json", plan) == 0
    before = [p.read_bytes() for p in exports]
    assert apply(plan, "--max-rewrites", 0) == 4
    assert [p.read_bytes() for p in exports] == before


def test_a_stop_in_a_planned_write_leaves_no_temp(shown, monkeypatch):
    base, exports, plan = shown

    def stop():
        raise KeyboardInterrupt
    after_the_copy(monkeypatch, stop)
    assert apply(plan) == 3
    assert temps_below(base) == [] and tags(exports[0]) == ([], None)


# what a program that shows the rows in another language goes by: these words
# stay as they are, and the README lists them
CODES = {
    "no_original", "needs_label", "label_contradicts", "trace_unclear", "jpeg_unreadable",
    "depth", "mix", "other_name",
    "other_origin", "comment", "archived", "archive_unclear", "xmp", "read_only", "bigtiff",
    "link", "mark",
    "unreadable", "changed", "originals_changed", "original_open", "open_elsewhere", "gone",
    "check", "folder",
    "not_attempted", "held",
}


def test_the_words_for_the_reasons_do_not_change():
    text = (REPO / "photo_origin_tag.py").read_text(encoding="utf-8")
    used = set(re.findall(r'(?m)^ +it\.code(?:, it\.reason)? = "(\w+)"', text))
    used |= set(re.findall(r'it\.action, it\.code(?:, it\.reason)? = "\w+", "(\w+)"', text))
    used |= set(re.findall(r'(?:Stop|review)\(\s*"(\w+)"', text))
    used |= set(re.findall(r'\bcode="(\w+)"', text))
    used |= set(re.findall(r'": \("(\w+)", \(f"', text))          # _ARCHIVE_REFUSALS
    assert used == CODES
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert [c for c in CODES if f"`{c}`" not in readme] == []
