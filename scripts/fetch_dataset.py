#!/usr/bin/env python3
"""公开数据集获取脚本（离线环境只做降级，不联网、不用 mock 冒充数据集）。

取材优先级（也是 ``--help`` 的承诺）：

    公开数据集 Synthea Apache-2.0 优先 → 断网降级本地缓存并提示

本运行环境没有真实数据源也不联网，因此 ``fetch()`` 永远走降级分支：
在 ``data/cache/NOTICE.txt`` 写「当前为缓存副本，非最新快照」并返回来源标记。
**绝不把合成夹具或 mock 当成公开数据集交付**——缓存副本只用于让基准脚本
空转自检，不作为任何真实性声明。

用法::

    PYTHONPATH=src python3 scripts/fetch_dataset.py --help
    PYTHONPATH=src python3 scripts/fetch_dataset.py --out data/cache --offline
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[1]
_HERE = Path(__file__).resolve().parent
for _p in (ROOT / "src", _HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

#: 帮助文案（测试与 --help 共用，确保断网降级提示真实可见）
HELP_TEXT = (
    "取材优先级：公开数据集 Synthea Apache-2.0 优先 → 断网降级本地缓存并提示。"
    "本环境不联网：离线时写 data/cache/NOTICE.txt（当前为缓存副本，非最新快照），"
    "并返回来源标记；禁止用 mock 冒充数据集。"
)

NOTICE_TEXT = (
    "当前为缓存副本，非最新快照。\n"
    "来源策略：公开数据集 Synthea（Apache-2.0）优先；本环境无真实源且无网络，\n"
    "故使用本地缓存占位，仅用于基准脚本自检，不作为真实数据集。\n"
)


def _resolve(path: str | Path) -> Path:
    p = Path(path).expanduser()
    return p if p.is_absolute() else ROOT / p


def fetch(out: str | Path, offline: bool = False) -> Dict[str, Any]:
    """获取数据集；本环境无真实源，统一走离线降级。

    Args:
        out: 缓存输出目录（相对路径按项目根解析）。
        offline: 是否显式离线。即便为 False 也不联网，只在来源标记上区分。

    Returns:
        dict: ``source`` / ``offline`` / ``notice`` / ``dataset`` / ``note``。
              ``dataset`` 恒为 None（没有真实数据集，禁止 mock 冒充）。
    """
    out_dir = _resolve(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    notice_path = out_dir / "NOTICE.txt"
    notice_path.write_text(NOTICE_TEXT, encoding="utf-8")
    return {
        "source": "local_cache" if offline else "local_cache_offline_fallback",
        "offline": True,
        "notice": str(notice_path),
        "notice_text": NOTICE_TEXT,
        "dataset": None,
        "note": "当前为缓存副本，非最新快照；未使用 mock 充当数据集",
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=HELP_TEXT,
        epilog="示例：python scripts/fetch_dataset.py --out data/cache --offline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--out", default="data/cache", help="缓存输出目录（默认 data/cache）")
    parser.add_argument(
        "--offline", action="store_true", help="显式离线：来源标记记为 local_cache"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    result = fetch(args.out, offline=args.offline)
    print(f"来源：{result['source']}；提示文件：{result['notice']}")
    print(result["note"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
