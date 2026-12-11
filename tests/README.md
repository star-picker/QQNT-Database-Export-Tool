**简体中文** | [English](README.en.md)

# Tests

本目录只包含可离线运行、不依赖真实聊天数据库的冒烟测试。

```bash
pip install -r requirements.txt pytest
pytest -q
```

涉及数据库/FTS/导出的完整测试依赖真实环境，不在公开仓库中提供。
