# -*- coding: utf-8 -*-
# Copyright (C) 2025-2026 star-picker
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Release smoke tests: no real database required."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_ASSETS = [
    "server.py",
    "connection.js",
    "index.html",
    "db_editor.html",
    "server_info.html",
    "vision.html",
    "ark-invest.html",
    "api_docs.html",
    "build.spec",
    "export_config.json",
    "decrypt.config",
    "requirements.txt",
    "skills/ark1/SKILL.md",
    "skills/ark1/scripts/ark1_headless.py",
]


def test_version_consistency() -> None:
    source = (ROOT / "server.py").read_text(encoding="utf-8")
    match = re.search(r'SERVER_VERSION\s*=\s*"v([0-9]+\.[0-9]+\.[0-9]+)"', source)
    assert match, "SERVER_VERSION not found in server.py"
    version = match.group(1)

    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{version}"' in project, "pyproject version differs from server.py"


def test_required_assets_exist() -> None:
    missing = [name for name in REQUIRED_ASSETS if not (ROOT / name).exists()]
    assert not missing, f"missing assets: {missing}"


def test_export_config_is_valid_json() -> None:
    data = json.loads((ROOT / "export_config.json").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert data.get("language")


def test_cli_help_runs() -> None:
    result = subprocess.run(
        [sys.executable, "server.py", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "--lan" in result.stdout
    assert "--fts-search" in result.stdout
