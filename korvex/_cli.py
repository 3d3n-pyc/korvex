"""The `korvex` command: `korvex run mymodule:app` serves an App with the
built-in server, with the same options as App.run()."""

from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Sequence
from pathlib import Path


def _non_negative(text: str) -> int:
    """An argparse type: an integer of 0 or more."""
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def _file_mode(text: str) -> int:
    """An argparse type: octal permissions like 660 or 0o660, from 0 to 777."""
    try:
        value = int(text.removeprefix("0o"), 8)
    except ValueError:
        raise argparse.ArgumentTypeError("must be an octal number like 660") from None
    if not 0 <= value <= 0o777:
        raise argparse.ArgumentTypeError("must be between 0 and 777")
    return value


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="korvex", description="Korvex: serve an app, or set up coding agents.")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="serve an App", description="Serves an App with the built-in server.")
    run.add_argument("target", help="the App to serve, as module:attribute (attribute defaults to app)")
    run.add_argument("--host", default="127.0.0.1", help="address to listen on (default: 127.0.0.1)")
    run.add_argument("--port", type=int, default=8000, help="port to listen on (default: 8000)")
    run.add_argument("--uds", help="listen on this Unix socket path instead of host and port")
    run.add_argument(
        "--uds-mode", type=_file_mode, default=0o660, help="octal permissions of the Unix socket (default: 660)"
    )
    run.add_argument("--workers", type=int, default=1, help="worker processes (default: 1; about 3 per 4 CPU cores)")
    run.add_argument(
        "--threads",
        type=int,
        default=1,
        help="event loops per worker, in parallel on free-threaded Python (default: 1)",
    )
    run.add_argument("--graceful-timeout", type=float, default=30.0, help="seconds requests get to finish on stop")
    run.add_argument(
        "--max-connections",
        type=_non_negative,
        default=0,
        help="most open connections per worker and thread; 0 for no limit (default: 0)",
    )
    run.add_argument(
        "--max-requests",
        type=_non_negative,
        default=0,
        help="HTTP requests a worker serves before it restarts, give or take 10%%; 0 for never (default: 0)",
    )
    run.add_argument("--max-body", type=int, default=1024 * 1024, help="largest request body in bytes (default: 1 MiB)")
    run.add_argument(
        "--read-timeout", type=float, default=30.0, help="seconds a client gets to send the headers, then the body"
    )
    run.add_argument(
        "--forwarded-allow-ips",
        default="127.0.0.1,::1",
        help="comma-separated proxy addresses whose X-Forwarded-* (or Forwarded) headers are trusted, or * (default: 127.0.0.1,::1)",
    )
    run.add_argument(
        "--forwarded-host",
        action="store_true",
        help="also believe the proxy's X-Forwarded-Host: only if it sets that header itself",
    )
    run.add_argument(
        "--root-path",
        default="",
        help="prefix a proxy strips before forwarding, such as /api: links get it back (default: none)",
    )
    run.add_argument("--access-log", action="store_true", help="log each request")
    run.add_argument(
        "--ws-ping-interval", type=float, default=20.0, help="seconds between WebSocket pings; 0 for none (default: 20)"
    )
    run.add_argument("--app-dir", default=".", help="directory to import the module from (default: current directory)")
    agents = commands.add_parser(
        "agents",
        help="teach coding agents Korvex",
        description="Installs Korvex's agent skill in a project: .agents/skills/korvex and .claude/skills/korvex.",
    )
    agents.add_argument("--dir", default=".", help="the project directory (default: current directory)")
    _add_build_parser(commands)
    args = parser.parse_args(argv)

    if args.command == "agents":
        install_skill(Path(args.dir))
        return
    if args.command == "build":
        sys.exit(_run_build(args))
    app = load(args.target, args.app_dir)
    app.run(
        args.host,
        args.port,
        workers=args.workers,
        threads=args.threads,
        graceful_timeout=args.graceful_timeout,
        max_body=args.max_body,
        read_timeout=args.read_timeout,
        uds=args.uds,
        uds_mode=args.uds_mode,
        forwarded_allow_ips=args.forwarded_allow_ips.split(","),
        access_log=args.access_log,
        ws_ping_interval=args.ws_ping_interval,
        forwarded_host=args.forwarded_host,
        max_connections=args.max_connections,
        max_requests=args.max_requests,
        root_path=args.root_path,
    )


def _add_build_parser(commands) -> None:
    """Adds the `build` subcommand to the command line."""
    build = commands.add_parser(
        "build",
        help="minify and pre-compress static files",
        description=(
            "Prepares a folder of static files (HTML, CSS, JS...) for deployment: minifies them and writes "
            ".gz and .br copies next to each file, so the server can send them without compressing on every "
            "request. Run it once at deploy time, not while developing.\n\n"
            "Example: korvex build static --out dist\n\n"
            "Minifying needs korpress (pip install 'korvex[minify]'); .br files need brotli "
            "(pip install 'korvex[brotli]'). Both are optional: without one, that step is skipped with a note."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    build.add_argument("src", help="the folder of static files to build")
    where = build.add_mutually_exclusive_group(required=True)
    where.add_argument("--out", help="write the result to this folder, leaving the source untouched")
    where.add_argument("--in-place", action="store_true", help="rewrite the files in the source folder itself")
    build.add_argument("--no-minify", action="store_true", help="do not minify the files")
    build.add_argument("--no-compress", action="store_true", help="do not write .gz and .br files")
    build.add_argument("--quiet", action="store_true", help="do not print the summary line")


def _run_build(args: argparse.Namespace) -> int:
    """Runs `korvex build` and returns the exit code: 0 done, 1 some file failed, 2 bad path."""
    from korvex._build import build

    out = None if args.in_place else Path(args.out)
    try:
        report = build(Path(args.src), out, minify=not args.no_minify, compress=not args.no_compress)
    except ValueError as error:
        print(f"korvex build: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"korvex build: {error.filename or out or args.src}: {error.strerror or error}", file=sys.stderr)
        return 2
    for line in (*report.errors, *report.notes):
        print(line, file=sys.stderr)
    for path in report.symlinks:
        print(f"{path}: symlink skipped", file=sys.stderr)
    for path in report.orphans:
        print(f"{path}: orphan file (no source file)", file=sys.stderr)
    if not args.quiet:
        print(report.summary())
    return 1 if report.errors else 0


def install_skill(project: Path) -> None:
    """Writes the packaged agent skill into `project`, for the coding agents
    that read .agents/skills and for Claude Code, replacing any older copy."""
    skill = (Path(__file__).parent / "_skill" / "SKILL.md").read_bytes()
    for folder in (".agents", ".claude"):
        target = project / folder / "skills" / "korvex" / "SKILL.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(skill)
        print(target)
    print("Coding agents now read how to write Korvex apps. Rerun after upgrading Korvex.")


def load(target: str, app_dir: str = "."):
    """Imports `module:attribute` (attribute defaults to `app`), looking in
    `app_dir` first."""
    from korvex._app import App

    module_name, _, attribute = target.partition(":")
    sys.path.insert(0, app_dir)
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as error:
        if error.name != module_name:  # the module exists but one of its imports failed
            raise
        sys.exit(f"korvex: can't find module {module_name!r} (looked in {app_dir!r} and the Python path)")
    app = getattr(module, attribute or "app", None)
    if not isinstance(app, App):
        sys.exit(f"korvex: {target!r} isn't a korvex App")
    return app
