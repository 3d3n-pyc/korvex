"""The engine behind `korvex build`: minify and precompress a folder of static files."""

from __future__ import annotations

import gzip
import importlib
import os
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


def _reason(error: OSError) -> str:
    """The short reason of an OS error, without the Python class name."""
    return error.strerror or str(error)


def _is_variant(rel: Path) -> bool:
    """True if the file name ends in `.gz`, `.br` or `.zst`."""
    return rel.name.lower().endswith(VARIANT_SUFFIXES)


def _safe_dir(root: Path, parent: Path) -> Path:
    """Creates the folders of `parent` under `root` one by one, refusing symlinks and files."""
    current = root
    for part in parent.parts:
        current = current / part
        if current.is_symlink():
            raise OSError(f"{current} is a symlink, refusing to write through it")
        if not current.exists():
            current.mkdir()
        elif not current.is_dir():
            raise NotADirectoryError(f"{current} is not a folder")
    return current


def _copy_one(src: Path, out: Path, rel: Path) -> None:
    """Copies one file into `out` through a temp file, never through a symlink or a hard link."""
    folder = _safe_dir(out, rel.parent)
    target = folder / rel.name
    if target.is_dir():
        raise IsADirectoryError(f"{target} is a folder")
    source = src / rel
    _write_atomic(target, source.read_bytes(), stat.S_IMODE(source.stat().st_mode))
    if rel.suffix.lower() not in VARIANT_SUFFIXES:
        for suffix in VARIANT_SUFFIXES:
            Path(str(target) + suffix).unlink(missing_ok=True)


def _copy_tree(src: Path, out: Path, files: list[Path], report: BuildReport) -> list[Path]:
    """Copies the files to `out` and returns those that made it.

    A `.gz`, `.br` or `.zst` file is not copied when its source file exists,
    and any variant left in `out` by an earlier build is removed.
    """
    out.mkdir(parents=True, exist_ok=True)
    known = set(files)
    kept: list[Path] = []
    for rel in files:
        if _is_variant(rel) and rel.with_suffix("") in known:
            continue
        try:
            _copy_one(src, out, rel)
            kept.append(rel)
        except OSError as err:
            report.errors.append(f"{rel}: {_reason(err)}")
    return kept


def _write_atomic(target: Path, data: bytes, mode: int) -> None:
    """Writes `data` to `target` through a temp file in the same folder, then renames it."""
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        # By path, not os.fchmod: Windows only has fchmod from Python 3.13.
        os.chmod(name, mode)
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
            Path(str(path) + ".zst").unlink(missing_ok=True)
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
        base = rel.with_suffix("")
        if rel.suffix in (".gz", ".br") and base not in known and base.suffix.lower() in COMPRESS_EXTENSIONS:
            report.orphans.append(str(rel))


def _process_one(root: Path, rel: Path, korpress: Any, brotli: Any, compress: bool, report: BuildReport) -> None:
    """Minifies then compresses one file under `root`."""
    path = root / rel
    data = path.read_bytes()
    mode = stat.S_IMODE(path.stat().st_mode)
    report.bytes_before += len(data)
    if korpress is not None:
        data = _minify(path, rel, data, mode, korpress, report)
    report.bytes_after += len(data)
    if compress:
        _compress(path, data, mode, brotli, report)


def _process(root: Path, files: list[Path], minify: bool, compress: bool, report: BuildReport) -> None:
    """Minifies then compresses every file under `root`, source first so variants are newer."""
    korpress = _load("korpress") if minify else None
    brotli = _load("brotli") if compress else None
    if minify and korpress is None:
        report.notes.append("minification skipped: korpress is not installed")
    if compress and brotli is None:
        report.notes.append("brotli skipped: brotli is not installed")
    for rel in files:
        if _is_variant(rel):
            continue
        try:
            _process_one(root, rel, korpress, brotli, compress, report)
        except OSError as err:
            report.errors.append(f"{rel}: {_reason(err)}")


def build(src: Path, out: Path | None, *, minify: bool = True, compress: bool = True) -> BuildReport:
    """Minifies and precompresses the static files in `src`.

    With `out` given, the folder is copied there first and `src` is left alone;
    with `out=None` the files are changed in place. Symlinks are skipped and
    reported. Raises `ValueError` if `src` is missing or if `src` and `out`
    contain each other, and `OSError` if `out` cannot be created. File
    failures are listed in `errors`.
    """
    _check_roots(src, out)
    report = BuildReport()
    files = _walk(src, report)
    root, todo = src, files
    report.files = sum(1 for f in files if not _is_variant(f))
    if out is not None:
        todo = _copy_tree(src, out, files, report)
        root = out
    _process(root, todo, minify, compress, report)
    _find_orphans(root, files, report)
    return report
