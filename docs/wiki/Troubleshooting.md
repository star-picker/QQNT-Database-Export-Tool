# 故障排查 / Troubleshooting

[**中文**](#中文) | [English](#english)

---

## 中文

### 启动提示缺少数据库

错误通常长这样：

    请确保 'nt_msg.decrypt.db' 和 'profile_info.decrypt.db' 文件在以下目录中

检查：

1. 文件名是否以 .decrypt.db 结尾，而不是 .db 或 .clean.db。
2. 是否和 server.py / exe 在同一目录。
3. 是否用了 --workdir，且路径正确。
4. 文件是否有读取权限。

    python server.py --db-status

### 群聊列表为空 / 某个群不显示

先确认 group_info.decrypt.db 已加载。

如果只有个别群不显示，通常是该群在 group_msg_table 中缺少可用的群号（40030 为 NULL），常见于已解散的群。

v1.1.0 已修复：只要 40021（群 UID）有值，群就会保留，显示为“群聊(未知群号)”，可以正常预览和导出。

如果升级后仍不显示：

1. 确认运行的是 v1.1.0 或更高版本。
2. 执行 --list-groups 看该群 UID 是否出现。
3. 如果 40021 本身为空，消息无法关联到会话，需要检查原始数据库。

### FTS 搜索没有结果

1. 确认 buddy_msg_fts.decrypt.db / group_msg_fts.decrypt.db 已加载。
2. 确认索引库已解密且文件名正确。
3. 不加 --fts-chat-type 再试一次。
4. 仍无结果时，搜索会回退主表；主表也没有说明关键词不存在。

### 页面空白 / 一直“未连接”

1. 确认后端窗口没有报错退出。
2. 确认 9060 和 8765 没有被其他程序占用：

    netstat -ano | findstr :9060
    netstat -ano | findstr :8765

3. 强制刷新浏览器（Ctrl+F5）。
4. 检查浏览器控制台是否有 WebSocket 连接失败。
5. 如果改了端口，确认前端 connection.js 或 /server-info 的地址一致。

### Windows 控制台乱码 / UnicodeEncodeError

v1.1.0 已将 stdout/stderr 切换到 UTF-8，并对 print 做了兜底。如果仍遇到：

1. 使用 Windows Terminal 或 PowerShell 7。
2. 设置环境变量：

    set PYTHONUTF8=1
    set PYTHONIOENCODING=utf-8

3. 确认没有旧版本 exe 残留。

### 配置没有生效

1. 确认修改的是工作目录下的 export_config.json。
2. 检查文件是否是合法 JSON（不能有尾逗号）。
3. 检查是否有 UTF-8 BOM；v1.1.0 已兼容 BOM，但建议保存为无 BOM UTF-8。
4. 重启程序后再看。

### 打包后页面 404

build.spec 必须包含：

- index.html、db_editor.html、server_info.html、vision.html、ark-invest.html、api_docs.html
- connection.js
- html_templates/、lib/、export_config.json

缺少任何一项都会导致对应页面 404。参考 [构建与发布](Building)。

### 导出很慢 / 内存占用高

1. 缩小时间范围，或按会话分批导出。
2. 关闭不需要的 FTS 注入。
3. 避免一次导出全部群 + 全部格式。
4. 大群导出 HTML 时，图片和媒体会显著增加体积。

### 仍然无法解决

提交 Issue 时请附上：

- 版本号（Release tag 或 SERVER_VERSION）
- 操作系统与 Python 版本
- 复现步骤
- 脱敏后的日志
- 相关数据库的表结构，不要上传真实数据库

---

## English

### Missing database on startup

The error usually looks like:

    Please make sure 'nt_msg.decrypt.db' and 'profile_info.decrypt.db' are in the following directory

Check:

1. File names end with .decrypt.db, not .db or .clean.db.
2. They sit next to server.py / the executable.
3. --workdir, if used, points to the right directory.
4. The files are readable.

    python server.py --db-status

### Empty group list / a group is missing

First confirm group_info.decrypt.db is loaded.

If only some groups are missing, the group likely has no usable UIN (40030 is NULL) in group_msg_table — common for dissolved groups.

Fixed in v1.1.0: as long as 40021 (group UID) exists, the group is kept, shown as “群聊(未知群号)”, and can be previewed and exported.

If it is still missing after upgrading:

1. Confirm you run v1.1.0 or newer.
2. Run --list-groups and check whether the group UID appears.
3. If 40021 itself is NULL, the messages cannot be associated with a conversation; inspect the source database.

### FTS search returns nothing

1. Confirm buddy_msg_fts.decrypt.db / group_msg_fts.decrypt.db are loaded.
2. Confirm the indexes are decrypted and named correctly.
3. Try without --fts-chat-type.
4. Search falls back to the main tables; no result means the keyword is absent.

### Blank page / stuck at “not connected”

1. Make sure the backend did not exit with an error.
2. Make sure ports 9060 and 8765 are free:

    netstat -ano | findstr :9060
    netstat -ano | findstr :8765

3. Hard refresh (Ctrl+F5).
4. Check the browser console for WebSocket failures.
5. If ports were changed, make sure connection.js or /server-info matches.

### Windows console encoding / UnicodeEncodeError

v1.1.0 switches stdout/stderr to UTF-8 and guards print. If it still happens:

1. Use Windows Terminal or PowerShell 7.
2. Set:

    set PYTHONUTF8=1
    set PYTHONIOENCODING=utf-8

3. Make sure no old executable is being run.

### Config changes have no effect

1. Edit export_config.json in the working directory.
2. Validate the JSON (no trailing commas).
3. Check for a UTF-8 BOM; v1.1.0 tolerates it, but BOM-less UTF-8 is preferred.
4. Restart the program.

### Pages 404 after packaging

build.spec must include:

- index.html, db_editor.html, server_info.html, vision.html, ark-invest.html, api_docs.html
- connection.js
- html_templates/, lib/, export_config.json

Missing any of these causes 404s. See [Building](Building#english).

### Slow export / high memory

1. Narrow the time range or export in batches.
2. Disable FTS injection you do not need.
3. Avoid exporting every group in every format at once.
4. HTML exports of large groups with media grow quickly.

### Still stuck

When opening an issue, include:

- Version (release tag or SERVER_VERSION)
- OS and Python version
- Reproduction steps
- Sanitized logs
- Relevant table schemas; never upload real databases
