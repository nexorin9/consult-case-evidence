"""``python3 -m consult_evidence`` 入口：桌面窗口 + 托盘常驻，无图形环境降级。

日常岗位不带终端：默认启动托盘 + 主窗口。带子命令时走同进程 CLI 运维通道
（doctor / index / replay / export 等），沿用「入口 group + 统一配置对象」模式。
检测不到图形会话时降级为 headless，stderr 显式提示原因与可用子命令，不静默失败。
"""

from __future__ import annotations

import os
import sys
from typing import List, Optional


def headless_fallback_reason() -> str:
    """返回无图形环境的降级原因；能起 GUI 时返回空串。"""
    # macOS / Windows 通常有图形会话；无 DISPLAY / WAYLAND 的 Linux 与 CI 为 headless。
    if sys.platform.startswith("linux"):
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            return (
                "未检测到图形会话（DISPLAY / WAYLAND_DISPLAY 均未设置），"
                "无法启动托盘与窗口；已降级为 headless。"
            )
    if os.environ.get("CONSULT_HEADLESS") == "1":
        return "显式设置 CONSULT_HEADLESS=1，已降级为 headless。"
    return ""


def launch_gui() -> int:
    """启动托盘 + 主窗口（PySide6）。返回退出码。"""
    try:
        from PySide6.QtWidgets import QApplication

        from .gui.app import App
    except ImportError as exc:  # pragma: no cover - 取决于环境是否装 Qt
        sys.stderr.write(f"无法启动桌面界面：缺少依赖 {exc}。可用子命令见 --help。\n")
        return 2
    app = QApplication(sys.argv)
    desktop = App()
    desktop.show_window()
    return app.exec()


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    # 有子命令（非选项参数）时走 CLI；--help / -h 也走 CLI 展示全部通道。
    cli_commands = {"doctor", "index", "replay", "export", "evidence", "topics", "gold"}
    if args and (args[0] in cli_commands or args[0] in ("-h", "--help", "help")):
        from .cli import main as cli_main

        return cli_main(args)

    reason = headless_fallback_reason()
    if reason:
        sys.stderr.write(reason + "\n")
        sys.stderr.write("可用子命令：doctor / index / replay / export / evidence / topics / gold\n")
        sys.stderr.write("示例：python -m consult_evidence doctor --json\n")
        from .cli import main as cli_main

        return cli_main(["--help"])
    return launch_gui()


if __name__ == "__main__":
    sys.exit(main())
