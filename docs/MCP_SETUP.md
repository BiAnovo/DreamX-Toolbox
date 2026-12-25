# DreamX Toolbox MCP 接入指南（Antigravity / Codex）

DreamX Toolbox 内置标准 **MCP (Model Context Protocol, stdio)** 服务，允许 **Antigravity**、**Codex** 等 AI 客户端直接以强类型 JSON 参数操控：

- **环境诊断**：`dreamx_environment`
- **DaVinci Resolve 摄像机编号（SetCamera）**：`dreamx_camera_preview` / `dreamx_camera_apply`
- **FFmpeg 批量视频压制（Compress）**：`dreamx_compress_plan` / `dreamx_compress_start` / `dreamx_compress_status` / `dreamx_compress_cancel`
- **DaVinci Resolve 多版本交付（Deliver）**：`dreamx_deliver_inspect` / `dreamx_deliver_apply_audio_roles` / `dreamx_deliver_preflight` / `dreamx_deliver_start` / `dreamx_deliver_status` / `dreamx_deliver_control`

---

## 一、双模式协同机制（无需担心抢占 Resolve）

MCP Server 启动后会自动判断后端运行模式：

1. **代理模式（`proxy`）**：当 DreamX Toolbox 桌面端正在运行时，后端会在 `%APPDATA%\DreamX-Toolbox\runtime.json` 注册当前随机端口与 `instance_id`。MCP 自动探活并转发请求到桌面端后端，**共享同一个 `operation_lock`**，不会冲突。
2. **独立无头模式（`standalone`）**：当桌面端未启动时，MCP 在进程内惰性加载后端 Service，仍可直接连接 DaVinci Resolve 或运行 FFmpeg 压制。
3. **手动指定后端地址（可选）**：开发调试时可通过环境变量 `DREAMX_BACKEND_URL=http://127.0.0.1:8766` 强制指向指定后端。

---

## 二、依赖安装

请使用系统中与 DaVinci Resolve 兼容的真实 Python 3.11+（**注意不要误用 `WindowsApps\python.exe` 占位符**）：

```powershell
# 查看真实 Python 路径
py -0p

# 安装 MCP 可选依赖（以 Python 3.14 为例）
& "C:\Users\Administrator\AppData\Local\Programs\Python\Python314\python.exe" -m pip install "mcp>=1.9,<2" "httpx>=0.27,<1"
```

---

## 三、客户端接入配置

### 1. Antigravity（`mcp_config.json`）

在 Antigravity 的 MCP 配置中添加：

```json
{
  "mcpServers": {
    "dreamx-toolbox": {
      "command": "C:\\Users\\Administrator\\AppData\\Local\\Programs\\Python\\Python314\\python.exe",
      "args": ["-m", "resolve_multiversion.mcp_server"],
      "env": {
        "PYTHONPATH": "C:\\Users\\Administrator\\Vedio\\DreamX-Toolbox\\backend\\src"
      }
    }
  }
}
```

### 2. Codex（`~/.codex/config.toml`）

```toml
[mcp_servers.dreamx-toolbox]
command = "C:\\Users\\Administrator\\AppData\\Local\\Programs\\Python\\Python314\\python.exe"
args = ["-m", "resolve_multiversion.mcp_server"]

[mcp_servers.dreamx-toolbox.env]
PYTHONPATH = "C:\\Users\\Administrator\\Vedio\\DreamX-Toolbox\\backend\\src"
```

> 如需无 Resolve 模拟测试，可在 `env` 中追加 `RESOLVE_MV_BRIDGE = "mock"`。

---

## 四、常用自然语言指令示例

- **环境检查**：「帮我检查一下 DreamX 环境、达芬奇连接状态和本机 FFmpeg 可用编码器。」
- **摄像机编号**：「先预览一下达芬奇当前工程媒体池的机位号提取分布，确认没问题后再写入 `Camera #`。」
- **视频压制**：「扫描 `D:\定稿` 目录，按 `720p_light` 预设算一下压制方案，先单条试压一条看看体积变化。」
- **多版本交付**：「查看达芬奇里所有以 `_` 结尾的时间线，用默认配置做一次 `0_成片` 和 `1_纯净版` 的批导预检。」

---

## 五、常见问题排查

| 现象 | 排查方式 |
|---|---|
| MCP 客户端报启动失败 / 找不到模块 | 检查 `command` 是否误指向 `WindowsApps\python.exe`，并确认 `PYTHONPATH` 指向 `backend\src` |
| `RESOLVE_NOT_CONNECTED` | 确认 DaVinci Resolve 已打开工程，且偏好设置 → 系统 → 常规 → 外部脚本使用设置为「本地」，再调用 `dreamx_environment(refresh=true)` |
| `CONFIRM_REPLACE_REQUIRED` | 视频压制选择了 `output_mode="replace"` 原地替换，必须向 AI 明确确认后传入 `options.confirm_replace=true` |
| `WARNING_ACKNOWLEDGEMENT_REQUIRED` | 多版本交付预检有告警项，核对告警后让 AI 把 `warning_codes` 传入 `acknowledged_warning_codes` 再启动 |
