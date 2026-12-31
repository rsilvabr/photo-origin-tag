# photo-origin-tag — agent notes

The owner's tool, public since 12/11/2026. Tags Capture One TIFF exports with
their origin before jxl-photo encodes them. Read SPEC.md (decisions) and
README.md (use).

## Public repo, local run folder (12/11/2026)
- Nothing personal in tracked files, commits or release notes: no real folder
  names, people or places (test folders are made up, still hostile).
- The owner runs the copy in `GitHub\jxl-photo_LOCAL\origin_tag` (no git there;
  until December 2026 it was `GitHub\photo-origin-tag_LOCAL`, called `_LOCAL`
  in these notes): the two `.py` identical to the repo, the owner's
  real `overrides.csv`, `Logs\` and the checklist's
  `Logs\pastas_exportar_tiff.state.json`. The scheduled task,
  `presets_LOCAL\JXL 9 - ORIGEM + MASTERS + COPIAS.bat` and
  `presets_LOCAL\EXPORT - FALTA TIFF.bat` call that copy. The repo's
  `overrides.csv` is an empty template.
- On a release: `diff` the previous tag's `.py` against `_LOCAL` (must show
  nothing; a difference is a setting typed into a copy), then copy the two
  `.py` there. Never overwrite or delete `_LOCAL`'s `overrides.csv` or
  `Logs\`. Only when no tagger is running.

## Decisions taken (25/12/2026, v0.10.0, packed JPEGs)
The state table is `tests/test_packed_jpegs.py`: change it first, then the code.
- `archived` is asked for a JPG_only JPEG about to be written, in the plan (one
  listing per `_EXPORT`) and anew before every try of the rename (not at the
  start of the write: it cost as much and decided nothing). `archive_folders`
  holds the places of jxl-photo's nine modes; a test asks jxl-photo itself
  (`resolve_output_transcode`) for them, so a new mode or folder name there turns
  it red.
- Its MD5 in a list refuses always. A JXL of its name refuses unless it is proven
  another's (`_whose`): no `jbrd` box (a TIFF's master), or the last line of its
  name in the list beside it is the MD5 of another JPEG of that name that is there
  now, AND the list's `.jxl-md5` line is this JXL's own MD5 (a JXL that replaced
  another may have no line yet). The first v0.10.0 refused by name whatever the
  list said: camera JPEGs packed beside the originals then kept a whole event
  unmarked, with an untrue reason.
- Proven another's in the mirrored place still refuses, as before v0.10.0
  (`archive_unclear`, "its place is taken").
- `archived` by name only while nothing speaks against it: a list that names an
  unknown MD5, or another JPEG of the name without a list, is `archive_unclear`.
- Every line of a `checksums.md5` counts, not only the last one of a name.
- The two codes stay `archived` and `archive_unclear`: the window knows them.
- Not kept between two looks: the folders' listings. NTFS moves a folder's time
  with every new name, but FAT, shares and two changes in one tick do not show it.
- ExifTool is bound to a job object (`_end_with_us`): with -stay_open it does not
  end when its input does, and a killed run left one each time. It only ever
  writes temporary copies; the rename is ours.
- Not seen: an archive outside the `_EXPORT` in a folder that only a list of jobs
  names, when it is not above the JPEG.

## Decisions taken (23/12/2026, v0.9.0, the R1 round)
Plan, state table and trials: `AI_tools/261223_R1_plan.md`; what differs from it:
`AI_tools/261223_R1_coder_report.md`. The state table is `tests/test_r1_states.py`:
change it first, then the code. Where an older decision below says otherwise,
this one holds.
- One rule: a write rests on what the export and its originals were BEFORE the
  first read. `Item.seen` (`look`: size, date in ns, volume + file id, NTFS's
  change time) and `Item.beside` (`originals_of`: name, size, date of each
  original, from the folder listing the plan used) are compared at the start of
  `write_item` and before EVERY try of the rename, with the archive of a JPG_only
  JPEG (`check_unchanged`, one function for all three). A number the first
  look did not get is not compared; one that is missing now is a difference.
- The change time moves with one's own steps (attribute, hard link, date): the
  tagger does none of these to an export. The rename onto a hard-linked name
  moves it for the file's other names: a second export among them says "run
  again" and is tagged in the next run. `seen` is never taken anew after the plan.
- `-a -G1:4` numbers a tag over the whole file: the comment of page 1 arrives as
  `IFD0:Copy1:XPComment` when page 2 has one. `_plain_names` gives the plain name
  back, and two different values under one name refuse the write.
- An export on two paths is one only when the originals' folder is the same one
  (`drop_repeats`); when `_EXPORT` itself is the junction and both folders have
  originals for it, both rows are `review` (`other_name`). An override that names
  the export by another path (compared by file id) is `review` too.
- A file is taken only under the name its folder lists: the rename would give it
  the spelling it was asked for (`listed_name`).
- Ctrl+C kills this thread's exiftool before the temporary copy is deleted
  (`BaseException` in `run_exiftool`); what stays all the same is in `leftovers`.
- A folder that Windows refuses is an error (exit 1) only when it is a ROOT, at or
  below an `_EXPORT`, or has one in it; else a `skip` row and a warning.
- `beside` is listed BEFORE the originals are read.
- "Cannot look" and "cannot read" are answers of their own: `is_there` (True /
  False / None), `archive_state`, `jpeg_has_signal=None`, `siblings()` None.
  Never `os.path.exists` or `Path.exists` where the answer decides something.
- An unreadable JPEG no longer counts as "without the trace". A trace with only
  a JPEG beside it goes to review, and RAW + HEIF needs a Blue label (the two
  stricter rules, taken as the plan recommends).
- A warning about the XMP, or one not marked `[minor]` in small letters, refuses
  the write (`metadata_problem`). Tag 700 is compared as stored bytes when the
  run writes no XMP: exiftool replaces a packet it cannot parse, and no tag shows it.
- Temporary name: `<whole name>~origin-tag-tmp-<6 hex>x<pid>.tmp`. The clean-up
  takes only a whole name of that form or the two old ones, only a regular file,
  only beside its export. An id that is digits only is never one of ours. The
  walk that finds the exports finds them too: there is one walk now.
- One way to write: `-o` with every `%` as `%%c`. The copy edited in place is gone.
- A line of `overrides.csv` with neither its path nor its folder there stops the
  run (exit 2), in the simulation too.
- `--plan` only takes away: what is written comes from the fresh plan, never from
  the file. `seen` is compared there as text, so a missing number is a difference.
- For the window (jxl-photo-gui): `VERSION = "..."` as text in the file, the
  JSON's `format`, the words of `code` (`CODES` in `tests/test_r1_json_plan.py`,
  listed in the README), the exit codes, the lock file and its
  byte do not change without it.
- Not done on purpose: holding the file (Capture One's export would fail), a
  second pass for changed files, dates put back, tags written into masters, a
  memory between runs.

## Decisions taken (07/11/2026, by the owner)
- External tool, NOT inside jxl-photo: the rules are a heuristic tied to the
  owner's workflow, and jxl-photo's rule is "an unknown origin is never
  guessed". jxl-photo needs no change: its encoder inherits a
  `jxlphoto-origin` already in the TIFF (`_origin_for_output`, test `test_r2a`)
  and copies the EXIF `XPComment` into the master's Exif box.
- Write the TIFF exports (and, since 09/11, the JPG_only JPEGs), then rebuild
  the masters and the copies. Never edit existing masters.
- Comment text in English: `Source: RAW` / `JPEG` / `TIFF 8-bit` / `TIFF 16-bit`.
- (08/11) The comment also names the ORIGINAL's colour profile for JPEG/TIFF
  originals (`Source: JPEG, Adobe RGB (1998)`): the ICC description, else the
  EXIF ColorSpace (`sRGB (EXIF, no ICC)` / `Adobe RGB (EXIF, no ICC)`), else
  `no color profile`, only the NAME (never the base64 ICC). Not for RAW (the
  export carries C1's profile). In XPComment only: jxl-photo never reads it.
  "No profile" is said only of a file exiftool read cleanly (`profile_label`);
  same source type + another profile = a fact, rewritten freely; another
  source type still needs an override.
- `jxlphoto-origin` only for `jpeg` and `tiff8` (the encoder writes `tiff16`
  itself; jxl-photo has no `raw` value). Never add another `jxlphoto-*` token:
  the namespace belongs to jxl-photo.
- C1 labels: Blue = from RAW, Green = from JPEG/TIFF, Pink = rejected (still
  RAW when the machine says so).
- Do NOT use the origin to pick a bigger distance for JPEG-born photos (owner:
  small saving, not worth it for now).
- jxl-photo's recompressor counts `jxlphoto-origin:jpeg` as a hidden lossy
  generation (`--on-regeneration`). SRGB already runs with `convert`; JPG
  MOBILE is the transcoder (no such guard).

- (08/11) `pastas_exportar_tiff.py` lives here too (moved from jxl-photo's
  gitignored `AI_tools/`): the "which exports still lack a TIFF" checklist.
  Standard library only, reads the disk only; output + checks in `Logs\`.
  `_EXPORT\JPG_only` = no TIFF possible, accepted (section 7).
- (09/11) JPEGs below `_EXPORT\JPG_only` get the XPComment only, never XMP or
  a `jxlphoto-*` token, and only BEFORE their archive exists in
  `_EXPORT\JXL_jpeg` (since v0.10.0: anywhere, `archived`; tagging later would break the match
  with what the archive gives back). `write_item` checks every byte outside
  the Exif segment (`jpeg_fingerprint`). A missing RAW signal proves nothing
  in a JPEG export (the WEB recipe drops `XMP-crd`): a NEF+JPEG pair without
  it needs a Green label, else review.

## Decisions taken (11/11/2026, v0.5.0, after the Fable audit)
- (Until v0.8.0) A path with `%`: Python copies the file and exiftool edits the copy in place
  (`-overwrite_original`); without `%` it stays `-o`, the measured route of
  every real file. `%%` is no escape in exiftool 13.59, and `-o %d%f...%e`
  breaks on a folder like `a%c`. See `write_item`.
- A NEF+JPEG pair without the RAW signal counts as JPEG only with a Green
  label, in TIFF exports too (the 752 real cases all have it). No new colour.
- `XMP-crd` does not come only from the NEF: NX Studio's JPEG has it (14 real
  cases). If the JPEG beside carries the signal, the export's signal proves
  nothing and the label decides (`jpeg_has_signal`, `_jpegs_with_signal`). A
  JPEG that cannot be read counted as not carrying it until v0.8.0.
- Exit codes: 0 ok, 1 a file errored, 2 usage/config, 3 aborted (the report is
  written anyway). `UsageError` is the way to exit 2.
- Roots become absolute with `os.path.abspath`, NOT `Path.resolve()` (it
  follows junctions and swaps a mapped letter for UNC; the overrides' `G:\...`
  would stop matching).
- A comment that is not exactly one of this script's is someone else's, even
  if it starts with `Source: `: refused always, override or not.
- The 132 JPEGs of `JPG_only` in review stay without a comment (they were all
  archived on 10/11).
- (v0.6.0) Plan item A11 is an OPTION, `--trio-blue-raw` (`TRIO_BLUE_IS_RAW`,
  off in the script): a RAW+JPEG+TIFF trio with a Blue label → RAW (a NEF trio
  also needs the signal); any other label → review. The owner's presets
  (scheduled task and `JXL 9`) pass it.
- Part C: the scheduled task (`jxl-photo_LOCAL\run_scheduled_presets.cmd`)
  runs the tagger before SYNC PHOTOS and stops the day at exit code >= 2;
  `JXL 9` stops after its step 2 at >= 2.

## Decisions taken (12/11/2026, v0.7.0, after the Opus review)
The review is `AI_tools/261112_Opus_review_bugs-melhorias.md` (F1-F8); the
owner said "fix everything", and the options it recommended were taken.
- F1: the scheduled task and `JXL 9` pass `G:\` (the drive), not year
  folders: the same scope as SYNC PHOTOS / JPG ONLY, which read all of G:. A
  year list left 2027 out, and a year folder not there yet stopped the day.
  `SKIP_DIRS` (`$RECYCLE.BIN`, `System Volume Information`) is never entered;
  `find_exports` filters names before making a Path (G: is 1.4 M files). The
  two walks (temps, exports) stay separate: the second costs ~4 s (measured).
  The checklist scans every `ROOT\<yyyy>` from `YEARS_FROM` (2024) on.
- F2: every run starts with `exiftool -ver` (`exiftool_version`): without a
  working exiftool, exit 2. Before, every export read as unreadable: exit 1,
  and the scheduled task went on.
- F3: the summary prints before the report; a report that cannot be written
  (open in Excel) goes to `log_dir()` with a WARNING, never exit 3 by itself.
- F4: `--max-rewrites N` (`MAX_REWRITES`, None in the script): with --apply,
  more than N writes that change tags an earlier run wrote (`Item.rewrite`:
  a comment of ours replaced, a token removed; the reason says `replaces ...`
  / `removes ...`) = nothing written, exit 4 (`EXIT_TOO_MANY_REWRITES`). New
  exports never count. The scheduled task passes 50; `JXL 9` (simulation
  first, a human answers) passes none.
- F5: an `--overrides` path that does not exist = exit 2 (the default file
  missing is still the empty template).
- F6: one --apply at a time: `Logs\photo_origin_tag.lock`, `msvcrt.locking`
  on `LOCK_BYTE` (past the text, so the holder's PID can be read), dropped by
  the OS when the process dies. A second --apply exits 2 before it cleans
  temps. Simulations take no lock.
- F7: the checklist's GET checks Host too (DNS rebinding); `save_state` writes
  under a lock; the page sends one save at a time, the newest last.
- F8: `profile_label` uses the `*_FILETYPES` settings (BigTIFF). A `[minor]`
  warning still means "not read cleanly" (the 08/11 decision stays), but the
  reason names it (`profile_problem`), and says when an earlier profile is
  kept. A TIFF depth that was read but is not 8/16 says so
  (`_depth_review`). Plain progress lines when stdout is not a console;
  stderr in UTF-8.

## Decisions taken (15/11/2026, v0.8.0, the I/O round)
The round after jxl-photo's I/O round of 14/11. Report
`AI_tools/261115_Claude_report_io-optimizations.md`; probes and results in
`AI_tools/261115_io_proofs/`.
- What a cold run costs is OPENING files, not reading them. exiftool reads
  ~300 KB (counted by the process) per TIFF export and ~90 KB per camera JPEG
  with `-fast2` (up to 3.5 MB without it); no big file is read in full. The
  owner's on-access antivirus scans a file on its first open: ~19 ms and
  ~357 KB read per cold file on the HDD (an attributes-only open: 0.7 ms). It
  keeps the verdict for a while (a re-open an hour later costs 1 ms), but the
  exports opened on 14/11 10:00 were scanned again at 00:09 on 15/11.
- `SKIP_DIRS` gains `CaptureOne` (Capture One's settings and cache, never an
  export): 793 000 of the 1.36 M names the walk listed, including the caches
  behind 435 `CaptureOne\Cache` junctions on another disk; cold walk 72 -> 51 s,
  cached 2.3 -> 1.1 s. Other junctions are still followed, as jxl-photo's
  `rglob` does (on G: every junction is such a Cache).
- `OPEN_AHEAD = 400`: while exiftool reads a batch, a thread opens and closes
  the next files (no data read, no answer changed; 0 = off). It helps when the
  antivirus has to scan (cold NEFs 36.8 -> 23.4 ms a file, camera JPEGs
  25.1 -> 21.6, older TIFFs 43.6 -> 37.8) and is neutral when it already knows
  the files (exports after a cache flush, by halves, 23.5 -> 23.0; one full run
  each, 207.5 -> 219.3 s, within the run-to-run noise).
- Not done: stub/partial reads (exiftool's TIFF reader always reads the last
  64 bytes, `IdentifyTrailer`, with or without `-fast`; the antivirus reads the
  tail anyway, and a fresh Capture One export keeps its IFDs at the end); a
  cross-run cache (the 12/11 verdict stands; it is the only way below the
  antivirus floor); the writes (already one exiftool write per file, 1
  physical read + 1 write; a run writes 0-18 files); the checklist (directory
  listings only).
- Outside the code: NTFS last-access updates are on for G:
  (`DisableLastAccess = 2`), so every run, a simulation too, writes ~40-110 MB
  of file records there; an antivirus exclusion for G: would remove most of a
  cold run, for every tool that reads G:. Both are the owner's decisions.
- To measure cold without admin rights: read 72 GB of big files the tagger
  never opens (`evict.py` in the proofs folder) - the file cache empties, the
  antivirus verdicts stay.

## Rules for changes
- Settings live at the top of `photo_origin_tag.py`; never repeat them as
  literals.
- exiftool only through `run_exiftool` (UTF-8 argfile, WindowsLongPath).
- Every file test uses a hostile path (Japanese + `[ ]` + space + `%`). The
  `library` and `base` fixtures run twice, on `HOSTILE` and on
  `HOSTILE_NO_PERCENT` (the same without the `%`), as every real file is.
- A write goes through `write_item`: export and originals unchanged since the
  plan → exiftool `-o` temp copy in the same folder → image bytes + ICC + XMP
  packet + every other tag checked → flush → unchanged again → `os.replace`.
  Anything that differs is an error; the export stays.
- Never edit the owner's library in tests: it is `D:` (it was `G:` until
  December 2026; `G:` in these notes means it). Test on copies (scratch folder or `E:\TESTE`).
- Commits: the owner's authorship only, no Co-Authored-By / session trailers.
- On the owner's machine `py` alone starts 3.15: always give the version.
  `py -3.12` has pytest.

## Speed (v0.2.0, measured 07/11/2026)
- One persistent exiftool per worker (`ExifToolProcess`, `-stay_open`, UTF-8
  args on stdin, `-echo4` marker for stderr). 40 real exports, 6.7 GB, HDD D:,
  unbuffered copies (robocopy /J) + write-cache flush in the timing: v0.1.0
  87 s, v0.2.0 66 s; `--workers 2` 74 s; reading 25 files ahead (tried and
  removed) 66 s = no gain. The run moves ~205 MB/s = the HDD's limit. Do not
  add staging/batching/parallelism for one HDD without a new measurement.
- Planning, measured 15/11 on G:\ (8774 exports, 12 157 files read, read only):
  cold as found (the antivirus scanning) 439 s = walk 86 s + exports 263 s
  (30 ms a file) + originals 86 s; after a cache flush (antivirus warm) 324 s;
  warm 98 s (exiftool's CPU: 8 ms a TIFF export, 5 ms a JPEG). With the 15/11
  changes the walk is 51 s cold, and the antivirus wait overlaps exiftool's
  work (see the decisions of 15/11). The `OPEN_AHEAD` thread opens files
  only; reading their data ahead was not tried for the planning.

## State (31/12/2026)
- v0.10.1 (the set-aside folder, tiff-workflow's unfinished copies): 765 tests; the new
  ones in `tests/test_io_fixes.py`. Goes out with JXL Photo 3.0.0-beta2.
- v0.10.0 (packed JPEGs): 763 tests; the new ones in `tests/test_packed_jpegs.py`.

## State (23/12/2026)
- v0.9.0 (R1): 611 tests, Python 3.12 to 3.15; new ones in `tests/test_r1_*.py`
  (helpers in `tests/r1_help.py`). Copies of 26 real exports and 2 real JPEGs: the
  same bytes and rows as v0.8.0, and the same decision for all 8,806 exports of
  the owner's library (both versions simulated, 2026-12-23). The owner's copy in
  `jxl-photo_LOCAL\origin_tag` is v0.9.0.

## State (15/11/2026)
- v0.8.0 (the I/O round): `SKIP_DIRS` with `CaptureOne`, `OPEN_AHEAD`; 180
  tests (the 10 new ones in `tests/test_io_fixes.py`, the [old fails] ones
  fail on v0.7.0; six mutations caught). Proved: the same 28 exports written
  byte for byte as v0.7.0 on real copies (both write routes), the same
  reports; simulation of G:\ with the scheduled task's arguments: the same
  8774 report rows as v0.7.0, exit 0. Released on 15/11 (tag v0.8.0) and
  copied to `_LOCAL` the same day (its v0.7.0 copy was identical to the tag);
  the scheduled task and `JXL 9` pass the same arguments, nothing else
  changed there.

## State (12/11/2026)
- v0.7.0 (the 12/11 review, F1-F8): 170 tests (146 before; the 24 new ones in
  `tests/test_review_fixes.py` and `tests/test_pastas_exportar_tiff.py`, and
  the ones marked [old fails] were run against v0.6.0 and fail there).
  Released on 12/11 (tag v0.7.0) and copied to `_LOCAL` the same day, together
  with the `.cmd` / `JXL 9` changes: root `G:\`; the scheduled task also passes
  `--max-rewrites 50` and sends the tagger's output to
  `jxl-photo_LOCAL\Logs\photo_origin_tag_scheduled.log` (backups
  `.bak_261112_before_v0.7.0`). They go together: v0.6.0 does not know
  `--max-rewrites`.
- Measured on G: (read only): `find_exports` on the whole drive found the
  same 8774 exports in 4 s and 33 MB (v0.6.0 with `G:\`: 20 s and 656 MB);
  1.4 M files, walk 40 s cold / 4 s cached; 0 exports outside 2024-2026, none
  in `$RECYCLE.BIN`. Simulation with `G:\ --trio-blue-raw --max-rewrites 50`:
  8774 exports, 8410 of the 8428 TIFF rows with the 08/11 action/origin and
  the 18 `DSCF` trios `write raw`, `JPG_only` 214 `ok` + 132 `review`, 0
  rewrites, 0 `error`, exit 0, 635 s with a cold disk cache (exports 6:49,
  original TIFFs 1:05, original JPEGs 2:27).

## State (11/11/2026)
- v0.6.0: `--trio-blue-raw` (A11 as an option), 146 tests. Simulation on
  G:\2024-2026 with it (read only): 8774 exports, 18 `write raw` (all `DSCF`
  trios, Blue), 6 TIFFs + 132 `JPG_only` JPEGs in review, 0 `error`. The 18
  get written by the next scheduled run (Part C), not by this session.
- v0.5.0 (audit fixes, Parts A and B of
  `AI_tools/261111_Fable_plan_audit-fixes.md`): 136 tests (63 before). The
  audit, the plan and the coder's reports are in `AI_tools/`. Reviewed on
  11/11 with a simulation on G:\2024-2026 (read only): 8774 exports, 0 `write`,
  0 `error`; every one of the 8428 TIFF rows has the action and origin of the
  08/11 report, the 346 `JPG_only` JPEGs are 214 `ok` + 132 `review`. Nothing
  was written to G: by this work.
- Since 10/11 all 346 JPEGs of `JPG_only` have their archive in `JXL_jpeg`
  (214 with the comment, 132 in review and now refused as "already archived").

## State (08/11/2026)
- v0.3.0: the original's colour profile in the comment, 36 tests. Simulation
  on G:\2026 (1434 exports, classification unchanged): JPEG originals mostly
  WITHOUT ICC (EXIF sRGB 77, EXIF Adobe 26 from Nikon D810/Zf/Z7/Z8), Xiaomi
  `sRGB EOTF with DCI-P3 Color Gamut` 74, 4 with nothing (WhatsApp/scan);
  TIFF originals: Elle V2/V4 g22 150, Nikon Adobe RGB 7, ProPhoto RGB 1.
- v0.2.0 (stay_open exiftool, --workers), 29 tests. v0.1.0 committed (tag v0.1.0). Simulation on G:\2024-2026: 7154 exports → jpeg 1971,
  tiff8 7, tiff16 965, raw 4208, review 3 (JPG+TIF with the same name, listed
  in `_LOCAL`'s overrides.csv as comments). Applied to 20 real copies (every rule/year):
  pixels, ICC and Deflate unchanged; only XPComment, dc:Relation,
  XMPToolkit and strip offsets differ; jxl-photo's master inherits both tags.
- Applied to the TIFFs of G:\2024-2026 on 08-09/11 (exit 0). v0.4.0 (JPG_only
  JPEGs, 63 tests) applied to G:'s 9 JPG_only folders on 09/11, before any
  archive existed: 346 JPEGs → 214 tagged (raw 162, jpeg 50, tiff16 2), 132
  left for review; an independent hash found no byte changed outside Exif.

## Pending list
The owner keeps one list of everything still pending, across all repos, in
`../PENDENCIAS.md` (the folder above this repo, outside git, in Portuguese).
Read it when asked what is left to do. When work here finishes an item, leaves
something for later, or waits on a decision from the owner, update that file in
the same session: remove what is done, add what is new. It is private: never
copy its contents into tracked files, commits or release notes.
