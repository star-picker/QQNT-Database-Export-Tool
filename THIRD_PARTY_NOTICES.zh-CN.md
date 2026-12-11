# 第三方组件声明

[English](THIRD_PARTY_NOTICES.md) | **简体中文**

ARK-1 内置或依赖以下第三方组件。以下许可证仅适用于对应组件；ARK-1 自身源代码使用 AGPL-3.0（见 [LICENSE](LICENSE)）。

## 内置前端库（lib/）

| 组件 | 版本 / 文件 | 许可证 | 上游 |
|---|---|---|---|
| Tailwind CSS | `lib/tailwind.min.js` | MIT | <https://github.com/tailwindlabs/tailwindcss> |
| Apache ECharts | `lib/echarts.min.js` | Apache-2.0 | <https://github.com/apache/echarts> |
| echarts-wordcloud | `lib/echarts-wordcloud.min.js` | Apache-2.0 | <https://github.com/ecomfe/echarts-wordcloud> |
| D3.js | `lib/d3.min.js` | ISC | <https://github.com/d3/d3> |
| Chart.js | `lib/chart.umd.min.js` | MIT | <https://github.com/chartjs/Chart.js> |
| SortableJS | `lib/Sortable.min.js` | MIT | <https://github.com/SortableJS/Sortable> |
| Font Awesome Free | `lib/css`、`lib/js`、`lib/webfonts` | 图标 CC BY 4.0；字体 SIL OFL 1.1；代码 MIT | <https://github.com/FortAwesome/Font-Awesome> |

内置文件均为上游未修改的发行版，仅调整了文件名。完整许可证请参阅各上游项目。

## Python 依赖

| 包 | 许可证 | 上游 |
|---|---|---|
| aiohttp | Apache-2.0 AND MIT | <https://github.com/aio-libs/aiohttp> |
| websockets | BSD-3-Clause | <https://github.com/python-websockets/websockets> |
| blackboxprotobuf | MIT | <https://github.com/ydkhatri/blackboxprotobuf> |

## 构建 / 测试工具（不随发行版分发）

PyInstaller（GPL-2.0-or-later，含 bootloader 例外）、pytest（MIT）。
