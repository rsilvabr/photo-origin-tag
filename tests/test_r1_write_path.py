"""v0.9.0, the write path (M1, M2, M6, M10 of AI_tools/261223_R1_plan.md): an
export is replaced only while it and its originals are what they were before
the run first read them. Real exiftool, hostile folders. [old fails] = seen to
fail against v0.8.0."""

import itertools
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import tifffile
from r1_help import (
    after_the_copy,
    between_plan_and_write,
    flip_by_rename,
    flip_in_place,
    held,
    junction,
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
    make_tiff,
    real,
    report_rows,
    run,
    set_tags,
    tags,
    touch,
)

import photo_origin_tag as pot

windows = pytest.mark.skipif(os.name != "nt", reason="Windows files")
pytestmark = [real, windows]
JPEG_TAGS = (["jxlphoto-origin:jpeg"], "Source: JPEG, no color profile")


@pytest.fixture
def one(tmp_path, hostile):  # noqa: F811
    """One new export of a JPEG: (its originals' folder, the export)."""
    base = tmp_path / hostile / "01_Zf"
    make_jpeg(base / "DSC_0001.JPG")
    return base, export_of(base, "DSC_0001")


def row(tmp_path, p):
    return report_rows(tmp_path)[p.name]


# ------------------------------------------- M1: the export changed meanwhile
def comment_by_hand(p):
    set_tags(p, "-IFD0:XPComment=the owner's note")


@pytest.mark.parametrize("change", [
    comment_by_hand,
    flip_by_rename,
    lambda p: keep_date(p, lambda: flip_by_rename(p)),
    lambda p: keep_date(p, lambda: flip_in_place(p)),
], ids=["comment", "new-export", "new-export-old-date", "in-place-old-date"])
@pytest.mark.parametrize("when", [between_plan_and_write, after_the_copy],
                         ids=["before-its-write", "during-its-write"])
def test_an_export_changed_since_the_plan_is_left_as_it_is(
        one, tmp_path, monkeypatch, change, when):
    """[old fails] the look at size and date was taken at the start of the
    write: a comment written after the plan was replaced and an export made
    anew got the old one's origin, exit 0."""
    base, p = one
    now = []
    when(monkeypatch, lambda: (change(p), now.append(p.read_bytes())))
    assert run(base, "--apply") == 1
    assert p.read_bytes() == now[0]
    r = row(tmp_path, p)
    assert r["action"] == "error" and "changed while this run was going" in r["reason"]
    assert temps_below(base) == []


@pytest.mark.parametrize("when", [between_plan_and_write, after_the_copy])
def test_an_export_gone_meanwhile_stays_gone(one, tmp_path, monkeypatch, when):
    base, p = one
    when(monkeypatch, p.unlink)
    assert run(base, "--apply") == 1
    assert list(p.parent.iterdir()) == []
    assert row(tmp_path, p)["reason"] == "the export is gone"


def test_reading_and_copying_do_not_count_as_a_change(one):
    _, p = one
    before = pot.look(p)
    p.read_bytes()
    shutil.copy2(p, p.with_name("copy.tif"))
    pot.all_tags(p)
    pot.image_fingerprint(p)
    assert pot.look(p) == before
    assert before.changed and before.file_id and before.links == 1


def test_a_number_the_disk_never_gave_is_not_compared_a_lost_one_is():
    full = pot.Look(10, 20, (1, 2), 30)
    share = pot.Look(10, 20, None, None)
    assert pot.same_file(full, full) and pot.same_file(share, share)
    assert pot.same_file(share, full)
    assert not pot.same_file(full, share)
    for other in (full._replace(size=11), full._replace(written=21),
                  full._replace(file_id=(9, 2)), full._replace(changed=31)):
        assert not pot.same_file(full, other)
    assert pot.same_file(full, full._replace(links=2, read_only=True))
    assert full.text() == "10 20 1-2 30" and share.text() == "10 20 - -"


# ----------------------------------------------- M1: one file on two paths
def test_an_export_found_again_through_a_junction_is_one_row(one, tmp_path, capsys):
    """[old fails] the second name was an error ("changed while"), exit 1."""
    base, p = one
    junction(base / "zz_again", base)              # a circle
    assert run(base, "--apply") == 0
    out = capsys.readouterr().out
    assert "written  jpeg    1" in out and "found again on another path" in out
    assert row(tmp_path, p)["path"] == str(p)      # the first name
    assert tags(p) == JPEG_TAGS


def test_the_same_id_on_two_disks_is_two_files(monkeypatch):
    """A cloned disk has the volume number of the first: both are tagged."""
    a, b = Path(r"X:\_EXPORT\a.tif"), Path(r"Y:\_EXPORT\a.tif")
    lk = pot.Look(1, 2, (3, 4), 5)
    monkeypatch.setattr(pot.os.path, "realpath", lambda p: str(p))
    assert pot.drop_repeats([a, b], {a: lk, b: lk}) == [a, b]
    monkeypatch.setattr(pot.os.path, "realpath", lambda p: "one path")
    assert pot.drop_repeats([a, b], {a: lk, b: lk}) == [a]
    for two in (lk._replace(links=2), lk._replace(is_link=True), lk._replace(file_id=None)):
        assert pot.drop_repeats([a, b], {a: two, b: two}) == [a, b]


@pytest.mark.parametrize("workers", [1, 3])
def test_two_exports_that_are_one_file_are_both_tagged(one, tmp_path, workers):
    base, p = one
    q = p.with_name("DSC_0001_again.tif")
    os.link(p, q)
    assert run(base, "--apply", "--workers", workers) == 0
    assert tags(p) == tags(q) == JPEG_TAGS
    assert "hard link" in row(tmp_path, p)["reason"]


def test_a_hard_linked_export_someone_else_changed_is_not_taken_for_our_own_step(
        one, tmp_path, monkeypatch):
    base, p = one
    q = p.with_name("DSC_0001_again.tif")
    os.link(p, q)
    changed = []
    between_plan_and_write(monkeypatch, lambda: (
        keep_date(p, lambda: flip_in_place(p)), changed.append(p.read_bytes())))
    assert run(base, "--apply") == 1
    assert p.read_bytes() == q.read_bytes() == changed[0]


def test_a_twin_that_is_another_file_by_now_is_not_looked_at_again(
        one, tmp_path, monkeypatch):
    base, p = one
    q = p.with_name("DSC_0001_again.tif")
    os.link(p, q)
    real_replace, changed = os.replace, []

    def replace(a, b):
        real_replace(a, b)
        if Path(b) == p:                               # the first name is done
            keep_date(q, lambda: flip_in_place(q))     # one file of its own now
            keep_date(q, lambda: (shutil.copy2(q, tmp_path / "n"), q.unlink(),
                                  shutil.move(tmp_path / "n", q)))
            changed.append(q.read_bytes())
    monkeypatch.setattr(pot.os, "replace", replace)
    assert run(base, "--apply") == 1
    assert tags(p) == JPEG_TAGS and q.read_bytes() == changed[0]
    assert "changed while" in row(tmp_path, q)["reason"]


def test_the_other_name_of_an_export_keeps_the_old_file(one, tmp_path):
    base, p = one
    other = base / "kept elsewhere.bin"
    os.link(p, other)
    old = p.read_bytes()
    assert run(base) == 0
    assert "hard link" in row(tmp_path, p)["reason"]      # said before the write
    assert run(base, "--apply") == 0
    assert tags(p) == JPEG_TAGS and other.read_bytes() == old
    assert "keeps the old file" in row(tmp_path, p)["reason"]


# ------------------------------------------------- M2: the originals changed
def saved_again(base):
    keep = base / "DSC_0001.JPG"
    st = keep.stat()
    make_jpeg(keep)
    os.utime(keep, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))


@pytest.mark.parametrize("change", [
    saved_again,
    lambda b: touch(b / "DSC_0001.NEF"),
    lambda b: touch(b / "DSC_0001_ProPhoto-g22.NEF"),
    lambda b: (b / "DSC_0001.JPG").unlink(),
], ids=["saved-again", "raw-added", "nearer-name-added", "jpeg-gone"])
@pytest.mark.parametrize("when", [between_plan_and_write, after_the_copy],
                         ids=["before-its-write", "during-its-write"])
def test_originals_that_changed_since_the_plan_stop_the_write(
        one, tmp_path, monkeypatch, change, when):
    """[old fails] the old answer was written, exit 0, and refused ever after."""
    base, p = one
    before = p.read_bytes()
    when(monkeypatch, lambda: change(base))
    assert run(base, "--apply") == 1
    assert p.read_bytes() == before
    assert "the originals changed while this run was going" in row(tmp_path, p)["reason"]
    assert temps_below(base) == []


def test_originals_that_cannot_be_listed_any_more_stop_the_write(one, tmp_path, monkeypatch):
    base, p = one
    before = p.read_bytes()

    def gone(folder):
        raise PermissionError(13, "refused")
    between_plan_and_write(monkeypatch,
                           lambda: monkeypatch.setattr(pot, "list_originals", gone))
    assert run(base, "--apply") == 1
    assert p.read_bytes() == before
    assert "the originals changed" in row(tmp_path, p)["reason"]


def test_a_sidecar_or_a_neighbour_that_changes_stops_nothing(one, monkeypatch):
    base, p = one
    between_plan_and_write(monkeypatch, lambda: (
        touch(base / "DSC_0001.xmp"), touch(base / "DSC_0002.NEF")))
    assert run(base, "--apply") == 0
    assert tags(p) == JPEG_TAGS


# ------------------------------------------------------ M6: temporary names
def test_the_temporary_copy_is_no_photo_to_anybody(one, monkeypatch):
    """[old fails] it ended in .tif: one more photo to a sync."""
    base, p = one
    seen = []
    after_the_copy(monkeypatch, lambda: seen.extend(temps_below(base)))
    assert run(base, "--apply") == 0
    assert len(seen) == 1
    assert seen[0].startswith(p.name + pot.TEMP_MARK) and seen[0].endswith(f"x{os.getpid()}.tmp")
    assert pot.temp_owner(seen[0], ["TIFF16"]) == p.name


def test_a_name_full_of_percent_codes(tmp_path, hostile):  # noqa: F811
    base = tmp_path / hostile / "a%c_%-3e %%d"
    make_jpeg(base / "50%off %d%f %%e 5%.JPG")
    p = export_of(base, "50%off %d%f %%e 5%")
    before = sorted(map(str, tmp_path.rglob("*.*")))
    assert run(base, "--apply") == 0
    assert tags(p) == JPEG_TAGS
    after = sorted(x for x in map(str, tmp_path.rglob("*.*")) if "_logs" not in x)
    assert after == before


def test_the_clean_up_takes_only_whole_names_beside_their_export(one, capsys):
    base, p = one
    mark = pot.TEMP_MARK
    d = p.parent
    ours = [d / f"{p.name}{mark}-0a1b2cx4242.tmp",
            d / f"{p.stem}{mark}-4242{p.suffix}",
            d / f"{p.stem}{mark}-4242{p.suffix}{pot.EXIFTOOL_INPLACE_SUFFIX}"]
    theirs = [d / n for n in (
        f"{p.name}{mark}-123456.tmp",                  # digits only
        f"{p.name}{mark}-0a1b2x4242.tmp",              # five
        f"{p.name}{mark}-0a1b2cx4242.tmp.tif",
        f"{p.name}{mark}-0a1b2cx4242.tif",
        f"{p.name}{mark}-0a1b2cx.tmp",
        f"{p.name}{mark}.tmp",
        f"{p.stem}{mark}-0a1b2cx4242.tmp",             # the export's name is not whole
        f"{p.stem}{mark}-42a{p.suffix}",
        f"nobody.tif{mark}-0a1b2cx4242.tmp",           # no export beside it
        f"nobody{mark}-4242.tif",
        "DSC_0001.xmp" + mark + "-0a1b2cx4242.tmp")]
    touch(d / "DSC_0001.xmp")
    for f in (*ours, *theirs):
        touch(f)
    folder = d / f"{p.name}{mark}-0a1b2cx1.tmp"
    folder.mkdir()
    outside = touch(base / f"DSC_0001.JPG{mark}-0a1b2cx4242.tmp")
    assert run(base) in (0, 1)                         # a simulation removes nothing
    out = capsys.readouterr().out
    assert all(f.exists() for f in ours) and all(str(f) in out for f in ours)
    assert out.count("looks like one more photo") == 2 and str(theirs[0]) not in out
    run(base, "--apply")
    assert not any(f.exists() for f in ours)
    assert all(f.exists() for f in (*theirs, folder, outside))


# -------------------------------------------------- M10: taking the place
def test_the_copy_is_on_the_disk_before_it_takes_the_place(one, monkeypatch):
    base, _ = one
    order = []
    real_sync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(pot.os, "fsync", lambda fd: (order.append("flush"), real_sync(fd)))
    monkeypatch.setattr(pot.os, "replace",
                        lambda a, b: (order.append("replace"), real_replace(a, b)))
    assert run(base, "--apply") == 0
    assert order == ["flush", "replace"]


def test_an_export_open_in_a_viewer_is_named_and_left(one, tmp_path):
    base, p = one
    before = p.read_bytes()
    with held(p):
        t = time.time()
        assert run(base, "--apply") == 1
        assert time.time() - t > 1.4
    assert p.read_bytes() == before and temps_below(base) == []
    assert "it is open in another program" in row(tmp_path, p)["reason"]


def test_a_viewer_that_lets_go_in_time_costs_nothing(one, monkeypatch):
    base, p = one
    with held(p) as close:
        after_the_copy(monkeypatch, lambda: threading.Timer(0.4, close).start())
        assert run(base, "--apply") == 0
    assert tags(p) == JPEG_TAGS


def test_every_new_try_looks_at_the_export_again(one, tmp_path, monkeypatch):
    """The viewer lets go because another program saved the photo."""
    base, p = one
    real_replace, now = os.replace, []

    def refuse_once(a, b):
        if Path(b) != p:
            return real_replace(a, b)
        if now:
            pytest.fail("the new photo was about to be replaced")
        keep_date(p, lambda: flip_in_place(p))
        now.append(p.read_bytes())
        raise PermissionError(13, "in use")
    monkeypatch.setattr(pot.os, "replace", refuse_once)
    assert run(base, "--apply") == 1
    assert p.read_bytes() == now[0]
    assert "changed while" in row(tmp_path, p)["reason"]


def test_what_cannot_be_written_is_refused_in_the_simulation(tmp_path, hostile):  # noqa: F811
    """[old fails] shown as `write`, then an error."""
    base = tmp_path / hostile / "x"
    for s in ("a", "b"):
        make_jpeg(base / f"{s}.JPG")
    ro = export_of(base, "a")
    big = make_tiff(base / "_EXPORT" / "TIFF16" / "b_v1.tif")
    with tifffile.TiffWriter(big, bigtiff=True) as t:
        t.write(tifffile.imread(ro), photometric="rgb", metadata=None)
    before = ro.read_bytes(), big.read_bytes()
    os.chmod(ro, 0o444)
    try:
        for args in ((), ("--apply",)):
            assert run(base, *args) == 0
            rows = report_rows(tmp_path)
            assert (rows[ro.name]["action"], rows[ro.name]["reason"]) == \
                ("refuse", "it is read-only")
            assert (rows[big.name]["action"], rows[big.name]["reason"]) == \
                ("refuse", "ExifTool cannot write a BigTIFF")
    finally:
        os.chmod(ro, 0o666)
    assert (ro.read_bytes(), big.read_bytes()) == before


def test_a_symbolic_link_stays_a_link(one, tmp_path, monkeypatch):
    base, p = one
    store = tmp_path / "store.tif"
    shutil.move(p, store)
    try:
        os.symlink(store, p)
    except OSError:                                    # no right to make one here
        shutil.move(store, p)
        real_look = pot.look
        monkeypatch.setattr(pot, "look", lambda q: real_look(q)._replace(is_link=True))
    before = p.read_bytes()
    assert run(base, "--apply") == 0
    assert row(tmp_path, p)["action"] == "refuse" and "is a link" in row(tmp_path, p)["reason"]
    assert p.read_bytes() == before


# --------------------------------------------- a real kill, a real stop
BIG = """
import sys; sys.path.insert(0, {repo!r})
import photo_origin_tag as pot
real = pot.ExifToolProcess.__init__
def init(self):
    real(self)
    with open({pids!r}, "a") as f:
        f.write(str(self.p.pid) + "\\n")
pot.ExifToolProcess.__init__ = init
{more}
sys.exit(pot.main(sys.argv[1:]))
"""


@pytest.fixture
def big(tmp_path, hostile):  # noqa: F811
    """Four exports large enough to be caught in the middle of a write."""
    import numpy as np
    base = tmp_path / hostile / "big"
    out = []
    pixels = np.random.default_rng(1).integers(0, 65535, (2600, 3900, 3), np.uint16)
    for n in range(4):
        touch(base / f"Z{n}.NEF")
        p = base / "_EXPORT" / f"Z{n}_v1.tif"
        p.parent.mkdir(exist_ok=True)
        tifffile.imwrite(p, pixels, photometric="rgb", metadata=None)
        out.append(p)
    return base, out


def start(tmp_path, base, *args, more=""):
    pids = tmp_path / "pids.txt"
    code = BIG.format(repo=str(REPO), pids=str(pids), more=more)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.Popen([sys.executable, "-c", code, str(base), "--apply", *args], env=env,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    return p, pids


@pytest.mark.parametrize("workers", [1, 2])
def test_a_killed_run_leaves_whole_exports_and_the_next_one_cleans_up(big, tmp_path, workers):
    base, exports = big
    old = exports[0].read_bytes()
    p, pids = start(tmp_path, base, "--workers", str(workers))
    try:
        # every exiftool of the run has to be known before the kill, or one is left
        # behind: the plan's, which writes too with one worker, and one per worker
        want = 1 if workers == 1 else 1 + workers
        for _ in itertools.count():
            known = pids.read_text().split() if pids.exists() else []
            if p.poll() is not None or (len(known) == want and temps_below(base)):
                break
            time.sleep(0.002)
        assert p.poll() is None, "it was over before it could be killed"
        p.kill()                                       # our own child
        p.wait()
    finally:
        time.sleep(1)
        for pid in pids.read_text().split():           # its exiftool lives on
            subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True, check=False)
    left = temps_below(base)
    assert len(left) <= workers and all(n.endswith(".tmp") for n in left)
    for e in exports:
        assert e.read_bytes() == old or tags(e)[1] == "Source: RAW"
    assert run(base, "--apply") == 0
    assert temps_below(base) == []
    assert all(tags(e) == ([], "Source: RAW") for e in exports)


def test_ctrl_c_in_the_middle_of_a_write_leaves_nothing_behind(big, tmp_path):
    base, exports = big
    old = exports[0].read_bytes()
    more = f"""
import os, signal, threading, time
def press():
    while not any("Z1" in f and pot.TEMP_MARK in f for f in os.listdir({str(exports[0].parent)!r})):
        time.sleep(.002)
    signal.raise_signal(signal.SIGINT)
threading.Thread(target=press, daemon=True).start()
"""
    p = start(tmp_path, base, more=more)[0]
    assert p.wait(timeout=120) == pot.EXIT_ABORTED
    assert temps_below(base) == []
    rows = report_rows(tmp_path)
    assert [rows[e.name]["action"] for e in exports] == ["written", "write", "write", "write"]
    assert all("not attempted" in rows[e.name]["reason"] for e in exports[1:])
    assert tags(exports[0])[1] == "Source: RAW"
    assert all(e.read_bytes() == old for e in exports[1:])
