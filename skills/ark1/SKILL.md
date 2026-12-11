---
name: ark1
description: Query and export QQNT chat history from decrypted local databases with ARK-1. Use when the user asks to search, inspect, summarize or export QQ chat records, list friends/groups, or run ARK-1 headlessly. Read-only by default.
license: AGPL-3.0-or-later
---

# ARK-1 headless skill

Use this skill to operate a local ARK-1 checkout as a headless tool. ARK-1 reads
decrypted QQNT databases (nt_msg, profile_info, group_info) and exposes a local
HTTP API plus a CLI.

## Safety rules (read first)

- Treat all chat data as highly sensitive. Never upload databases, exports,
  screenshots or logs to external services.
- Prefer read-only commands. Do not run --db-update, execute_sql writes,
  update_cell, or the database editor unless the user explicitly asks and has
  a backup.
- Do not attempt to decrypt *.clean.db unless the user provides the key and
  explicitly asks; decryption is out of scope for this skill.
- Redact names, QQ numbers and message content when quoting results back.
- Ask before exporting outside a temporary directory or exporting all groups
  (it can be large and slow).

## Requirements

- Python 3.10+
- pip install -r requirements.txt in the ARK-1 repo
- A directory containing:
  - nt_msg.decrypt.db (required)
  - profile_info.decrypt.db (required)
  - group_info.decrypt.db (required)
  - optional FTS/emoji/collection/files/rich_media databases

The helper starts the server on ephemeral ports, so it does not conflict with a
running instance.

## Helper: read-only API access

Run global flags before the subcommand:

    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db status
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db groups
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db friends
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db history --type group --id GROUP_UID --limit 100
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db search --chat-type group --query "keyword" --limit 20

All commands print JSON. Exit code 0 means the API returned a response (check
the status field); 2 means the repo/server was not found.

### status

Returns database load state, counts and size. Use it first to confirm the
required databases are present and readable.

### groups / friends

Use these to resolve a group UID or friend UID before calling history.
A dissolved group may appear as 群聊(未知群号) with uin equal to its UID;
that is expected and previewable.

### history

Parameters:

- --type friend|group
- --id UID (not the group number; use the id from groups)
- --limit N (default 50)
- --before-ts UNIX / --from-ts UNIX for pagination

The response is a list of objects with msgid, ts, time, s_uid, text and
sender_name.

### search

Requires buddy_msg_fts.decrypt.db or group_msg_fts.decrypt.db to be loaded.
Parameters: --chat-type friend|group, --query, --limit.

If the index is missing, ask the user to provide it or fall back to a targeted
--db-query read-only SQL scan (see below).

## Direct CLI fallback

When the helper is not suitable, use ARK-1's CLI from the repo root:

    python server.py --workdir /path/to/db --db-status
    python server.py --workdir /path/to/db --list-groups
    python server.py --workdir /path/to/db --fts-search "keyword" --fts-chat-type group

Export a group to JSON in a temp directory:

    python server.py --workdir /path/to/db --mode individual --groups GROUP_UID --format json --location /tmp/ark1-export

Export all groups (ask first; can be large):

    python server.py --workdir /path/to/db --mode individual --groups all --format json --location /tmp/ark1-export-all

For raw inspection, prefer read-only SQL:

    python server.py --workdir /path/to/db --db-query nt_msg.decrypt.db "SELECT rowid, 40021, 40030, 40050 FROM group_msg_table LIMIT 20"

## HTTP API reference

The helper wraps these commands:

- get_db_status — database state
- list_groups / list_friends — contacts
- get_chat_history — params type, id, limit, before_ts, from_ts
- fts_search — params chat_type, q, limit

See wiki/HTTP-API.md or /api-docs for the full command list. The API is
local-first and may change between versions.

## Data model notes

- Group UID is group_msg_table.40021; group number is 40030 and may be NULL.
- 40020 is the sender UID, 40050 the timestamp, 40800 the protobuf body.
- Since v1.1.0, groups with a NULL 40030 are still listed and previewable.
- profile_info tables: category_list_v2, buddy_list, profile_info_v6.
- group_info tables: group_list, group_detail_info_ver1, group_member3,
  group_essence, group_notify_list.

## Output hygiene

- Summarize rather than dumping thousands of messages.
- Quote only the minimum needed; mask names/QQ numbers when possible.
- Keep exports in a temp directory and tell the user where they are.
- Never commit databases, exports, logs or keys to Git.

## Troubleshooting

- status shows missing DBs: check the --workdir and *.decrypt.db suffix.
- groups is empty: confirm group_info.decrypt.db loads; run --db-status.
- search returns 404: the FTS index is not loaded.
- Port conflict: the helper uses ephemeral ports, but another process may still
  interfere; check the server log with --log /tmp/ark1-server.log.
- history returns 无法找到群组ID: use the id from groups, not the UIN.
