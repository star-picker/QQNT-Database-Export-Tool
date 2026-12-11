# FTS 全文检索 / FTS Search

[**中文**](#中文) | [English](#english)

---

## 中文

ARK-1 支持 SQLite FTS5 全文索引，用于在聊天记录中快速搜索关键词。

### 需要的索引库

| 文件 | 用途 |
|---|---|
| buddy_msg_fts.decrypt.db | 私聊消息索引 |
| group_msg_fts.decrypt.db | 群聊消息索引 |

两个库都是可选的；没有索引库时，搜索会回退到主表扫描，速度会慢一些。

索引库需要先解密，命名同样是 *.decrypt.db。

### 启动时加载

程序启动时会自动扫描工作目录中的上述文件。日志里会显示：

    已加载可选数据库: buddy_msg_fts.decrypt.db
    已加载可选数据库: group_msg_fts.decrypt.db

也可以运行 --db-status 确认加载状态。

### CLI 搜索

    python server.py --fts-search "兰州拉面" --fts-chat-type group --fts-search-limit 20
    python server.py --fts-search "项目" --fts-chat-type friend

| 参数 | 说明 |
|---|---|
| --fts-search QUERY | 搜索关键词 |
| --fts-chat-type friend/group | 限定私聊或群聊 |
| --fts-search-limit N | 返回条数，默认 50 |
| --fts-friend on/off | 启动时启用/禁用私聊 FTS 注入 |
| --fts-group on/off | 启动时启用/禁用群聊 FTS 注入 |
| --fts-strip-on-startup | 启动时清理不兼容的 FTS 触发器 |

### Web 搜索

加载索引库后，Web 控制台会出现搜索入口。搜索结果会显示命中的消息片段、时间和会话，可以跳转到对应聊天。

### FTS 注入与回退

部分消息在主库里缺少可读文本，但索引里仍有内容。ARK-1 会在预览/导出时把 FTS 文本注入到消息中；如果主表查不到，也会用 FTS 结果兜底。

相关配置在 export_config.json：

    "fts_inject_friend": true,
    "fts_inject_group": true

注意：代码内置默认值是 false（需要用户主动开启）；仓库自带的 export_config.json 已设为 true。升级时如果保留旧配置，以旧配置为准。

### 性能建议

- 索引库越大，首次搜索越慢；建议只保留需要的索引。
- 搜索时尽量指定 --fts-chat-type，避免同时扫两个库。
- 如果索引损坏，先备份，再考虑重建；--fts-strip-on-startup 只处理触发器兼容问题，不重建索引。

### 常见问题

**搜索没有结果**

1. 确认索引库已加载（--db-status）。
2. 确认关键词确实存在于索引中。
3. 尝试不指定 --fts-chat-type。
4. 没有索引库时会回退主表，仍无结果说明主表也没有匹配文本。

**提示触发器错误**

索引可能来自不同版本的 tokenizer。先备份数据库，再尝试 --fts-strip-on-startup；仍失败则重建索引。

---

## English

ARK-1 supports SQLite FTS5 indexes for fast keyword search across chat history.

### Index databases

| File | Purpose |
|---|---|
| buddy_msg_fts.decrypt.db | Private-chat index |
| group_msg_fts.decrypt.db | Group-chat index |

Both are optional. Without them, search falls back to scanning the main tables, which is slower.

The indexes must be decrypted and named *.decrypt.db.

### Loading

The program scans the working directory on startup. The log shows:

    Loaded optional database: buddy_msg_fts.decrypt.db
    Loaded optional database: group_msg_fts.decrypt.db

Run --db-status to confirm.

### CLI search

    python server.py --fts-search "ramen" --fts-chat-type group --fts-search-limit 20
    python server.py --fts-search "project" --fts-chat-type friend

| Flag | Description |
|---|---|
| --fts-search QUERY | Search query |
| --fts-chat-type friend/group | Restrict to private or group chat |
| --fts-search-limit N | Result limit, default 50 |
| --fts-friend on/off | Enable/disable private-chat FTS injection on startup |
| --fts-group on/off | Enable/disable group-chat FTS injection on startup |
| --fts-strip-on-startup | Remove incompatible FTS triggers on startup |

### Web search

When the indexes are loaded, the console shows a search entry. Results include the matching snippet, timestamp and conversation, and can jump to the chat.

### Injection and fallback

Some messages lack readable text in the main table but have content in the index. ARK-1 injects FTS text during preview/export and falls back to FTS when the main table has no row.

Config in export_config.json:

    "fts_inject_friend": true,
    "fts_inject_group": true

Note: the built-in default is false (opt-in); the bundled export_config.json sets both to true. On upgrade, your existing config wins.

### Performance

- Larger indexes make the first search slower; keep only the indexes you need.
- Pass --fts-chat-type to avoid scanning both indexes.
- If an index is corrupted, back it up before rebuilding. --fts-strip-on-startup only fixes trigger compatibility; it does not rebuild the index.

### Troubleshooting

**No results**

1. Confirm the index is loaded (--db-status).
2. Confirm the keyword exists in the index.
3. Try without --fts-chat-type.
4. Without an index, search falls back to the main table; no results means the main table has no matching text either.

**Tokenizer/trigger errors**

The index may come from a different tokenizer version. Back up the database, then try --fts-strip-on-startup; if it still fails, rebuild the index.
