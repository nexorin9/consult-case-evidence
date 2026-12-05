"""夹具生成：规模、三源、冲突、确定性、脏数据覆盖、--help 契约。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from make_fixtures import (  # noqa: E402
    EMR_FIELDS,
    LIS_FIELDS,
    RIS_FIELDS,
    _RARE_CHARS,
    generate,
    write_fixture,
)


def test_generate_scale_and_three_sources() -> None:
    data = generate(200, 800, 42)
    manifest = data["manifest"]
    assert manifest["patients"] >= 200
    assert manifest["total_docs"] >= 800
    assert set(data["records"]) == {"EMR", "LIS", "RIS"}
    assert all(len(data["records"][src]) > 0 for src in ("EMR", "LIS", "RIS"))
    assert sum(manifest["counts"].values()) == manifest["total_docs"]
    assert manifest["conflicts"] > 0
    assert len(data["queries"]) >= 30
    assert all(q["target_doc_id"] for q in data["queries"])


def test_generate_deterministic_same_seed() -> None:
    a = generate(200, 800, 42)
    b = generate(200, 800, 42)
    assert a["manifest"]["sha256"] == b["manifest"]["sha256"]
    # 全量内容一致（不只是 sha）
    assert a == b
    # 不同种子必须不同
    c = generate(200, 800, 43)
    assert c["manifest"]["sha256"] != a["manifest"]["sha256"]


def test_dirty_and_special_content_covered() -> None:
    data = generate(200, 800, 42)
    all_records = [r for recs in data["records"].values() for r in recs]
    bodies = [r.get("body_text", "") for r in all_records]
    # 生僻字至少出现一次
    assert any(any(ch in body for ch in _RARE_CHARS) for body in bodies)
    # 超长字段（数千字）至少一条
    assert any(len(body) > 1000 for body in bodies)
    # 空值脏行：value/unit 为空的 LIS 行存在
    assert any(r.get("value") == "" and r.get("unit") == "" for r in data["records"]["LIS"])
    # 字段清单非空
    assert EMR_FIELDS and LIS_FIELDS and RIS_FIELDS


def test_write_fixture_writes_manifest_and_unicode_escapes(tmp_path: Path) -> None:
    data = generate(200, 800, 42)
    out = write_fixture(data, tmp_path / "fixtures")
    assert (out / "manifest.json").exists()
    for name in ("emr.jsonl", "lis.jsonl", "ris.jsonl", "conflicts.jsonl", "queries.jsonl"):
        assert (out / name).exists()
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["sha256"] == data["manifest"]["sha256"]
    assert manifest["conflicts"] == data["manifest"]["conflicts"]
    # ensure_ascii=True：落盘为 unicode 转义，不含中文原字节
    emr_text = (out / "emr.jsonl").read_text(encoding="utf-8")
    assert "\\u" in emr_text
    assert "主诉" not in emr_text  # 中文被转义，不直接出现


def test_cli_help_states_scale_and_fields() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "make_fixtures.py"), "--help"],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    help_text = proc.stdout + proc.stderr
    assert "--patients" in help_text and "200" in help_text
    assert "--docs" in help_text and "800" in help_text
    assert "--seed" in help_text and "42" in help_text
    for field in ("EMR:", "LIS:", "RIS:", "authored_at", "sampled_at", "reported_at"):
        assert field in help_text
    assert "生僻字" in help_text and "冲突" in help_text


def test_fetch_dataset_help_and_offline_degrade(tmp_path: Path) -> None:
    """公开数据集优先、断网降级提示；离线不联网、不用 mock 冒充数据集。"""
    from fetch_dataset import HELP_TEXT, fetch  # noqa: E402

    assert "Synthea" in HELP_TEXT and "Apache-2.0" in HELP_TEXT
    assert "断网降级本地缓存并提示" in HELP_TEXT
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "fetch_dataset.py"), "--help"],
        capture_output=True, text=True, cwd=ROOT,
    )
    assert "Synthea" in proc.stdout and "Apache-2.0" in proc.stdout

    result = fetch(tmp_path / "cache", offline=True)
    assert result["source"] == "local_cache"
    assert result["offline"] is True
    assert result["dataset"] is None  # 禁止 mock 充当数据集
    notice = Path(result["notice"])
    assert notice.exists()
    assert "当前为缓存副本，非最新快照" in notice.read_text(encoding="utf-8")
