#!/usr/bin/env python3
"""冲突检测评测：用真实 merge.conflicts.detect_conflicts 跑注入冲突集。

指标：
- 召回率 recall：注入的每类冲突（unit_mismatch / narrated_vs_sampled）
  是否被 detect_conflicts 检出对应 kind；阈值 ≥ 0.9。
- 误报率 false-positive rate：干净对照集（expect_kind='none'）上
  被误检出冲突的比例，越低越好。

判定行：召回率≥0.9 且误报率≤0.05 记「通过」，否则「未通过」。
报告无时间戳/随机耗时，同参重跑逐字节一致。

用法::

    PYTHONPATH=src python3 scripts/eval_conflicts.py
    PYTHONPATH=src python3 scripts/eval_conflicts.py --out reports/conflict_eval.md
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
_HERE = Path(__file__).resolve().parent
for _p in (ROOT / "src", _HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from consult_evidence.merge.conflicts import detect_conflicts  # noqa: E402
from make_fixtures import case_to_sources, generate  # noqa: E402

DEFAULT_PATIENTS = 200
DEFAULT_DOCS = 800
DEFAULT_SEED = 42
RECALL_LIMIT = 0.9
FP_LIMIT = 0.05


def _resolve_out(out: str | Path) -> Path:
    p = Path(out).expanduser()
    if not p.is_absolute():
        p = ROOT / p
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _evaluate(cases: List[Dict[str, Any]]) -> Dict[str, Any]:
    """逐用例送进 detect_conflicts，统计召回与误报明细。"""
    positives = [c for c in cases if c["expect_kind"] != "none"]
    clean = [c for c in cases if c["expect_kind"] == "none"]

    tp = 0
    misses: List[str] = []
    for case in positives:
        detected = detect_conflicts(case["values"], case_to_sources(case))
        kinds = {c.kind for c in detected}
        if case["expect_kind"] in kinds:
            tp += 1
        else:
            misses.append(f"{case['case_id']}(期望 {case['expect_kind']}，实得 {sorted(kinds) or '无'})")

    fp = 0
    for case in clean:
        detected = detect_conflicts(case["values"], case_to_sources(case))
        if detected:
            fp += 1

    recall = tp / max(1, len(positives))
    fp_rate = fp / max(1, len(clean))
    return {
        "positives": len(positives),
        "clean": len(clean),
        "tp": tp,
        "fp": fp,
        "recall": recall,
        "fp_rate": fp_rate,
        "misses": misses,
        "by_kind": {
            kind: sum(1 for c in positives if c["expect_kind"] == kind)
            for kind in sorted({c["expect_kind"] for c in positives})
        },
    }


def run(out: str | Path = "reports/conflict_eval.md") -> Dict[str, Any]:
    """执行冲突评测并在 ``out`` 落盘 Markdown 报告，返回结果字典。"""
    data = generate(DEFAULT_PATIENTS, DEFAULT_DOCS, DEFAULT_SEED)
    manifest = data["manifest"]
    stats = _evaluate(data["conflicts"])

    passed = stats["recall"] >= RECALL_LIMIT and stats["fp_rate"] <= FP_LIMIT
    verdict = "通过" if passed else "未通过"

    kind_lines = "\n".join(
        f"| {kind} | {count} |" for kind, count in stats["by_kind"].items()
    )
    lines = [
        "# 冲突检测评测报告",
        "",
        "## 数据集",
        "",
        f"- 种子 seed：`{manifest['seed']}`",
        f"- 注入冲突用例数：`{manifest['conflicts']}`",
        f"- 数据集 sha256：`{manifest['sha256']}`",
        "",
        "## 检出分布（注入）",
        "",
        "| 冲突类型 | 用例数 |",
        "| --- | --- |",
        f"{kind_lines}",
        "",
        "## 指标",
        "",
        f"- 召回率 recall：{stats['recall']:.4f}（{stats['tp']}/{stats['positives']}，阈值 ≥ {RECALL_LIMIT:.1f}）",
        f"- 误报率 false-positive rate：{stats['fp_rate']:.4f}（{stats['fp']}/{stats['clean']}，阈值 ≤ {FP_LIMIT:.2f}）",
        "",
        "## 判定",
        "",
        f"- 判定：{verdict}",
        f"- 说明：召回率≥{RECALL_LIMIT:.1f} 且误报率≤{FP_LIMIT:.2f} 记「通过」。",
        "",
        "## 复现",
        "",
        "同参重跑内容逐字节一致；评测完全由确定性夹具与 detect_conflicts 决定。",
        "",
    ]
    out_path = _resolve_out(out)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return {
        "out": str(out_path),
        "recall": stats["recall"],
        "fp_rate": stats["fp_rate"],
        "tp": stats["tp"],
        "positives": stats["positives"],
        "fp": stats["fp"],
        "clean": stats["clean"],
        "verdict": verdict,
        "content": "\n".join(lines),
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="冲突检测评测：召回率与误报率。")
    parser.add_argument("--out", default="reports/conflict_eval.md", help="报告输出路径")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    result = run(args.out)
    print(
        f"冲突评测报告：{result['out']}；召回率 {result['recall']:.4f}、"
        f"误报率 {result['fp_rate']:.4f}；{result['verdict']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
