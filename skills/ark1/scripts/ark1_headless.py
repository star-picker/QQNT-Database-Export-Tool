#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Copyright (C) 2025-2026 star-picker
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Headless helper for the ARK-1 agent skill.

Starts the local ARK-1 server on ephemeral ports, calls its HTTP API, prints
JSON, and shuts the server down. Read-only commands only.

Requires Python 3.10+ and the ARK-1 dependencies (aiohttp, websockets,
blackboxprotobuf). No third-party HTTP client is used.
"""

from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _find_repo(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    # <repo>/skills/ark1/scripts/ark1_headless.py
    return Path(__file__).resolve().parents[3]


def _api(base: str, command: str, **params) -> dict:
    query = {"command": command}
    query.update({k: v for k, v in params.items() if v is not None})
    url = base + "?" + urllib.parse.urlencode(query)
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _wait_ready(base: str, timeout: float) -> None:
    deadline = time.time() + timeout
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            _api(base, "ping")
            return
        except Exception as exc:  # noqa: BLE001 - startup probe
            last_error = exc
            time.sleep(0.3)
    raise RuntimeError(f"ARK-1 did not become ready in {timeout:.0f}s: {last_error}")


def _start_server(python: str, repo: Path, workdir: Path, log_path: Path | None):
    http_port = _free_port()
    ws_port = _free_port()
    base = f"http://127.0.0.1:{http_port}/api"

    cmd = [
        python,
        str(repo / "server.py"),
        "--no-browser",
        "--host",
        "127.0.0.1",
        "--http_port",
        str(http_port),
        "--ws_port",
        str(ws_port),
        "--workdir",
        str(workdir),
    ]
    log_file = open(log_path, "w", encoding="utf-8") if log_path else subprocess.DEVNULL
    proc = subprocess.Popen(
        cmd,
        cwd=str(repo),
        stdin=subprocess.DEVNULL,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    try:
        _wait_ready(base, 30)
    except Exception:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        raise
    return proc, base, log_file


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Headless ARK-1 API helper (read-only).")
    parser.add_argument("--repo", help="ARK-1 repository root (auto-detected)")
    parser.add_argument("--workdir", default=".", help="directory with *.decrypt.db files")
    parser.add_argument("--python", default=sys.executable, help="Python interpreter")
    parser.add_argument("--timeout", type=float, default=30, help="startup timeout in seconds")
    parser.add_argument("--log", help="write server output to this file")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="database and version status")
    sub.add_parser("groups", help="list groups")
    sub.add_parser("friends", help="list friends")

    history = sub.add_parser("history", help="read chat history")
    history.add_argument("--type", choices=["friend", "group"], required=True)
    history.add_argument("--id", required=True, help="friend/group UID")
    history.add_argument("--limit", type=int, default=50)
    history.add_argument("--before-ts", type=int)
    history.add_argument("--from-ts", type=int)

    search = sub.add_parser("search", help="FTS5 search")
    search.add_argument("--chat-type", choices=["friend", "group"], required=True)
    search.add_argument("--query", required=True)
    search.add_argument("--limit", type=int, default=50)

    return parser


def main() -> int:
    args = _parser().parse_args()
    repo = _find_repo(args.repo)
    workdir = Path(args.workdir).expanduser().resolve()

    if not (repo / "server.py").exists():
        print(json.dumps({"error": f"server.py not found under {repo}"}, ensure_ascii=False))
        return 2

    log_path = Path(args.log).expanduser().resolve() if args.log else None
    proc, base, log_file = _start_server(args.python, repo, workdir, log_path)
    try:
        if args.command == "status":
            result = _api(base, "get_db_status")
        elif args.command == "groups":
            result = _api(base, "list_groups")
        elif args.command == "friends":
            result = _api(base, "list_friends")
        elif args.command == "history":
            result = _api(
                base,
                "get_chat_history",
                type=args.type,
                id=args.id,
                limit=args.limit,
                before_ts=args.before_ts,
                from_ts=args.from_ts,
            )
        elif args.command == "search":
            result = _api(
                base,
                "fts_search",
                chat_type=args.chat_type,
                q=args.query,
                limit=args.limit,
            )
        else:
            raise RuntimeError(f"unknown command: {args.command}")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        if log_file is not subprocess.DEVNULL:
            log_file.close()


if __name__ == "__main__":
    raise SystemExit(main())
