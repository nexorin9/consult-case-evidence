"""基准脚本：报告落盘、两路数字、判定行、阈值、重跑一致。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from benchmark_recall import run as run_recall  # noqa: E402
from benchmark_scale import (  # noqa: E402
    HIT_RATE_LIMIT,
    P95_LIMIT_MS,
    run as run_scale,
)


def test_recall_report_has_two_routes_verdict_and_reproducible(tmp_path: Path) -> None:
    out = tmp_path / "recall.md"
    result = run_recall(out)
    assert out.exists()
    text = out.read_text(encoding="utf-8")
    assert "纯 BM25" in text and "混合" in text
    assert "命中率" in text and "MRR" in text
    # 两路各自的数字行
    assert "纯 BM25（基线）" in text
    assert "混合（RRF 双深度融合）" in text
    assert "判定：" in text and ("混合≥基线" in text or "混合<基线" in text)
    assert "sha256" in text and "seed" in text
    assert result["queries"] >= 30
    assert result["verdict"] in ("混合≥基线", "混合<基线")
    # 重跑逐字节一致
    first = text
    run_recall(out)
    assert out.read_text(encoding="utf-8") == first


def test_scale_report_has_latency_hit_rate_thresholds_and_reproducible(tmp_path: Path) -> None:
    out = tmp_path / "scale.md"
    result = run_scale(out)
    assert out.exists()
    text = out.read_text(encoding="utf-8")
    assert "P50" in text and "P95" in text
    assert "命中率" in text and "阈值" in text
    assert "判定：" in text and ("达标" in text or "未达标" in text)
    assert "全量" in text and "增量" in text
    assert "sha256" in text and "seed" in text
    assert result["queries"] >= 50
    assert result["hit_rate"] >= HIT_RATE_LIMIT
    assert result["p95_ms"] <= P95_LIMIT_MS
    assert result["verdict"] == "达标"
    first = text
    run_scale(out)
    assert out.read_text(encoding="utf-8") == first
