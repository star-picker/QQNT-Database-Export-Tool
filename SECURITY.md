**简体中文** | [English](SECURITY.en.md)

# Security Policy

## Supported Versions

| Version | Supported |
|---|---|
| 1.1.x | ✅ 安全更新 |
| 1.0.x | ⚠️ 仅严重问题 |
| < 1.0 | ❌ |

## 报告漏洞

**请不要通过公开 Issue 报告安全漏洞。**

使用 GitHub 的私密漏洞报告功能：

<https://github.com/star-picker/QQNT-Database-Export-Tool/security/advisories/new>

报告中请尽量包含：

- 受影响版本（Release 版本号，或 `server.py` 中的 `SERVER_VERSION`）
- 操作系统与 Python 版本
- 复现步骤与最小化样本（**不要上传真实数据库或密钥**）
- 影响范围（读取、写入、认证绕过、XSS、路径穿越等）
- 相关日志（请先脱敏）

## 响应流程

| 阶段 | 目标 |
|---|---|
| 确认收到 | 72 小时内 |
| 初步评估 | 7 天内 |
| 修复与披露 | 视严重程度协商，修复后发布安全公告 |

在修复发布前，请勿公开漏洞细节。我们会在公告中致谢报告者（如你愿意）。

## 安全边界

本项目会读取本地聊天数据库，并在启用 `--lan` / `--remote-access` 时暴露 HTTP/WebSocket 服务。以下问题属于安全范围：

- 恶意数据库文件导致命令执行、路径穿越或任意文件读写
- 远程访问模式的认证绕过、Token 泄露、CSRF/DNS rebinding
- Web UI 或导出 HTML 中的 XSS
- 文件浏览/导出功能的路径穿越
- 依赖组件的已知高危漏洞

以下问题不属于本项目的安全范围：

- 需要本机物理访问或已控制操作系统的攻击
- QQ 客户端本身的漏洞
- 数据库解密行为本身的合法性争议
- 需要真实用户数据才能复现的隐私问题

## 安全建议

- 不要把 `decrypt.config`、`*.db`、`log/`、`output/` 提交到 Git 或上传到公开渠道。
- 远程访问仅在可信局域网使用，并定期更换 Token。
- 从官方 Release 或本仓库源码构建，不要运行来源不明的 exe。
