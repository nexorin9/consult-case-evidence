"""测试全局夹具：保证确定性合成数据可用，不依赖发布态的运行时目录。

``data/fixtures/`` 被 .gitignore 排除、发布前清理会删除；因此测试不能假定它
已存在。本 conftest 在会话开始时检查，缺失就调用同一个确定性生成器造一份
（同 seed 两次 sha256 一致），保证「从干净环境 python -m pytest 通过」。
夹具只是测试数据层，**不是最终对接方式**。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
FIXTURES = ROOT / "data" / "fixtures"


def _ensure_fixtures() -> None:
    if (FIXTURES / "manifest.json").exists():
        return
    sys.path.insert(0, str(SCRIPTS))
    try:
        from make_fixtures import generate, write_fixture

        data = generate(200, 800, 42)
        write_fixture(data, FIXTURES)
    finally:
        sys.path.pop(0)


@pytest.fixture(scope="session", autouse=True)
def _fixtures_once():
    """会话级一次性：确保 data/fixtures 存在（clean 环境也能跑）。"""
    _ensure_fixtures()
    yield
