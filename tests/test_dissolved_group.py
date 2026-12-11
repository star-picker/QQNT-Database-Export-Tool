# -*- coding: utf-8 -*-
# Copyright (C) 2025-2026 star-picker
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regression test for issue #2: dissolved groups must stay previewable.

A dissolved group may only exist in nt_msg.group_msg_table, with a NULL
"40030" (group UIN). Such groups used to be dropped from the mapping, so
they never appeared in the group list and get_chat_history raised
"无法找到群组ID".
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _create_synthetic_databases(workdir: Path) -> None:
    msg = sqlite3.connect(workdir / "nt_msg.decrypt.db")
    msg.execute(
        'CREATE TABLE c2c_msg_table ("40021" TEXT, "40020" TEXT, "40050" INTEGER, "40800" BLOB)'
    )
    msg.execute(
        'CREATE TABLE group_msg_table ("40021" TEXT, "40030" TEXT, "40020" TEXT, "40050" INTEGER, "40800" BLOB)'
    )
    # Normal group: UID -> UIN 10001
    msg.execute(
        "INSERT INTO group_msg_table VALUES (?,?,?,?,?)",
        ("g_uid_normal", "10001", "u1", 1700000000, b"\x0a\x03abc"),
    )
    # Dissolved group: messages exist, but the UIN is NULL
    msg.execute(
        "INSERT INTO group_msg_table VALUES (?,?,?,?,?)",
        ("g_uid_gone", None, "u2", 1700000100, b"\x0a\x03xyz"),
    )
    msg.commit()
    msg.close()

    profile = sqlite3.connect(workdir / "profile_info.decrypt.db")
    profile.execute('CREATE TABLE category_list_v2 ("1000" TEXT, "25011" BLOB)')
    profile.execute("INSERT INTO category_list_v2 VALUES (?,?)", ("me", None))
    profile.execute(
        'CREATE TABLE profile_info_v6 ("1000" TEXT, "1002" TEXT, "20002" TEXT, "20009" TEXT)'
    )
    profile.execute("INSERT INTO profile_info_v6 VALUES (?,?,?,?)", ("me", "10000", "Me", None))
    profile.execute('CREATE TABLE buddy_list ("1000" TEXT, "1002" TEXT, "25007" INTEGER)')
    profile.commit()
    profile.close()

    group = sqlite3.connect(workdir / "group_info.decrypt.db")
    group.execute(
        'CREATE TABLE group_list ("60001" INTEGER, "60007" TEXT, "60216" TEXT, "60005" INTEGER, "60006" INTEGER)'
    )
    group.execute(
        "INSERT INTO group_list VALUES (?,?,?,?,?)", (10001, "Normal Group", None, 200, 10)
    )
    group.execute('CREATE TABLE group_detail_info_ver1 ("60001" INTEGER, "60007" TEXT)')
    group.execute("INSERT INTO group_detail_info_ver1 VALUES (?,?)", (10001, "Normal Group"))
    group.execute(
        'CREATE TABLE group_member3 ("1000" TEXT,"1002" INTEGER,"20002" TEXT,"64003" TEXT,'
        '"64007" INTEGER,"64008" INTEGER,"64010" INTEGER,"64016" INTEGER,'
        '"64035" INTEGER,"64023" TEXT,"60001" INTEGER)'
    )
    group.execute(
        'CREATE TABLE group_essence ("60001" INTEGER,"67501" INTEGER,"67503" INTEGER,'
        '"67504" TEXT,"67505" INTEGER,"67506" INTEGER,"67507" TEXT,"67508" INTEGER)'
    )
    group.execute(
        'CREATE TABLE group_notify_list ("61001" INTEGER,"61002" INTEGER,"61003" INTEGER,'
        '"61004" BLOB,"61005" BLOB,"61006" BLOB,"61008" INTEGER,"61010" TEXT,'
        '"61011" TEXT,"61025" TEXT)'
    )
    group.commit()
    group.close()


def test_dissolved_group_without_uin_is_listed(tmp_path: Path) -> None:
    _create_synthetic_databases(tmp_path)

    result = subprocess.run(
        [sys.executable, "server.py", "--workdir", str(tmp_path), "--list-groups"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert "g_uid_gone" in result.stdout, result.stdout
    assert "未知群号" in result.stdout, result.stdout
