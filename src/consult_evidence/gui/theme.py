"""院内会诊取证工作台的视觉令牌（单一来源）。

设计基调：院内工位软件——深色底、列表为主、选中态明确、字号 13-15px、
中高留白。所有颜色只在本文件与 ``theme.qss`` 以十六进制出现，其余 GUI
模块一律通过语义令牌名或 :func:`style_key` 取用，禁止散写色值。

参考对应：
- 暗色语义色取自 ``uis/qdarkstyle/qdarkstyle/colorsystem.py`` 的 Gray/Blue 色阶；
- 状态四色与焦点环取自 ``uis/demo/baseline-reference.html`` 的 dark 令牌块；
- 间距栅格、圆角、时长阶与该基线的 --space/--radius/--dur 一一对应。
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Tuple

# ---- 语义色板 -------------------------------------------------------------
# 深色底 + 低饱和强调色；强调色只用于主按钮、选中态、关键数据。
BG = "#14181B"                 # 主背景
PANEL = "#1B2024"              # 卡片 / 面板
PANEL_ALT = "#20262B"          # 次级面板 / 斑马纹
LINE = "#2A3136"               # hairline 描边
TEXT_PRIMARY = "#E8ECEE"       # 正文
TEXT_SECONDARY = "#9AA5AD"     # 次要文字
TEXT_MUTED = "#6B767E"         # 占位 / 时间戳
ACCENT = "#2DD4BF"             # 主色（选中态、主按钮）
ACCENT_INK = "#08312D"         # 主色上的前景
ACCENT_SOFT = "#12312E"        # 选中态底
RING = "#5EEAD4"               # 焦点环，比主色亮一档

CONFLICT = "#FEC84B"           # 冲突 / 待人工
CONFLICT_SOFT = "#3A2A0B"
DANGER = "#FDA29B"             # 错误 / 违规
DANGER_SOFT = "#3B1512"
SUCCESS = "#75E0A7"            # 通过 / 已确认
SUCCESS_SOFT = "#0E2E20"
WARNING = "#FEC84B"            # 告警
WARNING_SOFT = "#3A2A0B"
INFO = "#84CAFF"               # 提示 / 降级说明
INFO_SOFT = "#0C2542"

PALETTE: Dict[str, str] = {
    "bg": BG,
    "panel": PANEL,
    "panel_alt": PANEL_ALT,
    "line": LINE,
    "text_primary": TEXT_PRIMARY,
    "text_secondary": TEXT_SECONDARY,
    "text_muted": TEXT_MUTED,
    "accent": ACCENT,
    "accent_ink": ACCENT_INK,
    "accent_soft": ACCENT_SOFT,
    "ring": RING,
    "conflict": CONFLICT,
    "conflict_soft": CONFLICT_SOFT,
    "danger": DANGER,
    "danger_soft": DANGER_SOFT,
    "success": SUCCESS,
    "success_soft": SUCCESS_SOFT,
    "warning": WARNING,
    "warning_soft": WARNING_SOFT,
    "info": INFO,
    "info_soft": INFO_SOFT,
}

# ---- 尺寸令牌 -------------------------------------------------------------
GRID = 8                        # 8px 间距栅格基元
SPACING: Dict[str, int] = {
    "xs": 8,                    # 半档仍取整栅格，避免半像素
    "sm": 16,
    "md": 24,
    "lg": 32,
    "xl": 48,
}
HALF_UNIT = GRID // 2           # 4px，仅用于图标与文字间的微调

FONT_SIZES: Dict[str, int] = {
    "xs": 12,                   # 元信息 / 时间戳
    "sm": 13,                   # 列表正文（默认）
    "base": 15,                 # 标题 / 结论区
}
FONT_SANS = (
    '"PingFang SC", "HarmonyOS Sans SC", "Source Han Sans SC", '
    '"Microsoft YaHei", system-ui, sans-serif'
)
FONT_MONO = 'ui-monospace, "SF Mono", Menlo, Consolas, monospace'

RADIUS: Dict[str, int] = {"sm": 4, "md": 6, "lg": 10}
DURATION_MS: Dict[str, int] = {
    "instant": 120,
    "fast": 180,
    "normal": 240,
    "slow": 320,
}

# ---- 四态与状态标记 -------------------------------------------------------
STATES = ("normal", "hover", "active", "disabled", "loading")
# 状态标记纪律：颜色 + 几何图标 + 文字三件齐全，绝不使用 emoji。
# 几何符号取自 Unicode Geometric Shapes（U+25A0-25FF），不在 emoji 区段。
STATUS_MARKERS: Dict[str, Tuple[str, str]] = {
    "danger": ("■", "danger"),
    "conflict": ("▲", "conflict"),
    "warning": ("▲", "warning"),
    "success": ("●", "success"),
    "info": ("◆", "info"),
    "neutral": ("○", "text_muted"),
}


def style_key(widget: str, state: str, variant: str = "") -> str:
    """返回控件在某一状态下的规范样式键。

    ``style_key("QPushButton", "disabled")`` -> ``"QPushButton--disabled"``；
    带变体时追加一段，如 ``"QPushButton--loading--primary"``。该键同时作为
    Qt 属性 ``uiState`` 的取值，供 theme.qss 的属性选择器命中。
    """
    if state not in STATES:
        raise ValueError(f"未知控件状态：{state}；可选 {STATES}")
    parts = [widget, state]
    if variant:
        parts.append(variant)
    return "--".join(parts)


def color(token: str) -> str:
    """按语义令牌名取十六进制色值；未知令牌直接抛错，避免静默回退到裸色。"""
    try:
        return PALETTE[token]
    except KeyError as exc:
        raise KeyError(f"未知颜色令牌：{token}") from exc


STYLESHEET_PATH = Path(__file__).with_name("theme.qss")


def load_qss() -> str:
    """读取 theme.qss 文本；文件缺失时给出可读错误而非静默使用默认样式。"""
    if not STYLESHEET_PATH.exists():
        raise FileNotFoundError(f"缺少样式表：{STYLESHEET_PATH}")
    return STYLESHEET_PATH.read_text(encoding="utf-8")
