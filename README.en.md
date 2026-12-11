# ARK-1

[简体中文](README.md) | **English**

> QQNT chat history export, search and database toolkit

[![Release](https://img.shields.io/github/v/release/star-picker/QQNT-Database-Export-Tool?style=flat-square)](https://github.com/star-picker/QQNT-Database-Export-Tool/releases)
[![Last commit](https://img.shields.io/github/last-commit/star-picker/QQNT-Database-Export-Tool?style=flat-square)](https://github.com/star-picker/QQNT-Database-Export-Tool/commits/main)
[![License](https://img.shields.io/badge/license-AGPL--3.0-blue?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey?style=flat-square)](#quick-start)
[![Agent Skill](https://img.shields.io/badge/Agent%20Skill-ark1-d97757?style=flat-square)](skills/ark1/SKILL.md)
[![Stars](https://img.shields.io/github/stars/star-picker/QQNT-Database-Export-Tool?style=flat-square)](https://github.com/star-picker/QQNT-Database-Export-Tool/stargazers)
[![Issues](https://img.shields.io/github/issues/star-picker/QQNT-Database-Export-Tool?style=flat-square)](https://github.com/star-picker/QQNT-Database-Export-Tool/issues)
[![Conventional Commits](https://img.shields.io/badge/Conventional%20Commits-1.0.0-d97757?style=flat-square)](https://www.conventionalcommits.org/)

ARK-1 reads decrypted QQNT local databases (`nt_msg` / `profile_info` / `group_info`) and provides chat preview, multi-format export, full-text search, database editing and LAN access.

The project uses a single-file server model: `python server.py` starts the web console, HTTP API and WebSocket service together — no extra deployment required.

**Tags:** `QQNT` `SQLCipher` `FTS5` `Windows` `CLI` `REST API` `WebSocket` `Agent Skill` `AGPL-3.0`

---

## Table of Contents

- [Features](#features)
- [Export Formats](#export-formats)
- [FTS Search](#fts-search)
- [Database Editor](#database-editor)
- [LAN and Remote Access](#lan-and-remote-access)
- [Quick Start](#quick-start)
  - [Option 1: Download the executable](#option-1-download-the-executable)
  - [Option 2: Run from source](#option-2-run-from-source)
  - [Prepare the databases](#prepare-the-databases)
- [Usage](#usage)
  - [Web console](#web-console)
  - [Command line](#command-line)
  - [HTTP API and WebSocket](#http-api-and-websocket)
- [Tech Stack and Architecture](#tech-stack-and-architecture)
- [Configuration](#configuration)
- [Data and Privacy](#data-and-privacy)
- [Data Sources and Compatibility](#data-sources-and-compatibility)
- [Project Layout](#project-layout)
- [Build from Source](#build-from-source)
- [FAQ](#faq)
- [Versioning](#versioning)
- [Contributing](#contributing)
- [Security](#security)
- [Credits and References](#credits-and-references)
- [Copyright](#copyright)
- [License and Disclaimer](#license-and-disclaimer)

---

## Features

| Capability | Description |
|---|---|
| **Chat export** | Single conversation, multi-select, all friends/groups, time range; `md` / `txt` / `html` / `json` / `csv`, plus `json-custom` / `csv-custom` field selection |
| **Message decoding** | Text, images, files, voice, video, red packets, recalls, pokes, replies, grey tips, ARK cards |
| **FTS5 search** | `buddy_msg_fts` / `group_msg_fts`; web search, CLI search, FTS injection and fallback |
| **Database editor** | Browse/edit rows, run SQL, edit BLOBs as Hex / Base64 / Protobuf |
| **LAN / remote access** | `--lan` / `--remote-access` with token auth; `/server-info` shows connection details |
| **ARK VISION** | `/vision` real-time API/event monitor |
| **Group metadata** | Export members, announcements, essences and notifications |
| **Optional databases** | `emoji` / `collection` / `files_in_chat` / `rich_media`; graceful fallback when absent |
| **SQLCipher decryption** | Built-in `--sqlcipher` flow using `sqlcipher.exe` + `sqlite3.exe` to produce `*.decrypt.db` |
| **Audit log** | Records remote connections, database writes and exports; disable with `--no-audit` |

### Export formats

| Format | Extension | Notes |
|---|---|---|
| Markdown | `.md` | Default; good for reading and archiving |
| Plain text | `.txt` | Most compatible |
| HTML | `.html` | Uses templates in `html_templates/`; keeps images/files/replies |
| JSON | `.json` | Structured output for downstream processing |
| CSV | `.csv` | Table output for Excel / pandas |
| JSON custom | `.json` | Select fields with `--custom-fields` |
| CSV custom | `.csv` | Select fields with `--custom-fields` |

Modes:

- `individual`: one file per conversation under `Individual/Friends` and `Individual/Groups`;
- `timeline`: merge conversations into one timeline;
- custom-field exports go to `Custom/Friends` and `Custom/Groups`.

Output defaults to `{QQ}_output/`; override with `--location`. File names include the QQ number, nickname/remark, timestamp, with illegal characters replaced.

### FTS search

FTS5 is the headline feature of v1.1.0 and uses two optional indexes:

- `buddy_msg_fts.decrypt.db` for private chats;
- `group_msg_fts.decrypt.db` for groups.

Without them, search falls back to scanning the main tables (slower, same results). CLI:

```bash
python server.py --fts-search "keyword" --fts-chat-type group --fts-search-limit 20
python server.py --fts-friend on
python server.py --fts-group on
```

The web console shows a search entry when an index is loaded. Injection/fallback is controlled by `export_config.json`:

```json
{
  "fts_inject_friend": true,
  "fts_inject_group": true
}
```

The built-in default is `false` (opt-in); the bundled `export_config.json` sets both to `true`. On upgrade your existing config wins.

### Database editor

`/db-editor` provides:

- browse every loaded database, table and column;
- paginated data view;
- edit cells and write back;
- run SQL;
- BLOB views and write-back for Hex / Base64 / Protobuf.

Writes take effect immediately; there is no undo. Back up `nt_msg.decrypt.db` before editing and do not write while an export is running. See [Wiki: Database Editor](docs/wiki/Database-Editor.md).

### LAN and remote access

By default ARK-1 listens on localhost only. To access it from a phone or tablet:

```bash
python server.py --lan
# same as --host 0.0.0.0 --remote-access
```

- HTTP defaults to `9060`, WebSocket to `8765`;
- remote mode requires a token, fixed with `--auth-token` or generated at startup;
- `/server-info` shows the tokenized URL;
- `/vision` and `/api/vision/stream` are local-only and return 403 remotely;
- the program does not provide HTTPS; never expose it directly. Use an HTTPS reverse proxy with extra authentication.

---

## AI / Headless usage

The repository ships an **Agent Skill** (`skills/ark1/SKILL.md`) that lets an AI use ARK-1 as a read-only headless tool without opening the web UI.

Install into your agent's skill directory:

```bash
mkdir -p ~/.claude/skills
ln -s "$(pwd)/skills/ark1" ~/.claude/skills/ark1
```

| Capability | Command |
|---|---|
| Database status | `ark1_headless.py --workdir /path/to/db status` |
| Groups / friends | `... groups` / `... friends` |
| Chat history | `... history --type group --id GROUP_UID --limit 20` |
| FTS search | `... search --chat-type group --query "keyword"` |

```bash
python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db status
python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db groups
python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db history --type group --id GROUP_UID --limit 20
python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db search --chat-type group --query "keyword"
```

The helper starts a local server on ephemeral ports, calls the HTTP API, prints JSON and shuts it down. Global flags (`--workdir` / `--repo` / `--log`) must come before the subcommand. It only wraps `get_db_status`, `list_groups`, `list_friends`, `get_chat_history` and `fts_search`; it does not write.

Use the CLI for exports, or have the agent run `--mode individual --groups ... --format json --location /tmp/...`. Safety rules and details: [skills/ark1/SKILL.md](skills/ark1/SKILL.md) and [skills/ark1/README.md](skills/ark1/README.md).

---

## AI / Headless usage

The repository ships an agent skill (`skills/ark1/SKILL.md`) that lets an AI use ARK-1 as a read-only headless tool:

    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db status
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db groups
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db history --type group --id GROUP_UID --limit 20
    python skills/ark1/scripts/ark1_headless.py --workdir /path/to/db search --chat-type group --query "keyword"

The helper starts a local server on ephemeral ports, calls the HTTP API, prints JSON and shuts it down. Installation and safety notes: [skills/ark1/README.md](skills/ark1/README.md).

---

## Quick Start

### Option 1: Download the executable

Download the latest Windows build from [Releases](https://github.com/star-picker/QQNT-Database-Export-Tool/releases), extract it next to your decrypted databases, and run it.

The browser opens <http://localhost:9060> automatically.

### Option 2: Run from source

Requires **Python 3.10+**. The project is not distributed via PyPI; `pyproject.toml` is used for version, dependency and tooling metadata only.

```bash
git clone https://github.com/star-picker/QQNT-Database-Export-Tool.git
cd QQNT-Database-Export-Tool

python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
python server.py
```

Common flags:

```bash
python server.py                 # local mode, opens the browser
python server.py --lan           # LAN mode (0.0.0.0 + token auth)
python server.py --cli           # interactive CLI
python server.py --log           # debug logging
python server.py --sqlcipher     # decrypt databases on first start
```

### Prepare the databases

Place the following files next to the program (or in the directory given by `--workdir`):

| File | Required | Purpose |
|---|---|---|
| `nt_msg.decrypt.db` | ✅ | Chat messages |
| `profile_info.decrypt.db` | ✅ | Account, friends, groups |
| `group_info.decrypt.db` | ✅ | Groups, members, announcements, essences, notifications |
| `buddy_msg_fts.decrypt.db` | Optional | Private-chat FTS5 index |
| `group_msg_fts.decrypt.db` | Optional | Group-chat FTS5 index |
| `emoji.decrypt.db` | Optional | Emoji |
| `collection.decrypt.db` | Optional | Collections / notes / links |
| `files_in_chat.decrypt.db` | Optional | Chat files |
| `rich_media.decrypt.db` | Optional | Rich media |

If you only have `*.clean.db` files, put `sqlcipher.exe`, `sqlite3.exe` and `decrypt.config` in the same directory, then run:

```bash
python server.py --sqlcipher
```

Replace `'user-key'` in `decrypt.config` with your own database key. See [QQBackup/qq-win-db-key](https://github.com/QQBackup/qq-win-db-key) and [docs.aaqwq.top](https://docs.aaqwq.top/) for key derivation.

> **`nt_msg.db` needs its first 1024 bytes removed** before SQLCipher decryption; `profile_info` / `group_info` do not. The built-in `--sqlcipher` flow detects `.clean.db` automatically.

---

## Usage

### Web console

| Page | Path | Description |
|---|---|---|
| Console | `/` | Friend/group list, preview, selection, time range, export formats |
| Database editor | `/db-editor` | Table browser, row editor, SQL, BLOB editor |
| API docs | `/api-docs` | Offline API explorer |
| Server info | `/server-info` | Addresses, token, LAN details |
| ARK VISION | `/vision` | Real-time events and API monitor |
| Analytics | `/ark-invest` | Local statistics view |

### Command line

```bash
# Database status
python server.py --db-status

# Friends / groups / schema
python server.py --list-friends
python server.py --list-groups
python server.py --list-schema

# Export one group for a time range
python server.py --mode individual --groups 123456789 --format html \
  --start "2026-01-01" --end "2026-02-01"

# Export everything
python server.py --mode individual --friends all --groups all --format md

# FTS search
python server.py --fts-search "ramen" --fts-chat-type group --fts-search-limit 20

# Paginated table preview
python server.py --db-data nt_msg.decrypt.db group_msg_table 1
```

Run `python server.py --cli` and type `help` for the full interactive command list.

### HTTP API and WebSocket

Every console feature is exposed through a single HTTP API:

```bash
curl "http://localhost:9060/api?command=list_groups"
curl "http://localhost:9060/api?command=get_chat_history&type=group&id=<group_uid>&limit=50"
```

Remote access requires a token:

```bash
curl -H "Authorization: Bearer <token>" "http://<host>:9060/api?command=system_info"
```

The WebSocket listens on `8765` by default and carries chat preview, export progress and VISION events. See `/api-docs` for the full API reference.

---

## Tech Stack and Architecture

- **Backend**: Python 3.10+, aiohttp (HTTP), websockets, blackboxprotobuf (message decoding), sqlite3.
- **Frontend**: plain HTML / CSS / JS, no build step; Tailwind, ECharts, D3 and Font Awesome live in `lib/`.
- **Runtime**: one `server.py` process serving the console, HTTP API, WebSocket, CLI and export tasks.
- **Data access**: the main flow opens databases read-only; the editor uses a separate writable connection.
- **Export**: a single `run_export_logic` pipeline with `individual` / `timeline` modes and format/field filtering.
- **Search**: FTS5 indexes with main-table fallback; injection/fallback is configurable.
- **Audit**: main, operations and remote-access logs, size-rotated.
- **Privacy**: no telemetry, no upload path; all data stays local.

See the [Wiki](docs/wiki/Home.md) for architecture, API and data-model details.

---

## Configuration

| File | Description |
|---|---|
| `export_config.json` | Default export format, fields, FTS switches, UI language and name style |
| `decrypt.config` | SQLCipher parameters (`PRAGMA key`, ...); **never commit your real key** |
| `--workdir` | Directory for databases and output; defaults to the current directory |

On startup the program creates a `{QQ}_output/` export directory; logs go to `log/` next to the program (`arklog-*` / `arkops-*` / `arkaccess-*`, rotated at 5 MB). Neither should be committed to Git.

---

## Data Sources and Compatibility

ARK-1 does not modify QQNT schemas; it reads known fields and degrades gracefully when a version differs.

Core tables:

| Database | Tables | Purpose |
|---|---|---|
| `nt_msg.decrypt.db` | `c2c_msg_table` / `group_msg_table` | Private / group messages |
| `profile_info.decrypt.db` | `category_list_v2` / `buddy_list` / `profile_info_v6` | Account, friends, groups |
| `group_info.decrypt.db` | `group_list` / `group_detail_info_ver1` / `group_member3` / `group_essence` / `group_notify_list` | Groups, members, announcements, essences, notifications |

Key fields: `40021` (conversation/group UID), `40030` (group UIN, may be empty), `40020` (sender UID), `40050` (timestamp), `40800` (message protobuf).

> Dissolved groups often have only `40021` with a NULL `40030`. Since v1.1.0 they are kept as `群聊(未知群号)` and remain previewable/exportable.

See [Wiki: Data Model](docs/wiki/Data-Model.md) for fields and relationships.

---

## Data and Privacy

- All processing happens locally; chat data is never uploaded.
- Remote access is off by default. When enabled, it requires a token; use it only on trusted LANs.
- Do not attach real databases, keys or identifiable screenshots to issues. Use a sanitized minimal sample.
- `output/`, `log/`, `*.db` and the key in `decrypt.config` must never be committed to Git.

---

## Project Layout

```text
.
├── server.py              # HTTP/WS entry, export, CLI, database logic
├── index.html             # Web console
├── db_editor.html         # Database editor
├── server_info.html       # Connection info page
├── vision.html            # ARK VISION panel
├── ark-invest.html        # Analytics view
├── api_docs.html          # Offline API docs
├── connection.js          # Frontend connection config (HTTP/WS/token)
├── html_templates/        # HTML export templates
├── lib/                   # Frontend assets (Tailwind / ECharts / D3 / FontAwesome)
├── build.spec             # PyInstaller spec
├── decrypt.config         # SQLCipher parameter template
├── export_config.json     # Default export config
├── requirements.txt
├── skills/ark1/          # AI agent skill + headless helper
├── scripts/              # maintainer scripts (wiki sync)
└── docs/
    ├── BUILD.md           # Build and release guide
    └── wiki/              # Bilingual wiki sources
```

---

## Build from Source

Windows single-file build:

```bash
pip install -r requirements.txt pyinstaller
pyinstaller --clean --noconfirm build.spec
# Output: dist/ARK-1.exe
```

See [docs/BUILD.en.md](docs/BUILD.en.md) for icons, size, and GitHub Actions automation.

---

## Wiki

Bilingual wiki sources live in [docs/wiki](docs/wiki/Home.md), covering installation, the web console, CLI, FTS, the database editor, LAN access, troubleshooting, building, the HTTP API, the data model and the AI skill.

GitHub requires the first wiki page to be created in the web UI; after that, sync with:

    ./scripts/publish-wiki.sh

---

## FAQ

**Q: The program says a database is missing.**
Make sure the three required databases sit next to `server.py`, or pass `--workdir`. File names must end with `.decrypt.db`.

**Q: The group list is empty.**
Usually `group_info.decrypt.db` is not loaded, or `group_msg_table` has no usable group UID/UIN mapping. Run `python server.py --db-status` first.

**Q: FTS search returns nothing.**
You need `buddy_msg_fts.decrypt.db` / `group_msg_fts.decrypt.db`. Without them the program falls back to scanning the main tables.

**Q: LAN devices cannot connect.**
Start with `--lan`, allow ports 9060/8765 in the firewall, and copy the tokenized URL from `/server-info`.

---

## Versioning

This project follows [Semantic Versioning](https://semver.org/):

- `MAJOR`: incompatible configuration/API changes
- `MINOR`: backward-compatible features
- `PATCH`: backward-compatible fixes

Commits follow [Conventional Commits](https://www.conventionalcommits.org/). See [CHANGELOG.en.md](CHANGELOG.en.md).

---

## Contributing

Issues and pull requests are welcome. Please read [CONTRIBUTING.en.md](CONTRIBUTING.en.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) first.

- Bugs: use the [Bug template](.github/ISSUE_TEMPLATE/bug_report.yml)
- Features: use the [Feature template](.github/ISSUE_TEMPLATE/feature_request.yml)
- Security: follow [SECURITY.en.md](SECURITY.en.md); do not open a public issue

---

## Security

This tool reads local chat databases and is security-sensitive. Never disclose databases, keys, tokens or identifiable screenshots publicly. See [SECURITY.en.md](SECURITY.en.md).

---

## Credits and References

The early framework, Protobuf definitions, decryption flow and schema references come from these projects and documents:

- [Tealina28/QQNT_Export](https://github.com/Tealina28/QQNT_Export) — early application framework and Protobuf field definitions
- [QQBackup/qq-win-db-key](https://github.com/QQBackup/qq-win-db-key) — database decryption, Protobuf definitions, schema
- [docs.aaqwq.top](https://docs.aaqwq.top/) — QQNT decryption tutorial and `pass key` calculator
- [QQDecrypt](https://qqbackup.github.io/QQDecrypt/) — database and field documentation
- [SQLiteStudio](https://sqlitestudio.pl/) / [SQLite](https://www.sqlite.org/) — manual decryption flow and `sqlite3`
- Frontend dependencies: Tailwind CSS, Apache ECharts, D3.js, Chart.js, SortableJS, Font Awesome; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

Thanks to [@ProudAurora](https://github.com/ProudAurora) for reporting issue #2, which led to the dissolved-group fix.

---

## Copyright

Copyright (C) 2025-2026 **star-picker**. All rights reserved.

The copyright of this project belongs to star-picker. You may use, modify and distribute it under the terms of [AGPL-3.0](LICENSE); redistributed modifications must keep this notice and remain open source under the same license.

Third-party components remain the property of their respective authors; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

---

## License and Disclaimer

Released under the [GNU Affero General Public License v3.0](LICENSE).

> This tool is intended only for exporting chat records **on your own device that you are authorized to access**, for personal backup and migration. Follow local laws and Tencent's software license. The author is not liable for data loss, account risk or legal issues caused by using this tool.
