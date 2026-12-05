"""主干最窄端到端切片回归：读取真实形态输入 → 判定 → 可打开产物。

制度依据层（pipeline.py）的患者记录层加深由 test_e2e.py 覆盖；本文件守住
补建轮竖切（任务 1-3）不回归。
"""

from __future__ import annotations

import json

from consult_evidence.config import find_domain_root
from consult_evidence.pipeline import run_evidence_line, write_outputs


def _run(tmp_path):
    topic_id = "consult_time_limit"
    payload = run_evidence_line(topic_id, domain_root=find_domain_root())
    json_path, md_path = write_outputs(payload, tmp_path)
    return payload, json_path, md_path


def test_evidence_line_vertical_slice(tmp_path):
    payload, json_path, md_path = _run(tmp_path)
    assert json_path.exists() and md_path.exists()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data, "竖切产物非空"
    assert "verdict" in json_path.read_text(encoding="utf-8").lower() or "evidence" in json_path.read_text(encoding="utf-8").lower()


def test_payload_has_anchor_fields(tmp_path):
    """竖切产物每条都带可回查锚点（文号 / 原文片段 / quote_hash）。"""
    _, json_path, _ = _run(tmp_path)
    blob = json_path.read_text(encoding="utf-8")
    assert "quote_hash" in blob, "证据条目应带 quote_hash 指纹"
    assert "offset" in blob or "start" in blob, "应带字符 offset 区间"
