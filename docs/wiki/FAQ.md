# FAQ

[**中文**](#中文) | [English](#english)

---

## 中文

### 这个项目收费吗？

不收费。代码以 AGPL-3.0 发布，可以自由使用、修改和分发；分发修改版时需要保留版权声明并以相同许可证开源。

### 会上传我的聊天记录吗？

不会。所有解析、预览和导出都在本机完成；程序不包含上传逻辑，也没有遥测。

### 支持哪些平台？

Windows 提供单文件 exe；macOS / Linux 可以从源码运行。源码运行需要 Python 3.10+。

### 需要先解密数据库吗？

需要。程序读取的是 *.decrypt.db；如果只有 *.clean.db，需要提供密钥并运行 --sqlcipher。

### 能恢复已删除的消息吗？

不能。程序只读取数据库里仍然存在的数据；已经不在数据库中的内容无法恢复。

### 为什么某个群显示“群聊(未知群号)”？

该群在 group_msg_table 中没有可用的群号（40030 为 NULL），常见于已解散的群。v1.1.0 起会保留这些群，消息仍可预览和导出。

### 为什么 Release 里有时只有源码包？

Windows 构建依赖 Actions 或本地 Windows 环境；额度不足时会先发布源码包。可以按 [构建与发布](Building) 自行打包。

### 怎么升级？

备份数据库和 export_config.json，退出旧程序，替换程序文件，保留数据库和配置，再启动新版本。

### 可以同时管理多个 QQ 账号吗？

v1.1.0 不支持多账号 Profile；请为每个账号使用独立的工作目录（--workdir）。

### 可以把工具放到服务器上给多人用吗？

技术上可以，但请只在可信网络中使用，并注意 AGPL 与隐私要求。程序不提供 HTTPS，不要直接暴露公网；公网部署请放在 HTTPS 反向代理和额外认证之后。

### 遇到问题怎么反馈？

先看 [故障排查](Troubleshooting)。仍无法解决时提交 Issue，附版本、系统、复现步骤和脱敏日志；不要上传真实数据库或密钥。

---

## English

### Is it free?

Yes. The code is released under AGPL-3.0; you may use, modify and distribute it. Redistributed modifications must keep the copyright notice and remain open source under the same license.

### Does it upload my chats?

No. Parsing, preview and export all happen locally; there is no upload logic or telemetry.

### Which platforms are supported?

Windows has a single-file executable; macOS / Linux run from source with Python 3.10+.

### Do I need to decrypt the databases first?

Yes. The program reads *.decrypt.db. If you only have *.clean.db, provide the key and run --sqlcipher.

### Can it recover deleted messages?

No. It only reads data still present in the database.

### Why does a group show “群聊(未知群号)”?

The group has no usable UIN (40030 is NULL) in group_msg_table, common for dissolved groups. Since v1.1.0 these groups are kept and their messages remain previewable and exportable.

### Why are releases sometimes source-only?

Windows builds depend on Actions or a local Windows environment. When minutes are unavailable, a source-only release is published; see [Building](Building#english) to build it yourself.

### How do I upgrade?

Back up the databases and export_config.json, stop the old program, replace the program files, keep the databases and config, then start the new version.

### Can it manage multiple QQ accounts at once?

v1.1.0 does not support multi-account profiles; use a separate --workdir per account.

### Can I host it for multiple users?

Technically yes, but only on a trusted network, and mind AGPL and privacy. The program does not provide HTTPS; do not expose it directly. For internet access, put it behind an HTTPS reverse proxy with additional authentication.

### How do I report a problem?

Start with [Troubleshooting](Troubleshooting#english). If that does not help, open an issue with the version, OS, reproduction steps and sanitized logs; never upload real databases or keys.
