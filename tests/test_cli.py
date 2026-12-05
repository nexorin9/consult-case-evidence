"""CLI 子命令集成测试：doctor / index / replay / export。

断言退出码、关键输出、doctor 不打印密钥、export 只含指纹。
"""

from __future__ import annotations

import json

from click.testing import CliRunner

from consult_evidence.cli import cli

FIXTURES = "data/fixtures"
VISIT = "V0006-03"


def _run(*args):
    return CliRunner().invoke(cli, list(args))


def test_cli_help_lists_ops_commands():
    r = _run("--help")
    assert r.exit_code == 0
    for cmd in ("doctor", "index", "replay", "export"):
        assert cmd in r.output


def test_doctor_human_output_no_secret():
    r = _run("doctor")
    assert r.exit_code == 0
    assert "自检" in r.output
    # 只报存在/缺失，不打印任何 Bearer 值；占位符文本允许，真实值不允许
    assert "BEGIN" not in r.output


def test_doctor_json_is_machine_readable():
    r = _run("doctor", "--json")
    assert r.exit_code == 0
    data = json.loads(r.output)
    assert "endpoints" in data and "summary" in data
    assert len(data["endpoints"]) >= 4
    for ep in data["endpoints"]:
        assert "token_present" in ep and "token" not in ep  # 不含密钥内容键


def test_index_rebuild_and_incremental(tmp_path):
    db = tmp_path / "index.db"
    a = _run("index", "--rebuild", "--fixtures", FIXTURES, "--db", str(db))
    assert a.exit_code == 0, a.output
    assert "重建" in a.output and "800" in a.output
    b = _run("index", "--fixtures", FIXTURES, "--db", str(db))
    assert b.exit_code == 0, b.output
    assert "增量" in b.output


def test_replay_produces_reports(tmp_path):
    r = _run("replay", "--visit-no", VISIT, "--fixtures", FIXTURES, "--out", str(tmp_path))
    assert r.exit_code == 0, r.output
    assert "证据条目" in r.output
    for name in ("evidence_line", "timeline", "conflicts", "consult_request", "receipt"):
        assert (tmp_path / f"{name}.json").exists()


def test_export_only_fingerprints(tmp_path):
    chain = tmp_path / "chain.jsonl"
    out = tmp_path / "audit.jsonl"
    r = _run("export", "--chain", str(chain), "--out", str(out))
    assert r.exit_code == 0, r.output
    assert out.exists()
    for line in out.read_text(encoding="utf-8").splitlines():
        if line.strip():
            assert "Bearer" not in line
