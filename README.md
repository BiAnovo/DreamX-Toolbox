# DreamX Toolbox

DreamX 旗下的一体化影视后期桌面工具箱（Windows）。

采用「一体化无边框标题栏 + 日/夜涟漪主题切换 + 可折叠左侧工作区边栏 + 全局跨模块运行日志台」的模块化架构，内置以下 3 大核心后期模块：

1. **多版本交付（DreamX Deliver）**：DaVinci Resolve 多时间线矩阵批导、音轨/字幕映射、拖拽划选、`_` 后缀筛选、预检确认与断点恢复。
2. **音频批量命名（DreamX Audio）**：批量导入、分段规则校准、音频试听与转码、冲突校验与安全复制导出。
3. **摄像机编号（DreamX SetCamera）**：可视化扫描 DaVinci Resolve 媒体池，按正则提取机位字母预览并一键批量写入 `Camera #`。

## 目录结构

```text
DreamX-Toolbox/
├── backend/         # FastAPI 达芬奇引擎（Deliver + SetCamera）
├── audio-engine/    # 纯 Node.js 音频本地运行时（端口 4317）
├── frontend/        # Vue 3 + Pinia + Naive UI 统一工作台与 Electron 桌面壳
└── scripts/         # 启动与打包脚本
```

## 本地启动（双引擎）

```powershell
# 1. 启动达芬奇后端引擎（端口 8766，Mock 或 Resolve 模式）
Set-Location backend
$env:PYTHONPATH = "src"
$env:RESOLVE_MV_BRIDGE = "mock"
$env:RESOLVE_MV_PORT = "8766"
python -m resolve_multiversion

# 2. 启动音频本地引擎（端口 4317）
$env:WORKBENCH_EXPOSE_CLIENT_TOKEN = "1"
node audio-engine\server.mjs

# 3. 启动 Electron 桌面窗口
Set-Location frontend
$env:RESOLVE_MV_DEV_URL = "http://127.0.0.1:8766"
node .\node_modules\electron\cli.js .
```
