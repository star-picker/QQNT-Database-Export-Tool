**简体中文** | [English](CHANGELOG.en.md)

# Changelog

本文件记录 ARK-1 的所有重要变更。

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)，
提交信息遵循 [Conventional Commits](https://www.conventionalcommits.org/zh-hans/)。

## [Unreleased]

### Added

- **feat(skill):** 新增 `skills/ark1` agent skill 与 `ark1_headless.py`，支持 AI 只读调用状态、群/好友、聊天记录与 FTS 搜索

## [1.1.0] - 2026-12-11

首个功能版本，内核同步自 ARK v15.0.13。

### Added

- **feat(fts):** 新增 FTS5 全文检索，支持 `buddy_msg_fts` 与 `group_msg_fts` 两个索引库
- **feat(fts):** 新增 FTS 注入、缺失回退与 Web 搜索界面
- **feat(fts):** 新增 CLI 参数 `--fts-search`、`--fts-chat-type`、`--fts-search-limit`、`--fts-friend`、`--fts-group`、`--fts-strip-on-startup`
- **feat(db-editor):** 新增 `/db-editor` 数据库编辑器，支持表浏览、行编辑、SQL 执行与 BLOB 编辑
- **feat(db-editor):** BLOB 支持 Hex、Base64、Protobuf 三种视图与写回
- **feat(remote):** 新增 `--lan` / `--remote-access` 局域网与跨设备访问模式
- **feat(remote):** 新增 Token 认证、`/server-info` 连接信息页与前端 `connection.js` 配置桥
- **feat(vision):** 新增 `/vision` 实时面板与 `/api/vision/stream` 事件流
- **feat(db):** 支持可选数据库 `emoji`、`collection`、`files_in_chat`、`rich_media`，缺失时自动降级
- **feat(audit):** 新增操作审计日志，覆盖远程连接、数据库写入与导出操作；新增 `--no-audit` 关闭开关
- **feat(cli):** 新增 `--db-status`、`--db-tables`、`--db-query`、`--db-update`、`--db-data`、`--workdir`、`--api-action`、`--log-tail` 等参数
- **feat(web):** 新增 `/server-info.json` 接口与连接信息页面

### Changed

- **chore(config):** 默认界面语言改为 `zh-CN`
- **chore(version):** 版本号统一为 `v1.1.0`

### Fixed

- **fix(group):** 修复已解散群聊（`40030` 群号为空）不出现在群列表、无法预览的问题（#2）
- **fix(group):** 群号映射统一按字符串匹配，修复群名回填失败
- **fix(config):** 修复 UTF-8 BOM 导致 `load_config` 静默回退的问题（v15.0.4）
- **fix(api):** 修复 `get_state` 端点数据库分类与 workdir 路径错误（v15.0.5）
- **fix(web):** 修复 `index.html` 缓存头与自定义导出格式显示错误（v15.0.6）
- **fix(fts):** 修复 FTS 空白文本空标签与开关控制失效（v15.0.10 / v15.0.11）
- **fix(fts):** 修复 FTS 兜底范围与高性能查询问题（v15.0.9）
- **fix(win):** 修复 Windows GBK 控制台输出 Unicode 字符时的崩溃（v15.0.9）

### Security

- **security(remote):** 远程访问默认关闭，启用后强制 Token 认证
- **security(audit):** 远程连接、写库与导出操作默认写入审计日志

### Build

- **build(spec):** 重写 `build.spec`，补齐全部页面、`connection.js`、`html_templates` 与 `lib` 资源
- **build(ci):** 新增 GitHub Actions CI（多版本 Python）与 Windows 构建/发布工作流

### Documentation

- **docs(readme):** 重写 README，补充功能矩阵、快速开始、CLI/API 示例、FAQ 与版本策略
- **docs(community):** 新增 `CONTRIBUTING.md`、`SECURITY.md`、`CODE_OF_CONDUCT.md`、`THIRD_PARTY_NOTICES.md`
- **docs(build):** 新增 `docs/BUILD.md`

### Tests

- **test(smoke):** 新增发布冒烟测试，校验版本、入口与关键资源完整性

## [1.0.0] - 2026-08-10

### Added

- 首个稳定版本：聊天记录预览、多格式导出、群成员/精华/公告/通知导出
- 内置 SQLCipher 解密流程与 Web UI 控制台

## [0.9.0] - 2025-08-09

### Added

- Beta 版本：JSON / CSV / TXT 导出、Protobuf 字段解析、一键导出

[Unreleased]: https://github.com/star-picker/QQNT-Database-Export-Tool/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/star-picker/QQNT-Database-Export-Tool/compare/release...v1.1.0
[1.0.0]: https://github.com/star-picker/QQNT-Database-Export-Tool/releases/tag/release
[0.9.0]: https://github.com/star-picker/QQNT-Database-Export-Tool/releases/tag/pre-release
