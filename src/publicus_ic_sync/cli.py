from __future__ import annotations

import argparse
import asyncio
import logging
import os
from pathlib import Path
import plistlib
import sys

from .config import load_settings
from .db import Database
from .embeddings import (
    MAX_HISTORICAL_EMBED_ROWS,
    build_embeddings,
    build_program_links,
    ensure_embedding_schema,
    purge_grant_embeddings_outside_mvp,
)
from .serving import rebuild_serving_layer
from .sync_service import run_sync
from .website_worker import run_website_worker


def configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def install_launch_agent(workspace_root: Path, python_executable: str) -> Path:
    label = "ca.publicus.ic-programs-sync"
    agent_path = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    log_dir = workspace_root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    program_arguments = [
        python_executable,
        "-m",
        "publicus_ic_sync",
        "--workspace-root",
        str(workspace_root),
        "sync",
    ]
    plist = {
        "Label": label,
        "ProgramArguments": program_arguments,
        "WorkingDirectory": str(workspace_root),
        "StartInterval": 86400,
        "RunAtLoad": True,
        "StandardOutPath": str(log_dir / "ic-programs-sync.out.log"),
        "StandardErrorPath": str(log_dir / "ic-programs-sync.err.log"),
        "EnvironmentVariables": {
            "PYTHONPATH": str(workspace_root / "src"),
        },
    }
    agent_path.parent.mkdir(parents=True, exist_ok=True)
    with agent_path.open("wb") as handle:
        plistlib.dump(plist, handle)
    return agent_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Sync Innovation Canada programs.")
    parser.add_argument(
        "--workspace-root",
        default=Path.cwd(),
        type=Path,
        help="Workspace root that contains Datasets/ and src/.",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")

    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("sync", help="Run a full sync now.")
    subparsers.add_parser(
        "prepare-serving", help="Build grants serving views/materialized tables."
    )
    subparsers.add_parser(
        "build-links", help="Build embedding-based links between live and historical grants."
    )
    subparsers.add_parser(
        "embed", help="Generate embeddings for programs and historical grants."
    )
    subparsers.add_parser(
        "purge-grant-embeddings",
        help="Delete grant vectors outside the MVP slice (HISTORICAL_EMBED_LIMIT, ordered by ref_number).",
    )
    crawl_parser = subparsers.add_parser(
        "crawl-websites",
        help="Crawl organization URLs and extract structured website program profiles.",
    )
    crawl_parser.add_argument(
        "--dov-id",
        default=None,
        help="Process only this ic_programs.dov_id if it still needs extraction; otherwise no-op.",
    )
    crawl_parser.add_argument(
        "--limit",
        type=int,
        default=None,
        metavar="N",
        help="Process at most N programs that are not yet successfully extracted (ordered by dov_id). Ignored if --dov-id is set.",
    )

    install_parser = subparsers.add_parser(
        "install-launchd", help="Create a LaunchAgent that runs every 24 hours."
    )
    install_parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python executable to use in the LaunchAgent.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_logging(args.verbose)

    workspace_root = args.workspace_root.resolve()
    settings = load_settings(workspace_root)

    if args.command == "sync":
        summary = run_sync(settings)
        print(
            f"run_id={summary.run_id} "
            f"discovered={summary.discovered_dov_count} "
            f"matched={summary.matched_count} "
            f"detail_success={summary.detail_success_count} "
            f"detail_errors={summary.detail_error_count}"
        )
        return 0

    if args.command == "install-launchd":
        plist_path = install_launch_agent(workspace_root, args.python)
        print(f"Created LaunchAgent at {plist_path}")
        print(
            "Load it with: "
            f"launchctl unload {plist_path} >/dev/null 2>&1; "
            f"launchctl load {plist_path}"
        )
        return 0

    if args.command == "prepare-serving":
        db = Database(settings)
        try:
            rebuild_serving_layer(db)
        finally:
            db.close()
        print("Serving layer prepared: grants_latest, grants_clean, grants_search_docs.")
        return 0

    if args.command == "embed":
        api_key = os.getenv("OPEN_API_KEY", "") or os.getenv("OPENAI_API_KEY", "")
        if not api_key:
            parser.error("OPEN_API_KEY (or OPENAI_API_KEY) is required for embed.")
        db = Database(settings)
        try:
            count = build_embeddings(db, api_key=api_key)
        finally:
            db.close()
        print(f"Embeddings upserted: {count}")
        return 0

    if args.command == "purge-grant-embeddings":
        db = Database(settings)
        try:
            ensure_embedding_schema(db)
            deleted = purge_grant_embeddings_outside_mvp(db, MAX_HISTORICAL_EMBED_ROWS)
        finally:
            db.close()
        print(
            f"Deleted {deleted} grant embedding row(s) outside MVP "
            f"(keeping up to {MAX_HISTORICAL_EMBED_ROWS} by ref_number)."
        )
        return 0

    if args.command == "build-links":
        db = Database(settings)
        try:
            count = build_program_links(db)
        finally:
            db.close()
        print(f"Program links generated: {count}")
        return 0

    if args.command == "crawl-websites":
        api_key = os.getenv("OPEN_API_KEY", "") or os.getenv("OPENAI_API_KEY", "")
        if not api_key:
            parser.error("OPEN_API_KEY (or OPENAI_API_KEY) is required for crawl-websites.")
        stats = asyncio.run(
            run_website_worker(
                settings,
                api_key=api_key,
                dov_id=args.dov_id,
                limit=getattr(args, "limit", None),
            )
        )
        print(
            f"programs_total={stats['programs_total']} "
            f"urls_total={stats['urls_total']} "
            f"crawled={stats['crawled']} "
            f"cache_hits={stats['cache_hits']} "
            f"errors={stats['errors']}"
        )
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

