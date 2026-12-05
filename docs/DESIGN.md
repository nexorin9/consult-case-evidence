# 设计系统摘要：会诊证据取证工作台

> 本文件记录 H 组 GUI 的令牌、四态、两档断点与参考库对应关系。唯一色值来源为
> `src/consult_evidence/gui/theme.py`（语义令牌）与 `src/consult_evidence/gui/theme.qss`
> （Qt 样式表）。其余 `gui/*.py` 一律通过令牌名取色，禁止裸色值。

## 1. 设计基调

院内工位软件：深色底、列表为主、选中态明确、字号 13-15px、中高留白。
不是 SaaS 后台，也不是网页 dashboard；所有界面元素服务于「快速核对证据并
回查原文」这一件事。

## 2. 令牌表

### 2.1 语义色（深色主题）

| 令牌 | 色值 | 用途 |
|---|---|---|
| `BG` | `#14181B` | 主背景、列表底 |
| `PANEL` | `#1B2024` | 卡片 / 面板 / 状态条 |
| `PANEL_ALT` | `#20262B` | 次级面板、hover 底 |
| `LINE` | `#2A3136` | hairline 描边、表格网格 |
| `TEXT_PRIMARY` | `#E8ECEE` | 正文、结论区 |
| `TEXT_SECONDARY` | `#9AA5AD` | 次要文字、表头 |
| `TEXT_MUTED` | `#6B767E` | 占位、时间戳、禁用文字 |
| `ACCENT` | `#2DD4BF` | 选中态、主按钮、关键数据 |
| `ACCENT_INK` | `#08312D` | 主色上的前景 |
| `ACCENT_SOFT` | `#12312E` | 选中底 / 原文高亮底 |
| `RING` | `#5EEAD4` | 焦点环（比主色亮一档） |
| `CONFLICT` | `#FEC84B` | 冲突条目边框与标签 |
| `DANGER` | `#FDA29B` | 错误 / 未定位 |
| `SUCCESS` | `#75E0A7` | 通过 / 已确认 |
| `WARNING` | `#FEC84B` | 待人工 / 留白 |
| `INFO` | `#84CAFF` | 降级提示 / 工具段 |

状态标记纪律：**颜色 + 几何符号 + 文字**三件齐全，绝不用 emoji。
几何符号取自 Unicode Geometric Shapes（U+25A0-25FF）：`■` 危险、`▲` 冲突/告警、
`●` 通过、`◆` 提示、`○` 中性。

### 2.2 尺寸与动效

| 令牌组 | 取值 |
|---|---|
| `GRID` / `SPACING` | 8px 基元；xs=8、sm=16、md=24、lg=32、xl=48；`HALF_UNIT=4` |
| `FONT_SIZES` | xs=12、sm=13（列表默认）、base=15（标题/结论） |
| `RADIUS` | sm=4、md=6、lg=10 |
| `DURATION_MS` | instant=120、fast=180、normal=240、slow=320 |
| `FONT_SANS` | PingFang SC / HarmonyOS Sans SC / Source Han Sans SC / Microsoft YaHei |
| `FONT_MONO` | ui-monospace / SF Mono / Menlo / Consolas（编码、数字、原文块） |

数字列（时间、编码、计数）使用等宽字体对齐，即 `tabular-nums` 语义；
theme.qss 以注释块写明 Web 侧 `font-variant-numeric: tabular-nums` 与 Qt 侧
等宽字体 + 右对齐的对应关系。

## 3. 四态

`theme.STATES = ("normal", "hover", "active", "disabled", "loading")`。

| 态 | 视觉 | 行为 |
|---|---|---|
| normal | 次级面板底 + hairline 边框 | 可点击 |
| hover | 底色提到 `PANEL_ALT`，边框提亮 | 可点击 |
| active | 选中底 `ACCENT_SOFT` + 主色边框 | 按下反馈 |
| disabled | 文字降为 `TEXT_MUTED`，边框回 `LINE` | 不可点击，tooltip/QLabel 给出原因 |
| loading | 主色底 + 主色文字「处理中…」 | 禁用点击，防重复提交 |

`StateButton.style_key_for(state)` 经 `theme.style_key("QPushButton", state, variant)`
返回规范键（如 `QPushButton--loading--primary`），同时作为 Qt 属性 `uiState`
供 theme.qss 属性选择器命中。提交按钮 `GateButton` 在置灰时同时更新 tooltip
与一个界面可见的 `reason_label`，把「为什么不能提交」说清楚。

降低动效：`prefers-reduced-motion` 在 theme.qss 的注释块中给出 Web 侧写法与
Qt 侧降级策略（时长取 120ms 下限、不创建 QPropertyAnimation，仅保留颜色/
透明度瞬时切换）。本 QSS 自身不声明动画，天然满足降级要求。

## 4. 两档断点

`RESPONSIVE_BREAKPOINT = 1024`。

| 宽度 | 布局 | 行为 |
|---|---|---|
| ≥1024（1280 基准） | 三栏：证据线列表 / 时间轴 / 引用面板 | 引用面板常驻第三列 |
| <1024（768 基准） | 两栏：证据线 / 时间轴 | 引用面板从布局摘出，选中条目时作为覆盖层浮于右下 |

`MainWindow.apply_layout(width)` 切换两档；测试在离屏环境下对可见列做几何
非重叠断言：宽档三列两两不相交，窄档两列不相交且引用面板处于覆盖层状态。

## 5. 与 uis 参考库的对应

| 参考 | 取用点 | 本项目落点 |
|---|---|---|
| `uis/qdarkstyle/qdarkstyle/colorsystem.py` | Gray/Blue 暗色阶（19232D / 293544 / 057DCE 等） | `theme.py` 的 BG/PANEL/LINE/ACCENT 系列由该色阶派生并降饱和 |
| `uis/qdarkstyle/qdarkstyle/palette.py` | 背景/文字/强调分层、BORDER_SELECTION 选中边框 | `theme.qss` 的 `QListWidget::item:selected` 主色左边框 |
| `uis/demo/baseline-reference.html` | 深色令牌块、四态按钮、chip 状态标记、空/错/加载态、focus 环、reduced-motion | `theme.qss` 全部规则；`states.py` 三态与 Toast；`widgets.StatusTag` |
| `uis/pyqt-fluent-widgets/examples/` | 输入/按钮/列表控件的排布与间距节奏 | `widgets.py` 的 `LineEditField`/`ListItemWidget`、各面板 8px 栅格 |

## 6. 体检

```bash
python3 cf_ui_ref.py --audit .
```

要求 0 error：令牌文件存在、裸色值 0、emoji 0、焦点规则存在、降低动效块存在、
Qt 项目有足量 theme.qss、表格数值列有 tabular-nums 说明。截图类 warn 由编排层
统一处理。
