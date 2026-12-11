# Changelog

[简体中文](CHANGELOG.md) | **English**

All notable changes to ARK-1 are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
versioning follows [Semantic Versioning](https://semver.org/),
and commits follow [Conventional Commits](https://www.conventionalcommits.org/).

## [Unreleased]

### Added

- **feat(skill):** add the `skills/ark1` agent skill and `ark1_headless.py` for read-only AI access to status, contacts, chat history and FTS search

## [1.1.0] - 2026-12-11

First feature release, with the core synced from ARK v15.0.13.

### Added

- **feat(fts):** FTS5 search backed by `buddy_msg_fts` and `group_msg_fts`
- **feat(fts):** FTS injection, missing-index fallback and a web search UI
- **feat(fts):** CLI flags `--fts-search`, `--fts-chat-type`, `--fts-search-limit`, `--fts-friend`, `--fts-group`, `--fts-strip-on-startup`
- **feat(db-editor):** `/db-editor` with table browsing, row editing, SQL and BLOB editing
- **feat(db-editor):** BLOB views and write-back for Hex, Base64 and Protobuf
- **feat(remote):** `--lan` / `--remote-access` for LAN and cross-device access
- **feat(remote):** Token authentication, `/server-info` page and the `connection.js` frontend bridge
- **feat(vision):** `/vision` panel and `/api/vision/stream` event stream
- **feat(db):** Optional `emoji`, `collection`, `files_in_chat` and `rich_media` databases with graceful fallback
- **feat(audit):** Audit log for remote connections, database writes and exports; disable with `--no-audit`
- **feat(cli):** New flags `--db-status`, `--db-tables`, `--db-query`, `--db-update`, `--db-data`, `--workdir`, `--api-action`, `--log-tail`
- **feat(web):** `/server-info.json` endpoint and connection info page

### Changed

- **chore(config):** Default UI language is now `zh-CN`
- **chore(version):** Version unified as `v1.1.0`

### Fixed

- **fix(group):** dissolved groups with an empty `40030` UIN are now listed and previewable (#2)
- **fix(group):** normalize group UIN mapping keys to strings so group names resolve
- **fix(config):** UTF-8 BOM no longer makes `load_config` silently fall back (v15.0.4)
- **fix(api):** `get_state` now returns correct database categories and workdir paths (v15.0.5)
- **fix(web):** Fixed `index.html` cache headers and custom export format display (v15.0.6)
- **fix(fts):** Fixed empty FTS text tags and broken FTS toggles (v15.0.10 / v15.0.11)
- **fix(fts):** Fixed FTS fallback scope and slow queries (v15.0.9)
- **fix(win):** Fixed crashes when printing non-GBK Unicode to Windows consoles (v15.0.9)

### Security

- **security(remote):** Remote access is opt-in and always requires token authentication
- **security(audit):** Remote connections, writes and exports are audited by default

### Build

- **build(spec):** Rewrote `build.spec` to include all pages, `connection.js`, `html_templates` and `lib`
- **build(ci):** Added GitHub Actions CI (multi-version Python) and a Windows build/release workflow

### Documentation

- **docs(readme):** Rewrote the README with a feature matrix, quick start, CLI/API examples, FAQ and versioning
- **docs(community):** Added `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md` and `THIRD_PARTY_NOTICES.md`
- **docs(build):** Added `docs/BUILD.md`

### Tests

- **test(smoke):** Added release smoke tests covering version, entry point and required assets

## [1.0.0] - 2026-08-10

### Added

- First stable release: chat preview, multi-format export, group members/essences/announcements/notifications
- Built-in SQLCipher decryption flow and web console

## [0.9.0] - 2025-08-09

### Added

- Beta: JSON / CSV / TXT export, Protobuf field decoding, one-click export

[Unreleased]: https://github.com/star-picker/QQNT-Database-Export-Tool/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/star-picker/QQNT-Database-Export-Tool/compare/release...v1.1.0
[1.0.0]: https://github.com/star-picker/QQNT-Database-Export-Tool/releases/tag/release
[0.9.0]: https://github.com/star-picker/QQNT-Database-Export-Tool/releases/tag/pre-release
