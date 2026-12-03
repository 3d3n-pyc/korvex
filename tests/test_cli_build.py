"""`korvex build`: exit codes, flags and what gets printed."""

from __future__ import annotations

import sys

import pytest

from korvex._cli import main

CSS = "body {\n    color : red ;\n    margin : 0 ;\n}\n\n/* note */\n" * 60
BAD_JS = 'var s = "abc' + "\n// padding\n" * 200


@pytest.fixture(autouse=True)
def quiet_brotli(monkeypatch):
    """Keeps brotli out on free-threaded Python, where importing it re-enables the GIL."""
    if not getattr(sys, "_is_gil_enabled", lambda: True)():
        monkeypatch.setitem(sys.modules, "brotli", None)


@pytest.fixture
def src(tmp_path):
    """A source folder with one stylesheet."""
    root = tmp_path / "src"
    root.mkdir()
    (root / "app.css").write_text(CSS)
    return root


def run(*args: str) -> int:
    """Runs the CLI and returns its exit code."""
    with pytest.raises(SystemExit) as stop:
        main(["build", *args])
    return stop.value.code


def test_success_prints_a_summary_on_stdout(src, tmp_path, capsys):
    out = tmp_path / "out"
    assert run(str(src), "--out", str(out)) == 0
    captured = capsys.readouterr()
    assert "1 files" in captured.out and "1 minified" in captured.out
    assert (out / "app.css.gz").is_file()


def test_quiet_prints_no_summary(src, tmp_path, capsys):
    assert run(str(src), "--out", str(tmp_path / "out"), "--quiet") == 0
    assert capsys.readouterr().out == ""


def test_errors_go_to_stderr_with_exit_1(src, tmp_path, capsys):
    (src / "bad.js").write_text(BAD_JS)
    assert run(str(src), "--out", str(tmp_path / "out")) == 1
    captured = capsys.readouterr()
    assert "bad.js:1:" in captured.err and "bad.js" not in captured.out


def test_bad_path_exits_2(src, capsys):
    assert run(str(src), "--out", str(src / "dist")) == 2
    assert "korvex build:" in capsys.readouterr().err
    assert run(str(src / "missing"), "--in-place") == 2


def test_no_minify_and_no_compress(src, tmp_path):
    out = tmp_path / "out"
    assert run(str(src), "--out", str(out), "--no-minify", "--no-compress") == 0
    assert (out / "app.css").read_text() == CSS and not (out / "app.css.gz").exists()


def test_in_place_rewrites_the_source(src):
    assert run(str(src), "--in-place", "--quiet") == 0
    assert len((src / "app.css").read_text()) < len(CSS) and (src / "app.css.gz").is_file()


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need extra rights on Windows")
def test_symlinks_and_orphans_are_listed_on_stderr(src, tmp_path, capsys):
    (src / "link.css").symlink_to(src / "app.css")
    (src / "old.css.gz").write_bytes(b"x")
    assert run(str(src), "--out", str(tmp_path / "out")) == 0
    err = capsys.readouterr().err
    assert "link.css: symlink skipped" in err and "old.css.gz: orphan" in err


def test_out_or_in_place_is_required_and_exclusive(src, tmp_path):
    assert run(str(src)) == 2
    assert run(str(src), "--out", str(tmp_path / "o"), "--in-place") == 2


def test_out_that_is_a_file_exits_2(src, tmp_path, capsys):
    """A setup failure is one line and exit code 2, not a traceback."""
    target = tmp_path / "file"
    target.write_text("x")
    with pytest.raises(SystemExit) as exit_:
        main(["build", str(src), "--out", str(target)])
    assert exit_.value.code == 2
    err = capsys.readouterr().err.strip()
    assert err.startswith(f"korvex build: {target}: ") and "\n" not in err
