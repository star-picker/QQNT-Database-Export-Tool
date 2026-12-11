# 数据库编辑器 / Database Editor

[**中文**](#中文) | [English](#english)

---

## 中文

数据库编辑器位于 http://localhost:9060/db-editor，用于直接查看和修改 QQNT 数据库。它适合排查数据问题、修复异常字段和查看原始 BLOB。

> 写库有风险。修改前请备份 *.decrypt.db，尤其是 nt_msg.decrypt.db。

### 功能

- 浏览所有已加载数据库、表和字段
- 查看表结构、字段类型和说明
- 分页查看数据
- 编辑单元格并写回
- 执行任意 SQL
- BLOB 的 Hex / Base64 / Protobuf 三种视图与写回

### 浏览数据

1. 在左侧选择数据库，例如 nt_msg.decrypt.db。
2. 选择表，例如 group_msg_table。
3. 使用分页控件翻页。
4. 点击单元格查看完整内容。

字段说明来自内置字段表；未识别的字段只显示编号。

### 编辑单元格

1. 双击单元格或点击编辑按钮。
2. 输入新值；BLOB 字段可以选择 Hex / Base64 / Protobuf。
3. 确认后直接写回数据库。

注意：

- 写回是立即生效的，没有撤销。
- 修改主键、时间戳、消息内容前请先备份。
- 修改后建议重新执行 --db-status，确认数据库仍可正常读取。

### BLOB 编辑

BLOB 字段通常是 protobuf。编辑器提供三种模式：

| 模式 | 适用场景 |
|---|---|
| Hex | 任意二进制，最安全，不依赖 schema |
| Base64 | 复制/粘贴二进制内容 |
| Protobuf | 已知字段结构，可读性最好 |

Protobuf 模式依赖 blackboxprotobuf 推断字段类型；复杂消息可能无法完整还原。无法推断时请改用 Hex。

### SQL 编辑器

可以执行 SELECT、UPDATE、INSERT、DELETE 等语句。建议：

- 先用 SELECT 验证条件。
- 批量 UPDATE/DELETE 前备份。
- 不要修改 FTS 内部表，除非你清楚后果。
- 写操作会记入审计日志。

### 安全建议

- 只在本地使用编辑器；不要通过公网暴露 /db-editor。
- 修改前关闭导出任务，避免读到半写入状态。
- 不要把包含真实数据的 db-editor 截图发到公开渠道。
- 出现异常时，用备份恢复，而不是继续手改。

---

## English

The database editor lives at http://localhost:9060/db-editor and lets you inspect and modify QQNT databases directly. It is useful for debugging data issues, repairing fields and inspecting raw BLOBs.

> Writing is risky. Back up *.decrypt.db before modifying anything, especially nt_msg.decrypt.db.

### Features

- Browse every loaded database, table and column
- Inspect schema, types and descriptions
- Paginated data view
- Edit cells and write them back
- Run arbitrary SQL
- BLOB views and write-back for Hex / Base64 / Protobuf

### Browsing

1. Pick a database on the left, e.g. nt_msg.decrypt.db.
2. Pick a table, e.g. group_msg_table.
3. Use the pagination controls.
4. Click a cell to see its full value.

Field descriptions come from the built-in field table; unknown fields show only their number.

### Editing cells

1. Double-click a cell or click edit.
2. Enter a value; BLOB fields can use Hex / Base64 / Protobuf.
3. Confirm to write directly to the database.

Notes:

- Writes take effect immediately; there is no undo.
- Back up before changing primary keys, timestamps or message content.
- After editing, run --db-status to confirm the database still loads.

### BLOB editing

BLOBs are usually protobuf. Three modes are available:

| Mode | Use case |
|---|---|
| Hex | Any binary; safest, schema-independent |
| Base64 | Copy/paste binary content |
| Protobuf | Known schema; most readable |

Protobuf mode relies on blackboxprotobuf to infer field types; complex messages may not round-trip. Use Hex when inference fails.

### SQL editor

You can run SELECT, UPDATE, INSERT, DELETE and other statements. Recommendations:

- Validate conditions with SELECT first.
- Back up before bulk UPDATE/DELETE.
- Do not modify internal FTS tables unless you know the consequences.
- Writes are recorded in the audit log.

### Safety

- Use the editor locally only; never expose /db-editor to the public internet.
- Stop export tasks before editing to avoid reading half-written state.
- Do not post screenshots containing real data publicly.
- If something goes wrong, restore from backup instead of continuing to edit.
