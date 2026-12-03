"""The engine behind `korvex build`: minify and precompress a folder of static files."""

from __future__ import annotations

import gzip
import importlib
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MINIFY_EXTENSIONS = frozenset({".html", ".htm", ".css", ".js", ".mjs", ".cjs"})
COMPRESS_EXTENSIONS = frozenset(
    {".html", ".htm", ".css", ".js", ".mjs", ".cjs", ".json", ".map", ".svg", ".xml", ".txt", ".webmanifest", ".wasm"}
)
VARIANT_SUFFIXES = (".gz", ".br", ".zst")
MIN_COMPRESS_SIZE = 1024


@dataclass
class BuildReport:
    """What a build did: counts, sizes, and anything worth telling the user."""

    files: int = 0
    minified: int = 0
    gz: int = 0
    br: int = 0
    bytes_before: int = 0
    bytes_after: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    symlinks: list[str] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)

    def summary(self) -> str:
        """One plain line: files seen, files minified, variants written, and sizes."""
        return (
            f"{self.files} files, {self.minified} minified, {self.gz} gzip and {self.br} brotli written, "
            f"{self.bytes_before} -> {self.bytes_after} bytes"
        )


def _load(name: str) -> Any:
    """Imports an optional module on demand, or returns None when it is not installed."""
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


def _check_roots(src: Path, out: Path | None) -> None:
    """Raises ValueError if `src` is missing or if `src` and `out` overlap."""
    if not src.is_dir():
        raise ValueError(f"source folder not found: {src}")
    if out is None:
        return
    a, b = src.resolve(), out.resolve()
    if a == b or a in b.parents or b in a.parents:
        raise ValueError("the output folder and the source folder must not contain each other")


def _walk(src: Path, report: BuildReport) -> list[Path]:
    """Lists the regular files under `src` (relative, sorted), noting symlinks it skips."""
    found: list[Path] = []
    for base, dirs, names in os.walk(src):
        dirs.sort()
        for d in list(dirs):
            if (Path(base) / d).is_symlink():
                dirs.remove(d)
                report.symlinks.append(str((Path(base) / d).relative_to(src)))
        for name in sorted(names):
            path = Path(base) / name
            rel = path.relative_to(src)
            if path.is_symlink():
                report.symlinks.append(str(rel))
            else:
                found.append(rel)
    return found


def _copy_tree(src: Path, out: Path, files: list[Path]) -> None:
    """Copies the given files from `src` to `out`, keeping their mode."""
    out.mkdir(parents=True, exist_ok=True)
    for rel in files:
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src / rel, target)
        shutil.copymode(src / rel, target)


def _write_atomic(target: Path, data: bytes, mode: int) -> None:
    """Writes `data` to `target` through a temp file in the same folder, then renames it."""
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            os.fchmod(f.fileno(), mode)
        os.replace(name, target)
    except BaseException:
        if os.path.lexists(name):
            os.unlink(name)
        raise


def _minify(path: Path, rel: Path, data: bytes, mode: int, korpress: Any, report: BuildReport) -> bytes:
    """Minifies one file when it can be, and returns its (possibly new) bytes."""
    kind = korpress.kind_of(path)
    if kind is None or ".min." in path.name or path.suffix.lower() not in MINIFY_EXTENSIONS:
        return data
    try:
        small = korpress.minify(data.decode("utf-8"), kind).encode("utf-8")
    except UnicodeDecodeError:
        report.errors.append(f"{rel}: not valid UTF-8, left as is")
    except korpress.KorpressError as err:
        report.errors.append(f"{rel}:{getattr(err, 'line', 0)}:{getattr(err, 'column', 0)}: {err}")
    else:
        if len(small) < len(data):
            _write_atomic(path, small, mode)
            report.minified += 1
            return small
    return data


def _variant(path: Path, suffix: str, packed: bytes | None, data: bytes, mode: int) -> bool:
    """Writes `path+suffix` if `packed` is smaller than `data`, else removes a stale one."""
    target = path.with_name(path.name + suffix)
    if packed is not None and len(packed) < len(data):
        _write_atomic(target, packed, mode)
        return True
    if target.is_file() and not target.is_symlink():
        target.unlink()
    return False


def _compress(path: Path, data: bytes, mode: int, brotli: Any, report: BuildReport) -> None:
    """Writes the gzip (and brotli, if available) variants of one file."""
    if len(data) < MIN_COMPRESS_SIZE or path.suffix.lower() not in COMPRESS_EXTENSIONS:
        return
    if _variant(path, ".gz", gzip.compress(data, 9, mtime=0), data, mode):
        report.gz += 1
    if brotli is not None and _variant(path, ".br", brotli.compress(data, quality=11), data, mode):
        report.br += 1


def _find_orphans(root: Path, files: list[Path], report: BuildReport) -> None:
    """Reports `.gz` and `.br` files whose original is gone (they are not deleted)."""
    known = set(files)
    for rel in files:
        if rel.suffix in (".gz", ".br") and rel.with_suffix("") not in known:
            report.orphans.append(str(rel))


def _process(root: Path, files: list[Path], minify: bool, compress: bool, report: BuildReport) -> None:
    """Minifies then compresses every file under `root`, source first so variants are newer."""
    korpress = _load("korpress") if minify else None
    brotli = _load("brotli") if compress else None
    if minify and korpress is None:
        report.notes.append("minification skipped: korpress is not installed")
    if compress and brotli is None:
        report.notes.append("brotli skipped: brotli is not installed")
    for rel in files:
        path = root / rel
        if path.name.lower().endswith(VARIANT_SUFFIXES):
            continue
        data = path.read_bytes()
        mode = stat.S_IMODE(path.stat().st_mode)
        report.bytes_before += len(data)
        if korpress is not None:
            data = _minify(path, rel, data, mode, korpress, report)
        report.bytes_after += len(data)
        if compress:
            _compress(path, data, mode, brotli, report)


def build(src: Path, out: Path | None, *, minify: bool = True, compress: bool = True) -> BuildReport:
    """Minifies and precompresses the static files in `src`.

    With `out` given, the folder is copied there first and `src` is left alone;
    with `out=None` the files are changed in place. Symlinks are skipped and
    reported. Raises `ValueError` if `src` is missing or if `src` and `out`
    contain each other.
    """
    _check_roots(src, out)
    report = BuildReport()
    files = _walk(src, report)
    root = src
    if out is not None:
        _copy_tree(src, out, files)
        root = out
    report.files = sum(1 for f in files if not f.name.lower().endswith(VARIANT_SUFFIXES))
    _process(root, files, minify, compress, report)
    _find_orphans(root, files, report)
    return report
