"""v0.9.0, "could not look" is not "there is none" (M3 to M5, M7 to M9, M11 of
AI_tools/261223_R1_plan.md). Real exiftool, hostile folders. [old fails] =
seen to fail against v0.8.0."""

import os
import subprocess
from pathlib import Path

import numpy as np
import pytest
import tifffile
from r1_help import between_plan_and_write, held, junction, refused, temps_below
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
    report_rows,
    run,
    set_tags,
    tags,
    touch,
)

import photo_origin_tag as pot

pytestmark = [real, pytest.mark.skipif(os.name != "nt", reason="Windows files")]
TRACE = "-ExifIFD:SubjectDistance=3.5"
GOOD_XMP = (b'<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x='
            b'"adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-'
            b'ns#"><rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            b'%s<dc:rights>me</dc:rights></rdf:Description></rdf:RDF></x:xmpmeta>'
            b'<?xpacket end="w"?>')


@pytest.fixture
def base(tmp_path, hostile):  # noqa: F811
    return tmp_path / hostile / "01_Zf"


def row(tmp_path, p):
    return report_rows(tmp_path)[p.name]


def tiff_with_xmp(path, packet):
    path.parent.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(path, np.zeros((8, 8, 3), np.uint16), photometric="rgb", metadata=None,
                     extratags=[(700, 1, len(packet), packet, True)])
    return path


# ---------------------------------- M3: the NEF's trace, and the JPEG's answer
def locked(path):
    make_jpeg(path)
    return held(path, share=0)


def not_locked(path):
    import contextlib
    return contextlib.nullcontext()


def empty(path):
    path.write_bytes(b"")
    return not_locked(path)


def broken_xmp(path):
    make_jpeg(path)
    set_tags(path, "-XMP-dc:Rights=me")
    d = path.read_bytes()
    path.write_bytes(d.replace(b"</rdf:RDF>", b"<<rdf:RDF>"))
    return not_locked(path)


@pytest.mark.parametrize("jpeg", [locked, empty, broken_xmp])
def test_a_jpeg_that_cannot_be_read_does_not_prove_the_trace(base, tmp_path, jpeg):
    """[old fails] it counted as "without the trace": Source: RAW, exit 0, and
    review ever after once it could be read."""
    out = {}
    for stem, label, raw in (("A_pair", "", True), ("B_green", "Green", True),
                             ("C_blue", "Blue", True), ("D_alone", "", False)):
        if raw:
            touch(base / f"{stem}.NEF")
        make_jpeg(base / f"{stem}.JPG")
        out[stem] = export_of(base, stem, label)
        set_tags(out[stem], TRACE)
    holds = [jpeg(base / f"{s}.JPG") for s in out]
    for h in holds:
        h.__enter__()
    try:
        assert run(base, "--apply") == 0
    finally:
        for h in holds:
            h.__exit__(None, None, None)
    rows = report_rows(tmp_path)
    for stem in ("A_pair", "B_green", "D_alone"):
        assert rows[out[stem].name]["action"] == "review"
        assert "could not be read" in rows[out[stem].name]["reason"]
        assert tags(out[stem]) == ([], None)
    assert tags(out["C_blue"]) == ([], "Source: RAW")       # Blue decides without it


def test_a_trace_beside_only_a_jpeg(base, tmp_path):
    """[old fails] the NEF was moved away: "only a JPEG beside", JPEG."""
    out = {}
    for stem, in_jpeg in (("A_nef_gone", False), ("B_phone", True)):
        make_jpeg(base / f"{stem}.JPG", exif_args=[TRACE] if in_jpeg else ())
        out[stem] = export_of(base, stem, "Green")
        set_tags(out[stem], TRACE)
    assert run(base, "--apply") == 0
    r = row(tmp_path, out["A_nef_gone"])
    assert r["action"] == "review" and "not here any more" in r["reason"]
    assert tags(out["A_nef_gone"]) == ([], None)
    assert tags(out["B_phone"])[1] == "Source: JPEG, no color profile"


# ------------------------------------------- M4: HEIF; the chosen original open
def test_a_heif_is_an_original():
    """[old fails] it was ignored: "only a RAW beside"."""
    def c(exts, label=""):
        return pot.classify({e: "f" + e for e in exts}, {"XMP-xmp:Label": label})
    for heif in (".heic", ".heif", ".hif"):
        assert c([".nef", heif], "Blue").kind == "raw"
        for label in ("", "Green", "Pink"):
            d = c([".dng", heif], label)
            assert d.kind is None and d.code == "needs_label"
        assert c([heif]).code == c([".jpg", heif], "Green").code == "mix"
        assert c([".nef", ".jpg", heif], "Blue").code == "mix"


@pytest.mark.parametrize("kind", ["jpeg", "tiff16"])
def test_an_original_open_elsewhere_waits_for_the_next_run(base, tmp_path, kind):
    """[old fails] written without the profile, and again in the next run."""
    icc = make_icc("Adobe RGB (1998)")
    if kind == "jpeg":
        orig = make_jpeg(base / "a.JPG", icc=icc)
    else:
        orig = make_tiff(base / "a.TIF", icc=icc)
    p = export_of(base, "a")
    ov = tmp_path / "ov.csv"
    ov.write_text(f"path,origin\n{p},{kind}\n", encoding="utf-8")
    before = p.read_bytes()
    with held(orig, share=0):
        for args in ((), ("--apply",)):
            assert run(base, "--overrides", ov, *args) == 1
            r = row(tmp_path, p)
            assert r["action"] == "error" and "original is open in another program" in r["reason"]
    assert p.read_bytes() == before
    assert run(base, "--overrides", ov, "--apply") == 0
    assert tags(p)[1].endswith(", Adobe RGB (1998)")


def test_an_original_that_was_open_only_while_it_was_read(base, tmp_path, monkeypatch):
    """[old fails] free again a moment later: still nothing was read of it."""
    orig = make_jpeg(base / "a.JPG", icc=make_icc("Adobe RGB (1998)"))
    p = export_of(base, "a")
    real_read = pot.read_tags

    def read(paths, tag_args, **kw):
        with held(orig, share=0):
            return real_read(paths, tag_args, **kw)
    with monkeypatch.context() as m:
        m.setattr(pot, "read_tags", read)
        assert run(base, "--apply") == 1
    assert tags(p) == ([], None)
    assert run(base, "--apply") == 0
    assert tags(p)[1] == "Source: JPEG, Adobe RGB (1998)"


# -------------------------------------------------- the originals' folder
def test_an_originals_folder_that_cannot_be_listed(base, tmp_path):
    """[old fails] "no original found", exit 0."""
    touch(base / "a.NEF")
    p = export_of(base, "a", "Blue")
    with refused(base):
        assert run(p, "--apply") == 1
    r = row(tmp_path, p)
    assert r["action"] == "error" and "folder could not be listed" in r["reason"]
    assert tags(p) == ([], None)


def test_half_a_list_of_originals_decides_nothing(base, tmp_path, monkeypatch):
    """[old fails] the rule decided on the names that came before the stop."""
    touch(base / "a.JPG")
    touch(base / "a.NEF")
    p = export_of(base, "a", "Green")
    real_scandir = os.scandir

    class Half:
        def __init__(self, path):
            self.it = real_scandir(path)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.it.close()

        def __iter__(self):
            yield next(e for e in self.it if e.name == "a.JPG")
            raise OSError(59, "the share is away")
    monkeypatch.setattr(pot.os, "scandir",
                        lambda q=".": Half(q) if Path(q) == base else real_scandir(q))
    assert run(p, "--apply") == 1
    assert row(tmp_path, p)["action"] == "error" and tags(p) == ([], None)


# ---------------------------------------------------- M5: XMP not read whole
@pytest.mark.parametrize("packet", [
    b"\0\1garbage, not a packet" * 20,
    b"\0\0 jxlphoto-src:0123 jxlphoto-gen:2 \0" * 5,
    (GOOD_XMP % b"")[:-60],
    b"\0" * 400,
], ids=["rubbish", "rubbish-with-marks", "cut", "zeros"])
@pytest.mark.parametrize("original", ["JPG", "NEF"])
def test_an_xmp_that_cannot_be_read_is_never_written_anew(base, tmp_path, packet, original):
    """[old fails] the rubbish packet was replaced by a new one: "[minor] Empty XMP"."""
    touch(base / f"a.{original}")
    p = tiff_with_xmp(base / "_EXPORT" / "a_v1.tif", packet)
    before = p.read_bytes()
    for args in ((), ("--apply",)):
        assert run(base, *args) == 0
        r = row(tmp_path, p)
        assert r["action"] == "refuse" and "cannot be read whole" in r["reason"]
    assert p.read_bytes() == before


def test_which_warnings_count():
    w = pot.metadata_problem
    assert w({"File:FileType": "TIFF"}) == ""
    assert w({"ExifTool:Warning": "[minor] Possibly incorrect maker notes"}) == ""
    assert w({"ExifTool:Warning": "[minor] Empty XMP"})
    assert w({"ExifTool:Warning": "[Minor] Text was cut"})
    assert w({"ExifTool:Warning": "[minor] harmless", "ExifTool:Copy1:Warning": "Bad IFD1"}) \
        == "Bad IFD1"


@pytest.mark.parametrize("original", ["NEF", "JPG"])
def test_a_packet_exiftool_touched_without_being_asked(base, tmp_path, monkeypatch, original):
    """[old fails] every tag reads the same, so nothing noticed."""
    touch(base / f"a.{original}")
    p = tiff_with_xmp(base / "_EXPORT" / "a_v1.tif", GOOD_XMP % b"\n")
    before = p.read_bytes()
    real_run = pot.run_exiftool

    def one_byte(args, **kw):
        r = real_run(args, **kw)
        for t in p.parent.glob(f"*{pot.TEMP_MARK}*") if "-o" in args else ():
            d = t.read_bytes()
            t.write_bytes(d.replace(b">\n<dc:rights>", b"> <dc:rights>"))
        return r
    monkeypatch.setattr(pot, "run_exiftool", one_byte)
    if original == "NEF":                       # nothing is written into the XMP
        assert run(base, "--apply") == 1
        assert "the XMP changed" in row(tmp_path, p)["reason"]
        assert p.read_bytes() == before and temps_below(base) == []
    else:                                       # the origin goes into it: tags decide
        assert run(base, "--apply") == 0


# --------------------------------------------------------- M7: the archive
def archived(base):
    touch(base / "DSC_0001.NEF")
    p = jpg_only(base)
    a = base / "_EXPORT" / pot.JPG_ARCHIVE_FOLDER
    a.mkdir()
    return p, a


def test_an_archive_that_cannot_be_looked_at(base, tmp_path):
    """[old fails] Python 3.12: the whole run ended, exit 3. 3.14: tagged, and
    the JPEG no longer matched its archive."""
    p, a = archived(base)
    (a / f"{p.stem}.jxl").write_bytes(b"archive")
    before = p.read_bytes()
    with refused(a, "(OI)(CI)(RD,RA,REA,X)"):
        for args in ((), ("--apply",)):
            assert run(p, *args) == 0
            r = row(tmp_path, p)
            assert r["action"] == "refuse"
            assert "cannot tell whether it is archived" in r["reason"]
    assert p.read_bytes() == before


def test_an_archive_folder_on_a_disk_that_is_away(base, tmp_path):
    """[old fails] a junction that leads nowhere answers "not found"."""
    p, a = archived(base)
    a.rmdir()
    away = tmp_path / "away"
    away.mkdir()
    junction(a, away)
    assert pot.archive_state(p) == "absent"
    away.rmdir()
    assert pot.archive_state(p) == "unclear"
    assert run(p, "--apply") == 0
    assert "cannot tell" in row(tmp_path, p)["reason"] and tags(p) == ([], None)


def test_a_jpeg_archived_while_the_run_goes_is_not_tagged(base, tmp_path, monkeypatch):
    """[old fails] the archive was only looked for in the plan."""
    p, a = archived(base)
    between_plan_and_write(monkeypatch, lambda: touch(a / f"{p.stem}.jxl"))
    assert run(p, "--apply") == 1
    assert "already archived" in row(tmp_path, p)["reason"] and tags(p) == ([], None)


# ------------------------------------------------- M8: folders not looked into
def test_a_refused_folder_is_named_and_the_rest_is_done(base, tmp_path):
    """[old fails] not a word, exit 0."""
    good, bad = base / "good", base / "bad"
    for b in (good, bad):
        touch(b / "a.JPG")
        export_of(b, "a")
    with refused(bad):
        assert run(base) == 1
        assert run(base, "--apply") == 1
    r = report_rows(tmp_path)["bad"]
    assert r["action"] == "error" and "could not be looked into" in r["reason"]
    assert tags(good / "_EXPORT" / "TIFF16" / "a_ProPhoto-g22_v1.tif")[1] == "Source: JPEG"
    assert tags(bad / "_EXPORT" / "TIFF16" / "a_ProPhoto-g22_v1.tif") == ([], None)


@pytest.mark.parametrize("end", [".", " "], ids=["dot", "space"])
def test_a_folder_whose_name_windows_reads_otherwise(base, tmp_path, end):
    """[old fails] `roll.` beside `roll`: both "written", one never touched."""
    touch(base / "roll" / "a.JPG")
    p = export_of(base / "roll", "a")
    twin = base / ("roll" + end)
    os.mkdir("\\\\?\\" + str(twin))
    try:
        assert run(base, "--apply") == 1
        text = max((tmp_path / "_logs").glob("*_report.csv")).read_text(encoding="utf-8-sig")
        assert text.count("written") == 1 and f"{twin}\n" in text
        assert "ends in a dot or a space" in text
        assert tags(p)[1] == "Source: JPEG"
    finally:
        os.rmdir("\\\\?\\" + str(twin))


def test_a_root_whose_name_windows_reads_otherwise(base, tmp_path, capsys):
    """[old fails] the folder without the dot was tagged."""
    touch(base / "roll" / "a.JPG")
    p = export_of(base / "roll", "a")
    for name in ("roll.", "roll ", "roll.\\_EXPORT"):
        assert run(f"{base}\\{name}", "--apply") == pot.EXIT_USAGE
        assert "ends in a dot or a space" in capsys.readouterr().err
    assert tags(p) == ([], None)


def test_a_name_that_is_no_unicode_does_not_end_the_run(base, tmp_path):
    """[old fails] everything was written and then exit 3, without a report."""
    touch(base / "a.JPG")
    p = export_of(base, "a")
    odd = p.with_name("a_\ud83d.tif")
    odd.write_bytes(p.read_bytes())
    try:
        assert run(base, "--apply", "--json", tmp_path / "r.json") == 1
    finally:
        odd.unlink()
    assert tags(p)[1] == "Source: JPEG"
    text = max((tmp_path / "_logs").glob("*_report.csv")).read_text(encoding="utf-8-sig")
    assert "error,,," in text and r"a_\ud83d.tif" in text


# ---------------------------------------------------- M9: lines of overrides.csv
@pytest.mark.parametrize("line,stops", [
    (r"{away}\2024\x\_EXPORT\a.tif", True),
    ("{away}\\", True),
    (r"\\localhost\no such share\a\b.tif", True),
    (r"{base}\old name\_EXPORT\a.tif", True),
    (r"_EXPORT\a.tif", True),
    (r"{base}\gone.tif", False),
    (r"{base}\old name", False),
    (r"{base}", False),
], ids=["drive-gone", "drive-itself", "share-gone", "folder-renamed", "not-a-full-path",
        "file-gone", "folder-line-renamed", "there"])
def test_a_line_that_points_nowhere_stops_the_run(base, tmp_path, capsys, line, stops):
    """[old fails] the rule decided what the line is there to settle, and the
    warning came after the write, exit 0."""
    away = next(f"{c}:" for c in "QRSTUVWXYZ" if not os.path.exists(f"{c}:\\"))
    touch(base / "a.JPG")
    p = export_of(base, "a")
    before = p.read_bytes()
    line = line.format(away=away, base=base)
    ov = tmp_path / "ov.csv"
    ov.write_text(f"path,origin\n# {line},png\n{line},raw\n", encoding="utf-8")
    if stops:
        for args in ((), ("--apply",)):
            assert run(base, "--overrides", ov, *args) == pot.EXIT_USAGE
            err = capsys.readouterr().err
            assert "line 3:" in err and "put # before it" in err
        assert p.read_bytes() == before
        return
    assert run(base, "--overrides", ov, "--apply") == 0
    out = capsys.readouterr().out
    if line == str(base):
        assert "matched nothing" not in out and tags(p)[1] == "Source: RAW"
    else:
        assert out.index("line 3 matched nothing") < out.index("  writing:")


def test_a_line_whose_path_cannot_be_looked_at_stops_the_run(base, tmp_path, capsys):
    touch(base / "a.JPG")
    p = export_of(base, "a")
    shut = base / "shut"
    line = touch(shut / "b.tif")
    ov = tmp_path / "ov.csv"
    ov.write_text(f"path,origin\n{line},raw\n", encoding="utf-8")
    assert pot.is_there(line) is True and pot.is_there(shut / "c.tif") is False
    with refused(shut, "(OI)(CI)(RD,RA,REA,X)"):
        assert pot.is_there(line) is None
        assert run(base, "--overrides", ov, "--apply") == pot.EXIT_USAGE
    assert "line 2:" in capsys.readouterr().err and tags(p) == ([], None)


def test_an_overrides_file_that_cannot_be_looked_at_is_not_none(tmp_path, monkeypatch):
    """[old fails] on Python 3.14: no overrides, and the rules decided."""
    ov = tmp_path / "ov.csv"
    ov.write_text("path,origin\n", encoding="utf-8")
    assert pot.load_overrides(tmp_path / "none.csv") == []
    with held(ov, share=0), pytest.raises(pot.UsageError, match="cannot be read"):
        pot.load_overrides(ov)


# --------------------------------------------------------------- M11: small ones
@pytest.mark.parametrize("text", ["0", "0.0", "false", "1e5", "007"])
def test_a_comment_that_looks_like_a_number_is_somebodys(base, tmp_path, text):
    """[old fails] 0, 0.0 and false read as "no comment"."""
    touch(base / "a.JPG")
    p = export_of(base, "a")
    set_tags(p, f"-IFD0:XPComment={text}")
    before = p.read_bytes()
    assert run(base, "--apply") == 0
    assert row(tmp_path, p)["action"] == "refuse" and p.read_bytes() == before


def test_an_empty_xmp_list_may_vanish(base):
    """[old fails] exiftool leaves it out: "unexpected tag change", exit 1."""
    touch(base / "a.JPG")
    p = tiff_with_xmp(base / "_EXPORT" / "a_v1.tif",
                      GOOD_XMP % b"<dc:creator><rdf:Seq/></dc:creator><dc:source></dc:source>")
    assert run(base, "--apply") == 0
    t = pot.all_tags(p)
    assert t["XMP-dc:Rights"] == "me" and t["XMP-dc:Source"] == "" and "XMP-dc:Creator" not in t
    assert pot.tag_differences({"XMP-dc:Creator": "me"}, {}, set()) == ["XMP-dc:Creator"]
    assert pot.tag_differences({"IFD0:Artist": ""}, {}, set()) == ["IFD0:Artist"]


def pages(path, n, **kw):
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(1)
    with tifffile.TiffWriter(path) as t:
        for _ in range(n):
            t.write(rng.integers(0, 65535, (32, 48, 3), np.uint16), photometric="rgb",
                    metadata=None, **kw)
    return path


def test_an_export_of_three_pages(base, tmp_path, monkeypatch):
    """[old fails] IFD2:StripOffsets was a change. Every page is still compared."""
    touch(base / "a.JPG")
    p = pages(base / "_EXPORT" / "a_v1.tif", 4)
    before = tifffile.imread(p, key=range(4)).tobytes()
    real_run = pot.run_exiftool

    def spoil_the_last(args, **kw):
        r = real_run(args, **kw)
        for t in p.parent.glob(f"*{pot.TEMP_MARK}*") if "-o" in args else ():
            with tifffile.TiffFile(t) as tf:
                at = tf.pages[3].dataoffsets[0]
            with open(t, "r+b") as f:
                f.seek(at)
                b = f.read(1)
                f.seek(at)
                f.write(bytes([b[0] ^ 1]))
        return r
    with monkeypatch.context() as m:
        m.setattr(pot, "run_exiftool", spoil_the_last)
        assert run(base, "--apply") == 1
        assert "image data" in row(tmp_path, p)["reason"] and tags(p) == ([], None)
    assert run(base, "--apply") == 0
    assert tags(p)[1] == "Source: JPEG"
    assert tifffile.imread(p, key=range(4)).tobytes() == before


def test_a_picture_below_a_page_is_an_error(base, tmp_path):
    touch(base / "a.JPG")
    p = pages(base / "_EXPORT" / "a_v1.tif", 1, subifds=1)
    with tifffile.TiffWriter(p) as t:
        a = np.zeros((32, 48, 3), np.uint16)
        t.write(a, photometric="rgb", metadata=None, subifds=1)
        t.write(a[::2, ::2], photometric="rgb", metadata=None, subfiletype=1)
    before = p.read_bytes()
    assert run(base, "--apply") == 1
    assert "holds a picture below a page" in row(tmp_path, p)["reason"]
    assert p.read_bytes() == before


def test_a_cut_export_is_an_error(base, tmp_path):
    touch(base / "a.JPG")
    p = pages(base / "_EXPORT" / "a_v1.tif", 1)
    p.write_bytes(p.read_bytes()[:-1])
    before = p.read_bytes()
    assert run(base, "--apply") == 1
    assert "cut: " in row(tmp_path, p)["reason"] and p.read_bytes() == before


def test_a_review_names_the_tag_that_is_there_already(base, tmp_path):
    """[old fails] a photo tagged wrong earlier went to review without a word."""
    make_jpeg(base / "a.JPG", exif_args=[CRD])
    touch(base / "a.NEF")
    p = export_of(base, "a", "")
    set_tags(p, CRD, "-IFD0:XPComment=Source: RAW")
    assert run(base) == 0
    r = row(tmp_path, p)
    assert r["action"] == "review" and "already carries 'Source: RAW'" in r["reason"]


def test_icacls_left_nothing_refused(base):
    """The helper that refuses rights gives them back."""
    base.mkdir(parents=True)
    with refused(base), pytest.raises(PermissionError):
        os.listdir(base)
    assert os.listdir(base) == []
    out = subprocess.run(["icacls", str(base)], capture_output=True, check=True).stdout
    assert b"DENY" not in out
