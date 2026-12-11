# Third-Party Notices

[简体中文](THIRD_PARTY_NOTICES.zh-CN.md) | **English**

ARK-1 bundles or depends on the following third-party components. Their
licenses apply to those components; the ARK-1 source itself is licensed
under AGPL-3.0 (see [LICENSE](LICENSE)).

## Bundled frontend libraries (lib/)

| Component | Version / file | License | Upstream |
|---|---|---|---|
| Tailwind CSS | `lib/tailwind.min.js` | MIT | <https://github.com/tailwindlabs/tailwindcss> |
| Apache ECharts | `lib/echarts.min.js` | Apache-2.0 | <https://github.com/apache/echarts> |
| echarts-wordcloud | `lib/echarts-wordcloud.min.js` | Apache-2.0 | <https://github.com/ecomfe/echarts-wordcloud> |
| D3.js | `lib/d3.min.js` | ISC | <https://github.com/d3/d3> |
| Chart.js | `lib/chart.umd.min.js` | MIT | <https://github.com/chartjs/Chart.js> |
| SortableJS | `lib/Sortable.min.js` | MIT | <https://github.com/SortableJS/Sortable> |
| Font Awesome Free | `lib/css`, `lib/js`, `lib/webfonts` | Icons CC BY 4.0; Fonts SIL OFL 1.1; Code MIT | <https://github.com/FortAwesome/Font-Awesome> |

The bundled files are unmodified upstream distributions except for file
renames. Refer to each upstream project for the full license text.

## Python dependencies

| Package | License | Upstream |
|---|---|---|
| aiohttp | Apache-2.0 AND MIT | <https://github.com/aio-libs/aiohttp> |
| websockets | BSD-3-Clause | <https://github.com/python-websockets/websockets> |
| blackboxprotobuf | MIT | <https://github.com/ydkhatri/blackboxprotobuf> |

## Build / test tools (not distributed)

PyInstaller (GPL-2.0-or-later with bootloader exception), pytest (MIT).
