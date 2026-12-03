"""The build engine: minify with korpress, write .gz and .br variants."""

from __future__ import annotations

import gzip
import os
import sys
from pathlib import Path

import pytest

from korvex import App
from korvex._build import build
from korvex.testing import TestClient

GIL_ON = getattr(sys, "_is_gil_enabled", lambda: True)()
# Symlinks need extra rights on Windows, and Unix file modes don't apply there.
unix_only = pytest.mark.skipif(sys.platform == "win32", reason="symlinks and file modes are Unix features")
CSS = "body {\n    color : red ;\n    margin : 0 ;\n}\n\n/* note */\n" * 60
JS = "function  add ( a , b ) {\n    // sum\n    return a + b ;\n}\n\n" * 50
HTML = "<html>\n  <body>\n    <!-- hi -->\n    <p>  hello   world  </p>\n  </body>\n</html>\n" * 30
BAD_JS = 'var s = "abc' + "\n// padding\n" * 200


@pytest.fixture(autouse=True)
def quiet_brotli(monkeypatch):
    """Keeps brotli out on free-threaded Python, where importing it re-enables the GIL."""
    if not GIL_ON:
        monkeypatch.setitem(sys.modules, "brotli", None)


@pytest.fixture
def src(tmp_path):
    """A small site with every kind of file the build treats differently."""
    root = tmp_path / "src"
    (root / "sub").mkdir(parents=True)
    (root / "app.css").write_text(CSS)
    (root / "index.html").write_text(HTML)
    (root / "sub" / "app.js").write_text(JS)
    (root / "lib.min.js").write_text(JS)
    (root / "tiny.css").write_text("a { color : red }\n")
    (root / "logo.png").write_bytes(os.urandom(4096))
    return root


def test_out_dir_minifies_and_leaves_the_source(src, tmp_path):
    out = tmp_path / "out"
    report = build(src, out)
    assert (src / "app.css").read_text() == CSS
    for rel in ("app.css", "index.html", "sub/app.js"):
        assert 0 < (out / rel).stat().st_size < (src / rel).stat().st_size
    assert (out / "lib.min.js").read_text() == JS
    assert (out / "logo.png").read_bytes() == (src / "logo.png").read_bytes()
    assert report.minified == 4  # css, html, js and tiny.css; not lib.min.js
    assert report.errors == [] and report.bytes_after < report.bytes_before


@unix_only
def test_modes_are_kept(src, tmp_path):
    (src / "app.css").chmod(0o640)
    out = tmp_path / "out"
    build(src, out)
    assert (out / "app.css").stat().st_mode & 0o777 == 0o640
    assert (out / "app.css.gz").stat().st_mode & 0o777 == 0o640


def test_rejected_js_keeps_its_original_and_is_still_compressed(src, tmp_path):
    (src / "bad.js").write_bytes(BAD_JS.encode())  # bytes: Windows text mode would write \r\n
    out = tmp_path / "out"
    report = build(src, out)
    assert (out / "bad.js").read_bytes() == BAD_JS.encode()
    assert gzip.decompress((out / "bad.js.gz").read_bytes()) == BAD_JS.encode()
    assert len(report.errors) == 1 and report.errors[0].startswith("bad.js:1:")


def test_non_utf8_js_is_reported_and_kept(src, tmp_path):
    raw = b"var a = '\xe9';\n" + b"// padding\n" * 200
    (src / "latin.js").write_bytes(raw)
    out = tmp_path / "out"
    report = build(src, out)
    assert (out / "latin.js").read_bytes() == raw
    assert len(report.errors) == 1 and "UTF-8" in report.errors[0]


def test_gzip_variant_matches_the_minified_file_and_is_reproducible(src, tmp_path):
    first, second = tmp_path / "one", tmp_path / "two"
    build(src, first)
    build(src, second)
    minified = (first / "app.css").read_bytes()
    assert gzip.decompress((first / "app.css.gz").read_bytes()) == minified
    for gz in first.rglob("*.gz"):
        assert gz.read_bytes() == (second / gz.relative_to(first)).read_bytes()


@pytest.mark.skipif(not GIL_ON, reason="brotli isn't used on free-threaded Python")
def test_brotli_variant_is_written_when_available(src, tmp_path):
    brotli = pytest.importorskip("brotli")
    out = tmp_path / "out"
    report = build(src, out)
    assert brotli.decompress((out / "app.css.br").read_bytes()) == (out / "app.css").read_bytes()
    assert report.br >= 1 and report.notes == []


def test_small_and_binary_files_are_not_compressed(src, tmp_path):
    (src / "bundle.js.gz").write_bytes(b"x" * 2000)
    out = tmp_path / "out"
    build(src, out)
    names = {p.name for p in out.rglob("*")}
    assert "tiny.css.gz" not in names and "logo.png.gz" not in names
    assert "bundle.js.gz.gz" not in names
    assert (out / "bundle.js.gz").read_bytes() == b"x" * 2000


def test_a_variant_that_is_not_smaller_is_not_written_and_stale_is_deleted(tmp_path):
    root = tmp_path / "site"
    root.mkdir()
    (root / "noise.txt").write_bytes(os.urandom(1100))
    (root / "noise.txt.gz").write_bytes(b"stale")
    build(root, None)
    assert not (root / "noise.txt.gz").exists()


def test_without_korpress_notes_it_and_still_compresses(src, tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "korpress", None)
    out = tmp_path / "out"
    report = build(src, out)
    assert any("korpress" in n and "skipped" in n for n in report.notes)
    assert (out / "app.css").read_text() == CSS and (out / "app.css.gz").is_file()
    assert report.minified == 0


def test_without_brotli_notes_it_and_still_writes_gzip(src, tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "brotli", None)
    out = tmp_path / "out"
    report = build(src, out)
    assert any("brotli" in n and "skipped" in n for n in report.notes)
    assert (out / "app.css.gz").is_file() and not (out / "app.css.br").exists() and report.br == 0


def snapshot(root: Path) -> dict[str, bytes]:
    """Maps every file under `root` to its bytes."""
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_in_place_is_idempotent_and_variants_are_newer(src):
    build(src, None)
    first = snapshot(src)
    again = build(src, None)
    assert snapshot(src) == first and again.minified == 0
    for gz in src.rglob("*.gz"):
        assert gz.stat().st_mtime_ns >= gz.with_suffix("").stat().st_mtime_ns


def test_out_inside_src_and_src_inside_out_are_refused(src):
    with pytest.raises(ValueError, match="contain each other"):
        build(src, src / "dist")
    with pytest.raises(ValueError, match="contain each other"):
        build(src, src.parent)
    with pytest.raises(ValueError, match="contain each other"):
        build(src, src)


def test_missing_source_is_refused(tmp_path):
    with pytest.raises(ValueError, match="not found"):
        build(tmp_path / "nope", None)


@unix_only
def test_symlinks_are_skipped_and_reported(src, tmp_path):
    (src / "link.css").symlink_to(src / "app.css")
    (src / "linkdir").symlink_to(src / "sub", target_is_directory=True)
    out = tmp_path / "out"
    report = build(src, out)
    assert sorted(report.symlinks) == ["link.css", "linkdir"]
    assert not (out / "link.css").exists() and not (out / "linkdir").exists()


def test_orphan_variants_are_reported_not_deleted(src, tmp_path):
    (src / "gone.css.gz").write_bytes(b"old")
    out = tmp_path / "out"
    report = build(src, out)
    assert report.orphans == ["gone.css.gz"]
    assert (out / "gone.css.gz").read_bytes() == b"old"


def test_no_minify_and_no_compress(src, tmp_path):
    out = tmp_path / "out"
    report = build(src, out, minify=False, compress=False)
    assert report.minified == 0 and report.gz == 0 and report.notes == []
    assert snapshot(out) == snapshot(src)


def test_round_trip_through_static_precompressed(src, tmp_path):
    out = tmp_path / "out"
    build(src, out)
    app = App()
    app.static("/static", out, precompressed=True)
    with TestClient(app) as client:
        r = client.get("/static/app.css", headers={"Accept-Encoding": "gzip"})
    assert r.status == 200 and r.headers["Content-Encoding"] == "gzip"
    assert gzip.decompress(r.body) == (out / "app.css").read_bytes()


def test_out_does_not_copy_variants_of_a_source(tmp_path):
    """A .gz next to its source is not copied; a real archive is."""
    root = tmp_path / "s"
    root.mkdir()
    (root / "app.js").write_text(JS)
    (root / "app.js.zst").write_bytes(b"OLD")
    (root / "release.tar.gz").write_bytes(b"ARCHIVE")
    report = build(root, tmp_path / "o", minify=False, compress=False)
    assert not (tmp_path / "o" / "app.js.zst").exists()
    assert (tmp_path / "o" / "release.tar.gz").read_bytes() == b"ARCHIVE"
    assert report.orphans == []


def test_out_removes_leftover_variants(tmp_path):
    """Variants left in out by an earlier build are removed."""
    root, out = tmp_path / "s", tmp_path / "o"
    root.mkdir()
    out.mkdir()
    (root / "a.css").write_text("a{}")
    for suffix in (".gz", ".br", ".zst"):
        (out / ("a.css" + suffix)).write_bytes(b"OLD")
    build(root, out)
    assert sorted(p.name for p in out.iterdir()) == ["a.css"]


def test_in_place_minify_removes_zst(tmp_path):
    """Rewriting a file in place drops its stale .zst."""
    root = tmp_path / "s"
    root.mkdir()
    (root / "app.css").write_text(CSS)
    (root / "app.css.zst").write_bytes(b"OLD")
    build(root, None, compress=False)
    assert not (root / "app.css.zst").exists()


@unix_only
def test_out_never_writes_through_links(tmp_path):
    """A symlink or hard link at the target is replaced, not written through."""
    root, out, victim = tmp_path / "s", tmp_path / "o", tmp_path / "victim.txt"
    root.mkdir()
    out.mkdir()
    victim.write_text("keep")
    (root / "a.txt").write_text("new")
    (root / "b.txt").write_text("new")
    (out / "a.txt").symlink_to(victim)
    os.link(victim, out / "b.txt")
    build(root, out, minify=False, compress=False)
    assert victim.read_text() == "keep"
    assert (out / "a.txt").read_text() == "new" and not (out / "a.txt").is_symlink()
    assert (out / "b.txt").read_text() == "new"


@unix_only
def test_out_refuses_symlinked_folder_and_directory_target(tmp_path):
    """A symlinked folder or a folder in place of a file is an error, nothing is written."""
    root, out, elsewhere = tmp_path / "s", tmp_path / "o", tmp_path / "else"
    (root / "sub").mkdir(parents=True)
    out.mkdir()
    elsewhere.mkdir()
    (root / "sub" / "x.txt").write_text("x")
    (root / "d.txt").write_text("d")
    (out / "sub").symlink_to(elsewhere)
    (out / "d.txt").mkdir()
    report = build(root, out, minify=False, compress=False)
    assert len(report.errors) == 2
    assert list(elsewhere.iterdir()) == []


@unix_only
@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root ignores permissions")
def test_unreadable_file_is_an_error_and_run_continues(tmp_path):
    """An unreadable file is recorded as `path: reason`; the others are still built."""
    root = tmp_path / "s"
    root.mkdir()
    (root / "a.css").write_text(CSS)
    (root / "b.css").write_text(CSS)
    (root / "a.css").chmod(0)
    report = build(root, None, compress=False)
    assert len(report.errors) == 1 and report.errors[0].startswith("a.css: ")
    assert report.minified == 1


def test_out_that_is_a_file_raises_oserror(tmp_path):
    """A setup failure surfaces as OSError for the CLI to report."""
    root = tmp_path / "s"
    root.mkdir()
    (tmp_path / "o").write_text("x")
    with pytest.raises(OSError):
        build(root, tmp_path / "o")


def test_orphans_only_for_compressible_bases(tmp_path):
    """`release.tar.gz` is not an orphan, `gone.css.gz` is."""
    root = tmp_path / "s"
    root.mkdir()
    (root / "release.tar.gz").write_bytes(b"A")
    (root / "gone.css.gz").write_bytes(b"A")
    assert build(root, None).orphans == ["gone.css.gz"]
