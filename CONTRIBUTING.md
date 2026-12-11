**简体中文** | [English](CONTRIBUTING.en.md)

# Contributing to ARK-1

感谢你愿意为 ARK-1 做出贡献。本文说明开发流程、提交规范与审查标准。

## 目录

- [行为准则](#行为准则)
- [开始之前](#开始之前)
- [开发环境](#开发环境)
- [分支模型](#分支模型)
- [提交规范](#提交规范)
- [代码风格](#代码风格)
- [测试](#测试)
- [Pull Request 流程](#pull-request-流程)
- [发布流程](#发布流程)
- [许可证](#许可证)

## 行为准则

参与本项目即表示你同意遵守 [CODE_OF_CONDUCT.zh-CN.md](CODE_OF_CONDUCT.zh-CN.md)。

## 开始之前

- 提交 Issue 前请先搜索是否已有相同问题。
- 较大的功能或重构，请先开 Issue 讨论方案，避免无效开发。
- 安全漏洞不要公开提交 Issue，请按 [SECURITY.md](SECURITY.md) 私密报告。
- 不要在 Issue / PR 中上传真实数据库、密钥、Token 或包含个人信息的截图。

## 开发环境

要求 Python 3.10+。

```bash
git clone https://github.com/star-picker/QQNT-Database-Export-Tool.git
cd QQNT-Database-Export-Tool

python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS / Linux: source .venv/bin/activate

pip install -r requirements.txt
pip install pytest pyinstaller
```

启动：

```bash
python server.py --no-browser
```

## 分支模型

| 分支 | 用途 |
|---|---|
| `main` | 稳定发布分支，只接受经过审查的 PR |
| `release/x.y` | 维护版本（如 `release/1.1`），只接受修复类变更 |
| `feat/<topic>` | 新功能 |
| `fix/<topic>` | 问题修复 |
| `docs/<topic>` | 文档 |
| `chore/<topic>` | 构建、依赖、工具链 |

分支名使用小写英文与短横线，例如 `feat/fts-search-ui`。

## 提交规范

本项目使用 [Conventional Commits 1.0.0](https://www.conventionalcommits.org/zh-hans/)。

格式：

```text
<type>(<scope>): <subject>

<body>

<footer>
```

### type

| type | 用途 |
|---|---|
| `feat` | 新功能 |
| `fix` | 问题修复 |
| `perf` | 性能优化 |
| `refactor` | 不改变行为的重构 |
| `docs` | 文档 |
| `test` | 测试 |
| `build` | 构建 / 打包 |
| `ci` | CI 配置 |
| `chore` | 其他维护工作 |
| `revert` | 回滚 |

### scope

常用 scope：`fts`、`db-editor`、`remote`、`vision`、`export`、`cli`、`web`、`config`、`build`、`docs`。

### 示例

```text
feat(fts): add group message search to the web console

fix(remote): reject requests without a valid token

docs(readme): document the LAN mode and token flow

chore(release): prepare v1.1.0
```

### 破坏性变更

在 type/scope 后加 `!`，并在 footer 中写 `BREAKING CHANGE:`：

```text
feat(api)!: rename get_state to system_info

BREAKING CHANGE: clients must use the new command name.
```

## 代码风格

- Python 4 空格缩进，遵循 PEP 8；单文件模块保持现有组织方式。
- HTML/JS/CSS 2 空格缩进，UTF-8，LF 换行（`.gitattributes` 会对 `.bat` 使用 CRLF）。
- 新增用户可见文本使用中文；日志与异常信息保持可检索。
- 不要提交数据库、密钥、导出文件、日志、构建产物。
- 大文件（exe、二进制资源）请说明来源与许可证。

## 测试

发布前至少运行：

```bash
python -m compileall -q server.py tests
pytest -q
```

涉及数据库、FTS、导出的改动，请补充可离线运行的测试或说明手工验证步骤。不要依赖真实聊天数据。

## Pull Request 流程

1. Fork 仓库并从 `main` 创建分支。
2. 按上面的规范提交，保持提交粒度清晰。
3. 填写 PR 模板，关联 Issue（如 `Closes #2`）。
4. 确保 CI 通过、无新增告警。
5. 维护者会进行 Review；合并方式为 Squash Merge，PR 标题需符合 Conventional Commits。
6. 合并后由维护者更新 `CHANGELOG.md` 与版本号。

## 发布流程

仅维护者执行：

1. 更新 `CHANGELOG.md` 与 `pyproject.toml` / `server.py` 版本号。
2. 提交 `chore(release): prepare vX.Y.Z`。
3. 打 annotated tag：`git tag -a vX.Y.Z -m "vX.Y.Z"`。
4. 推送 tag，GitHub Actions 会构建 Windows 产物并创建 Release。
5. 核对 Release 资产与校验和。

## 许可证

本项目使用 [AGPL-3.0](LICENSE)。提交 PR 即表示你同意将贡献以相同许可证发布，并确认你有权提交相关代码与资源。
