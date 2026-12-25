# DreamX Toolbox 设计系统与统一整改规范（Design System v1.0）

> 本文档是 **DreamX Toolbox** 全站视觉层级、色彩语义、组件原语与跨模块整改的唯一设计基线。前端样式技术栈为 **SCSS（Sass） + CSS Custom Properties + Naive UI 主题注入**。后续所有存量模块重构与新增模块开发，均以本规范为准，不再在各模块内各自造轮子或硬编码色值。

---

## 一、现状审计：为什么现在会觉得“乱”？

对 `frontend/src` 全量扫描后，当前不统一的核心根源集中在 **色彩层级失控** 与 **组件碎片化** 两类问题：

### 1.1 颜色与表面层级混乱（实测数据）

| 问题类别 | 现状实测 | 导致的视觉/体验问题 |
| --- | --- | --- |
| **表面灰阶分裂** | `_tokens.scss` 定义了 5 级暗色灰阶，而 `naive-theme.ts` 又独立硬编码了 `#14161D` / `#1E212B` / `#1B1E28`（共 **164 处硬编码色值**） | 弹窗、下拉菜单、卡片、顶栏出现 8 种互不对齐的灰，层级关系模糊 |
| **同区不同底色** | `CompressView` 的配置条用 `--bg-elevated`，而 `CameraView` / `NcmView` 的配置条透出 `--bg-canvas` | 切换模块时，顶栏与下方配置区的明暗边界反复跳变 |
| **遗留双套 Token** | `modules/audio/styles/theme.scss` 仍残留 23 个旧版浅色变量（`--bg`、`--surface`、`--blue`），`_tokens.scss` 残留 13 个 `--color-*` 旧别名 | 改全局主题时牵一发动全身，容易漏改 |
| **业务文件硬编码** | `workbench.scss`（43 处）、`TimelineMatrix.vue`（32 处）、`PreflightModal`/`ProfileBand`/`ProgressPanel`/`StatusHeader`（共 30 处）、`GlobalConsoleBar`/`SettingsView`（11 处） | 颜色散落各处，暗色/浅色主题表现不一致 |
| **浅色模式多处断层** | `base.scss` 的 `.studio-btn--ghost:hover` 写死 `rgb(255 255 255 / 5.5%)`，`--accent`/`--danger` 按钮文字写死 `#a6caff`/`#ff949e`；`StatusHeader` 离线胶囊写死 `#ffb3ba`；`naiveLightThemeOverrides` 缺失 `Button`/`Input`/`Card`/`Message`/`Modal`/`Tooltip` 等 9 个组件覆写 | 切到浅色主题后，多个按钮悬停无反应、文字发白看不清、Naive UI 弹窗风格突变 |

### 1.2 组件重复与规范漂移

| 组件类型 | 当前分裂数量 | 具体差异 |
| --- | --- | --- |
| **按钮（Button）** | **4 套** | `base.scss` 的 `.studio-btn`、`CompressView.vue` 内 scoped 覆写的 `.studio-btn`（字号/底色/danger 悬停态均不同）、`audio` 的 `.btn`、以及 `SettingsView` 的 `.btn-compact` |
| **48px 模块顶栏** | **5 份复制** | `StatusHeader`、`WorkspaceHomeView`、`CameraView`、`CompressView`、`NcmView` 各自手写；水平留白 `20px`/`22px` 不统一，标题旁胶囊圆角 `99px`/`6px` 不统一 |
| **无痕图标按钮** | **4 种尺寸** | `24px`/`26px`/`28px`/`30px` 混用，圆角 `5px`/`6px` 混用，悬停边框有无不一 |
| **分段控制器** | **5 套实现** | `.segmented`（Camera/Ncm/Compress/TimelineMatrix 各自一份）、`.pref-segmented`（Settings）、`.seg-control`（Audio），高度 `24px`/`26px`/`28px` 不一 |
| **状态胶囊/标签** | **10+ 类名** | `state-pill`、`cam-status-pill`、`ncm-status-pill`、`fmt-pill`、`fmt-tag`、`dist-chip`、`spec-pill`、`state-badge`、`glog-mod`、`mlog-mod`，字号与圆角各自为政 |
| **空状态与拖拽区** | **4 套写法** | 各模块手写虚线框与拖拽蒙层，且 `NcmView` 拖拽蒙层写死暗色遮罩 |

---

## 二、视觉基线：五层海拔与双主题色彩系统

### 2.1 严格的五层表面海拔模型（Elevation System）

全站采用 **「一体化同底平面 + 三级上浮」** 体系（类似 Antigravity / Linear）：窗口顶栏、左侧边栏、主工作区、48px 模块顶栏与底部状态栏共享同一平滑底色，仅以 1px 极细分割线区分结构，视觉完全无割裂；卡片、控件与浮层再逐级抬升：

| 层级 | CSS Token | DreamX 品牌 · 暗黑（中性底板 + 渐变点睛） | 深邃黑白灰 · 暗黑 | DreamX 品牌 · 浅色 | 黑白灰 · 浅色 | 使用场景 |
| --- | --- | --- | --- | --- | --- | --- |
| **L0 一体化平面** | `--bg-chrome` / `--bg-canvas` | `#101116`（无大面积蓝底） | `#09090b`（更深曜石黑） | `#ffffff` | `#ffffff` | 顶栏、左侧边栏、底栏、48px 模块顶栏、主工作区与列表底板 |
| **L1 卡片容器层** | `--bg-elevated` | `#16181f` | `#101013` | `#f7f8fa` | `#f7f7f8` | 设置卡片、空状态大框、示例片段条、迷你试听条、日志抽屉 |
| **L2 控件/子项层** | `--bg-surface` | `#1d2029` | `#17171b` | `#eff1f5` | `#eeeef0` | 卡片子行、分段控件、次级按钮底色、图标容器、标签底色 |
| **L3 浮层** | `--bg-popover` | `#232732` | `#1e1e23` | `#ffffff` | `#ffffff` | 下拉菜单、Popover、Modal、Dialog、Toast、Tooltip |
| **图标与核心 CTA** | `--brand-icon-stroke` / `--cta-bg` | SVG 渐变 `#8b5cf6→#5b5bf0→#60a5fa` / 渐变 CTA | 纯中性银白 / `#f4f4f5`（黑字） | SVG 渐变 `#7c3aed→#4f46e5→#2563eb` / 渐变 CTA | 纯石墨黑 / `#18181b`（白字） | 大面积保持克制中性灰，仅图标、开关、进度条与唯一 CTA 呈现 DreamX 品牌渐变 |

**交互态表面（禁止写死 `rgb(255 255 255 / ...)`）**：

| Token | 暗黑工作室 | 极简浅色 | 用途 |
| --- | --- | --- | --- |
| `--bg-hover` | `rgb(255 255 255 / 5.5%)` | `rgb(15 23 42 / 4.5%)` | 列表行、Ghost 按钮、菜单项悬停 |
| `--bg-active` | `rgb(255 255 255 / 9.5%)` | `rgb(15 23 42 / 8%)` | 侧边栏选中项、分段控件激活项 |
| `--bg-input` | `rgb(255 255 255 / 4.5%)` | `#ffffff` | 输入框、Select 默认底色 |
| `--bg-input-hover` | `rgb(255 255 255 / 7%)` | `#fafbfc` | 输入框悬停 |
| `--bg-input-focus` | `rgb(255 255 255 / 8.5%)` | `#ffffff` | 输入框聚焦 |
| `--bg-backdrop` | `rgb(8 9 12 / 72%)` | `rgb(15 23 42 / 32%)` | 弹窗遮罩、全屏拖拽蒙层 |

> **关键层级纪律（解决“页面发糊/看不出分区”的问题）**：
> 1. **主画布（L0）** 上放 **模块顶栏（L2）** 与 **卡片（L2）**，彼此用 `1px solid var(--border-hairline)` 分隔；
> 2. **配置条（Ribbon）** 统一归属 **L0 画布层**（透明底 + 底部 `1px solid var(--border-hairline)`），这样 48px 顶栏（L2）永远清晰独立，不会和配置条粘连；
> 3. **卡片（L2）内部的子项/控件** 一律用 **L3（`--bg-surface`）** 或 **输入框（`--bg-input`）**，禁止出现“L2 里面套 L2”导致边界消失。

---

### 2.2 文字、描边与语义色规范

#### 文字层级（3 阶）
| Token | 暗黑工作室 | 极简浅色 | 使用场景 |
| --- | --- | --- | --- |
| `--text-primary` | `#f2f4f8` | `#141821` | 标题、正文、文件名、按钮主文字、输入值 |
| `--text-secondary` | `#9aa2b5` | `#4c566a` | 副标题、次级信息、默认图标按钮颜色 |
| `--text-muted` | `#666f82` | `#7b8498` | 表单 label、表头、时间戳、文件路径、占位提示 |

#### 描边层级（3 阶）
| Token | 暗黑工作室 | 极简浅色 | 使用场景 |
| --- | --- | --- | --- |
| `--border-hairline` | `rgb(255 255 255 / 6.5%)` | `rgb(15 23 42 / 7%)` | 区域分割线、表格行底线、顶栏/边栏边框 |
| `--border-subtle` | `rgb(255 255 255 / 11%)` | `rgb(15 23 42 / 13%)` | 按钮描边、输入框边框、卡片边框、悬停图标框 |
| `--border-strong` | `rgb(255 255 255 / 19%)` | `rgb(15 23 42 / 24%)` | 输入框悬停、虚线拖拽区、强调边框 |

#### 2 × 2 主题矩阵：明暗模式 × 配色方案（顶栏一键切换）

全站提供两维正交主题控制，均挂载于 `<html>` 根属性（`data-theme="dark | light"` 与 `data-palette="blue | mono"`），顶栏右侧提供一键切换按钮，并在「设置 → 通用偏好」同步持久化：

| 配色方案 | 定位 | 暗黑主题主色 / CTA | 浅色主题主色 / CTA | 视觉特征 |
| --- | --- | --- | --- | --- |
| **专业蓝（`blue` · 默认）** | 影视后期工作室默认态 | `--accent: #5e9eff`<br>`--cta-bg: #3b82f6`（白字 `#ffffff`） | `--accent: #2563eb`<br>`--cta-bg: #2563eb`（白字 `#ffffff`） | 单一克制品牌蓝，仅高亮最关键执行按钮、选中态与进度条 |
| **黑白灰极简（`mono`）** | 调色零色偏中性灰模式 | `--accent: #e5e7eb`<br>`--cta-bg: #f2f4f8`（黑字 `#0c0d10`） | `--accent: #18181b`<br>`--cta-bg: #18181b`（白字 `#ffffff`） | 全界面去除蓝调色偏，按钮/聚焦/进度条均采用纯中性黑白灰阶 |

#### 语义色（每组强制成套定义 `主色 / 柔底 / 描边 / 高对比字色`）
| 语义 | Token 族 | 暗色主色 | 浅色主色 | 适用场景 |
| --- | --- | --- | --- | --- |
| **主题强调** | `--accent` / `-hover` / `-soft` / `-border` / `-text` | 随 `blue`/`mono` 切换 | 随 `blue`/`mono` 切换 | 选中态、当前播放、进度条、聚焦环 |
| **最关键主按钮 CTA** | `--cta-bg` / `--cta-text` / `--cta-hover` | 随 `blue`/`mono` 切换 | 随 `blue`/`mono` 切换 | **每页至多 1 个**最关键执行动作（多版本导出 / 写入 Camera # / 开始压制 / 批量导出）；其他次级按钮一律保持中性克制 |
| **成功/完成** | `--tone-success` / `-soft` / `-border` | `#3ecf8e` | `#16a34a` | 已解锁、已写入、已就绪、FLAC 无损标签 |
| **警告/注意** | `--tone-warning` / `-soft` / `-border` | `#e5a93c` | `#c27803` | 未匹配、服务离线提示点、部分失败、跳过 |
| **危险/错误** | `--tone-danger` / `-soft` / `-border` | `#ef5b67` | `#dc2626` | 失败、冲突、移除/停止危险按钮、报错日志 |

#### 模块识别色 Token（取代散落在日志栏与设置页里的硬编码色）
全部收口至 `_tokens.scss`，并分别校准暗/浅双主题对比度：
- `--mod-deliver`（蓝：`--accent`）
- `--mod-audio`（绿：`--tone-success`）
- `--mod-convert`（青：暗 `#2dd4bf` / 浅 `#0f766e`）
- `--mod-camera`（琥珀：`--tone-warning`）
- `--mod-compress`（紫：暗 `#a78bfa` / 浅 `#7c3aed`）
- `--mod-system`（中性：`--text-secondary`）

---

## 三、间距、圆角、字号与布局标尺

| 维度 | 统一标准 | 备注 |
| --- | --- | --- |
| **页面水平留白** | **`20px`**（全站统一） | 顶栏、配置条、工具栏、列表滚动区全部对齐 `20px`（消除 `20px`/`22px` 错位） |
| **模块顶栏高度** | **`48px`** | 固定不换行，标题 `14px / 600` |
| **表头高度** | **`34px`** | `11px` `--text-muted`，吸顶 `background: var(--bg-canvas)` |
| **列表行高** | 紧凑型 **`38px`**（多版本矩阵） / 标准型 **`46px`**（机位、压制、音频转换、音频命名） | 禁止单页随意定 `44px`/`52px` |
| **圆角规范** | `4px`（微角标/计数）· `5px`（图标按钮/状态胶囊）· `6px`（按钮/输入框/Select/分段外框）· `10px`（设置卡片/拖拽大框）· `12px`（Modal/Dialog） | 标题旁状态胶囊统一 `6px` 圆角矩形，不再混用 `99px` 药丸 |
| **控件高度** | `24px`（分段内项）· `26px`（无痕图标按钮 / 紧凑按钮）· `30px`（标准按钮 / 输入框 / Small Select）· `32px`（主 CTA 按钮） | 同一行内控件底部/中线严格对齐 |
| **字体阶梯** | `11px`（标签/表头/时间戳）· `12px`（按钮/行正文/描述）· `13px`（导航/主要正文）· `14px`（模块标题/空状态主标题） | 所有数字、文件名、路径、正则统一 `.mono` + `tabular-nums` |

---

## 四、统一共享组件规范（`frontend/src/ui/`）

### 4.1 选型边界：Naive UI vs 自研 `Dx*` 原语

- **交给 Naive UI**（复杂交互/浮层逻辑，由统一 `palette.ts` 同步生成明暗两套完整 `naive-theme.ts`）：
  `NSelect`、`NSwitch`、`NCheckbox`、`NTooltip`、`NPopover`、`NDropdown`、`NModal`、`NMessage`、`NDialog`
- **沉淀为 DreamX 共享原语**（位于 `frontend/src/ui/`，替代各模块重复手写的样式与模板）：

| 组件 | 职责与统一规范 | 替代范围 |
| --- | --- | --- |
| **`DxModuleHeader.vue`** | 固定 48px 顶栏：左侧 `title` + 可选状态/说明胶囊插槽，右侧操作按钮槽，底部可选告警横幅槽 | 替代 `StatusHeader`、`WorkspaceHomeView`、`CameraView`、`CompressView`、`NcmView` 里的 5 份顶栏 |
| **`DxButton.vue`**（及全局 `.dx-btn`） | 5 种严格分级：<br>• `cta`：黑白高对比主动作（每页唯一）<br>• `subtle`：L3 描边次动作（添加文件、重新扫描）<br>• `ghost`：无痕文字按钮（清空、高级开关）<br>• `icon`：**26×26 无痕图标按钮**（`13px` 线框图标，透明底 → 悬停 L3+描边 → 激活 `accent-soft` / 危险 `danger-soft`）<br>• `danger`：危险动作（软红底 + 描边，悬停加深，双主题可读） | 替代 `base.scss` / `CompressView` / `workbench.scss` / `SettingsView` 里的 4 套按钮与 4 种图标按钮 |
| **`DxSegmented.vue`** | 全站唯一分段控制器：外框 `L2` + `hairline` 边框 + `2px` 内边距，激活项 `L3/active` + `text-primary`，支持 `count` 等宽角标 | 替代 Camera / Ncm / Compress / TimelineMatrix / Settings / Audio 的 5 套分段控件 |
| **`DxBadge.vue`** | 统一状态胶囊、格式标签与模块徽章：`variant="soft \| outline \| dot"`，`tone="neutral \| accent \| success \| warning \| danger"`，`size="xs \| sm"`，圆角统一 `5px` | 替代 10+ 种散落的状态 pill / format tag / chip |
| **`DxRibbon.vue`** | 统一配置条容器：`padding: 12px 20px`，`L0` 透明底 + `hairline` 底边，内置标准 `.dx-field`（label `11px` + `30px` 控件） | 替代 Camera / Ncm / Compress / Audio 的配置条 |
| **`DxEmptyDropzone.vue`** | 统一空状态与拖拽导入区（空态虚线卡片 + 全页拖拽蒙层，使用 `--bg-backdrop` 适配明暗主题） | 替代 Ncm / Compress / Audio 的空态与拖拽区 |
| **`DxAudioProgressBar.vue`** | 统一音频试听进度体验：行底 `2px` 进度线 + 按需弹出的 42px 底部可拖动进度条 | 同时服务「音频格式转换」与「音频批量命名」 |

---

## 五、单一色彩数据源架构（Single Source of Truth）

解决 `_tokens.scss` 与 `naive-theme.ts` 长期漂移的方法：

```text
frontend/src/styles/
├── _tokens.scss        # 唯一 CSS 变量真相源（暗黑 + 极简浅色，移除旧 --color-* 别名）
├── palette.ts          # 与 _tokens.scss 一一对应的 JS 常量表（Dark & Light）
├── naive-theme.ts      # 仅引用 palette.ts，完整覆盖 Dark & Light 全部 13 个 Naive UI 组件
└── base.scss           # 仅保留 reset、滚动条、焦点环、.mono、.dx-btn/.dx-input 基础类（零硬编码色）
```

> 删除 `frontend/src/modules/audio/styles/theme.scss` 与 `_tokens.scss`（旧残留），音频模块仅保留专属的语义片段色（`--seg-cat`/`--seg-desc`/`--seg-num`/`--seg-time`，且配齐双主题高对比度值）。

---

## 六、分阶段整改路线图

每次只改一个清晰边界，阶段结束即跑 `vitest` + `typecheck` + `build` + 暗/浅双主题浏览器截图验货，确保零功能回退：

| 阶段 | 整改目标 | 涉及文件 | 验收标准 |
| --- | --- | --- | --- |
| **Phase 1：色彩与主题底座收口** | 1. 建立 `palette.ts`，补齐 `naiveLightThemeOverrides` 全部组件<br>2. 净化 `_tokens.scss` 五层海拔与模块识别色 Token<br>3. 修复 `base.scss` 浅色主题按钮/禁用态断层<br>4. 清理 `audio/styles/theme.scss` 旧变量 | `styles/_tokens.scss`、`styles/palette.ts`、`styles/naive-theme.ts`、`styles/base.scss`、`modules/audio/styles/*` | 暗/浅双主题下所有按钮、输入框、弹窗、下拉菜单无发白、无隐形、无脏灰 |
| **Phase 2：建设 `src/ui/` 共享原语库** | 抽离并实现 `DxModuleHeader`、`DxButton`、`DxSegmented`、`DxBadge`、`DxRibbon`、`DxEmptyDropzone`、`DxAudioProgressBar` | `frontend/src/ui/*.vue` + 单元测试 | 所有原语均支持暗/浅双主题与中英双语，零硬编码色 |
| **Phase 3A：轻量模块先行迁移** | 迁移 `NcmView`、`CameraView`、`GlobalConsoleBar`、`SettingsView` 接入共享原语与新 Token | `NcmView.vue`、`CameraView.vue`、`GlobalConsoleBar.vue`、`SettingsView.vue` | 4 个页面顶栏、配置条、按钮、徽章、间距像素级对齐 |
| **Phase 3B：重型工作台迁移** | 迁移 `CompressView`、`Deliver`（`StatusHeader`/`ProfileBand`/`TimelineMatrix`/`PreflightModal`）与 `Audio`（`WorkspaceHomeView`/`workbench.scss`） | `CompressView.vue`、`modules/deliver/*`、`modules/audio/*` | 删掉重复 `.studio-btn`/`.segmented`/`.module-head` 拷贝，硬编码色清零 |
| **Phase 4：防劣化守卫** | 在 `stylelint` 或校验脚本中禁止业务模块新增未声明的 `#hex` / `rgba()`，并沉淀「新增模块检查清单」 | `frontend/stylelint` 配置 + `docs/DESIGN_SYSTEM.md` | 新模块代码接入时自动拦截违背设计系统的样式 |

---

## 七、新增模块准入清单（6 条红线）

以后再往 DreamX Toolbox 加任何新工具，必须满足：
1. **禁止硬编码色值**：业务 `.vue` / `.scss` 中不得出现 `#hex` 或 `rgb()`（特殊品牌/语义色必须先在 `_tokens.scss` 登记暗/浅双主题值）。
2. **必须复用 `DxModuleHeader`**：顶栏固定 48px，水平留白 20px，主操作按钮（CTA）每页最多 1 个。
3. **图标按钮统一使用 26×26 无痕按钮**：禁止自画带框实心小方盒。
4. **配置条统一 L0 透明底 + hairline 分隔线**：保持顶栏（L2）的清晰层次。
5. **状态/格式标签统一使用 `DxBadge`**：禁止另起炉灶写 `xxx-pill`。
6. **双主题与双语验收**：上线前必须在「暗黑工作室 + 极简浅色」和「中文 + EN」下各检查一遍。
