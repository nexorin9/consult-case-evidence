"""冲突评测：报告落盘、召回率/误报率、判定行、重跑一致。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from eval_conflicts import RECALL_LIMIT, run  # noqa: E402


def test_conflict_eval_report_metrics_verdict_and_reproducible(tmp_path: Path) -> None:
    out = tmp_path / "conflict.md"
    result = run(out)
    assert out.exists()
    text = out.read_text(encoding="utf-8")
    assert "召回率" in text and "recall" in text
    assert "误报率" in text and "false-positive" in text
    assert "判定：" in text and ("通过" in text or "未通过" in text)
    assert "sha256" in text and "seed" in text
    assert result["recall"] >= RECALL_LIMIT
    assert result["fp_rate"] <= 0.05
    assert result["verdict"] == "通过"
    # 重跑逐字节一致
    first = text
    run(out)
    assert out.read_text(encoding="utf-8") == first


def test_conflict_eval_detects_all_injected_kinds() -> None:
    """评测本身应覆盖两类注入冲突且都有正样本。"""
    from make_fixtures import generate  # noqa: E402
    data = generate(200, 800, 42)
    kinds = {c["expect_kind"] for c in data["conflicts"]}
    assert "unit_mismatch" in kinds
    assert "narrated_vs_sampled" in kinds
    assert "none" in kinds  # 干净对照集
