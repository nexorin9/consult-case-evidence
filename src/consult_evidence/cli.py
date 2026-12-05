"""命令行入口：入口 group + 统一配置对象。

子命令：

- ``evidence``：制度要件 → 依据判定 → 落证据线产物（本轮主干）；
- ``topics``  ：列出制度要件清单与各自的官方出处；
- ``gold``    ：把金标准夹具逐例对拍，回显通过 / 失败；
- ``doctor``  ：自检——缺配置、缺语料、缺依赖分别给可执行的修复提示。

凭据一律从环境变量读，``doctor`` 只报告「存在 / 缺失」，不打印密钥内容。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import click

import json as _json
from pathlib import Path as _Path

from .config import Config, ConfigError, load_config
from .ingest.corpus import load_corpus
from .pipeline import DEFAULT_OUT_DIR, DEFAULT_TOP_K, run_evidence_line, summarize, write_outputs
from .rules.topics import TOPICS
from .observability.logging import RunLogger as _RunLogger

CONFIG_HINTS = {
    "EMR_BASE_URL": "在 .env 里写 EMR_BASE_URL=<院内病历系统地址>（或 export 后再运行）",
    "EMR_API_TOKEN": "在 .env 里写 EMR_API_TOKEN=<院内只读凭据>；本产品只读，不写库",
    "LIS_BASE_URL": "在 .env 里写 LIS_BASE_URL=<院内检验系统地址>",
    "LIS_API_TOKEN": "在 .env 里写 LIS_API_TOKEN=<院内只读凭据>",
    "RIS_BASE_URL": "在 .env 里写 RIS_BASE_URL=<院内影像系统地址>",
    "RIS_API_TOKEN": "在 .env 里写 RIS_API_TOKEN=<院内只读凭据>",
    "CONSULT_BASE_URL": "在 .env 里写 CONSULT_BASE_URL=<院内会诊系统地址>",
    "CONSULT_API_TOKEN": "在 .env 里写 CONSULT_API_TOKEN=<院内写入凭据>；写回带幂等键",
    "MODEL_BASE_URL": "在 .env 里写 MODEL_BASE_URL=<院内自建推理服务地址>；不配则降级为纯检索",
    "MODEL_API_KEY": "在 .env 里写 MODEL_API_KEY=<模型端点凭据>",
    "MODEL_NAME": "在 .env 里写 MODEL_NAME=<模型名称>",
    "DOMAIN_ROOT": "用 DOMAIN_ROOT=/path/to/domain 指定含 corpus/ 的目录，或在仓库根目录下运行",
}


def _parse_filters(raw: List[str]) -> Dict[str, str]:
    filters: Dict[str, str] = {}
    for item in raw:
        if "=" not in item:
            raise click.BadParameter(f"--filter 需要 key=value 形式，收到 {item!r}")
        key, value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise click.BadParameter(f"--filter 的键不能为空：{item!r}")
        filters[key] = value.strip()
    return filters


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.option("--domain-root", default=None, help="含 corpus/ 的 domain 目录（默认自动向上寻找）")
@click.pass_context
def cli(ctx: click.Context, domain_root: Optional[str]) -> None:
    """会诊病例证据检索系统 · 命令行通道。"""
    ctx.ensure_object(dict)
    ctx.obj["config"] = load_config(domain_root)


@cli.command()
@click.option("--topic", "-t", required=True, help="制度要件 id（见 topics 子命令）")
@click.option("--query", "-q", default=None, help="检索词；不填则用要件自带候选词")
@click.option("--filter", "-f", "filters", multiple=True, help="结构化过滤 key=value，可重复")
@click.option("--top-k", default=DEFAULT_TOP_K, show_default=True, help="召回条数")
@click.option("--out", default=DEFAULT_OUT_DIR, show_default=True, help="产物目录")
@click.option("--quiet", "-q2", is_flag=True, help="只落产物，不打印回显")
@click.pass_context
def evidence(
    ctx: click.Context,
    topic: str,
    query: Optional[str],
    filters: Tuple[str, ...],
    top_k: int,
    out: str,
    quiet: bool,
) -> None:
    """跑一次依据判定，把证据线落成 JSON + Markdown。"""
    config: Config = ctx.obj["config"]
    try:
        parsed_filters = _parse_filters(list(filters))
        domain_root = config.require_domain_root()
        payload = run_evidence_line(
            topic,
            query=query,
            filters=parsed_filters,
            top_k=top_k,
            domain_root=domain_root,
        )
        json_path, md_path = write_outputs(payload, Path(out))
    except KeyError as exc:
        raise click.ClickException(str(exc).strip("'")) from exc
    except ConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    if not quiet:
        for line in summarize(payload):
            click.echo(line)
    click.echo(f"产物：{json_path}")
    click.echo(f"产物：{md_path}")


@cli.command()
@click.pass_context
def topics(ctx: click.Context) -> None:
    """列出制度要件清单与官方出处。"""
    for topic in TOPICS:
        click.echo(f"{topic.id:32s} {topic.name}｜{topic.citation}")


@cli.command()
@click.option("--gold", default="fixtures/gold/gold_cases.jsonl", show_default=True, help="金标准夹具路径")
@click.option("--verbose", "-v", is_flag=True, help="逐例回显")
@click.pass_context
def gold(ctx: click.Context, gold: str, verbose: bool) -> None:
    """把金标准夹具逐例对拍，回显通过 / 失败。"""
    from .evaluation import evaluate_gold

    config: Config = ctx.obj["config"]
    gold_path = Path(gold)
    if not gold_path.exists():
        raise click.ClickException(
            f"找不到金标准夹具 {gold_path}；修法：在项目目录下运行，或用 --gold 指定路径"
        )
    try:
        domain_root = config.require_domain_root()
        result = evaluate_gold(gold_path, domain_root=domain_root)
    except ConfigError as exc:
        raise click.ClickException(str(exc)) from exc

    for line in result.render(verbose=verbose):
        click.echo(line)
    if result.failed:
        raise click.ClickException(f"金标准对拍未通过：{result.failed} 例不符")


@cli.command()
@click.option("--strict", is_flag=True, help="端点 / 模型配置缺失时也返回非零退出码")
@click.option("--json", "as_json", is_flag=True, help="机器可读输出：端点状态 + 层级化运行摘要")
@click.pass_context
def doctor(ctx: click.Context, strict: bool, as_json: bool) -> None:
    """自检：语料、配置、依赖，逐项给修复提示。"""
    config: Config = ctx.obj["config"]
    problems: List[str] = []
    if as_json:
        logger = _RunLogger(who=config.operator_id or "system")
        logger.log("retrieval", result_count=0, routes={"lexical": 0}, warnings=[], elapsed_ms=0)
        report = {
            "endpoints": [
                {
                    "name": ep.name,
                    "base_url_var": ep.base_url_var,
                    "base_url_present": ep.base_url_present,
                    "token_var": ep.token_var,
                    "token_present": ep.token_present,
                    "ready": ep.ready,
                    "host": _host_of(ep.base_url_var),
                }
                for ep in config.endpoints
            ],
            "model": {
                "enabled": config.model_enabled,
                "name": config.model_name,
                "base_url_var_present": config.model_base_url is not None,
                "api_key_present": config.model_api_key_present,
            },
            "summary": logger.summary(),
            "summary_json": logger.emit_json(),
            "operator_role": config.operator_role,
            "missing_env_vars": config.missing_env_vars(),
        }
        click.echo(_json.dumps(report, ensure_ascii=False, indent=2))
        return

    click.echo("# 自检：会诊病例证据检索系统")
    click.echo("")
    click.echo(f"Python：{sys.version.split()[0]}（要求 ≥3.10）")
    click.echo(f"操作人：{config.operator_id or '未设置'}｜角色：{config.operator_role}")

    click.echo("")
    click.echo("## 语料")
    if config.domain_root is None:
        problems.append("语料根目录缺失")
        click.echo("状态：缺失")
        click.echo(f"修法：{CONFIG_HINTS['DOMAIN_ROOT']}")
    else:
        click.echo(f"根目录：{config.domain_root}")
        try:
            corpus = load_corpus(config.domain_root)
        except FileNotFoundError as exc:
            problems.append("语料目录缺失")
            click.echo(f"状态：缺失（{exc}）")
            click.echo(f"修法：{CONFIG_HINTS['DOMAIN_ROOT']}")
            corpus = None
        if corpus is not None:
            click.echo(f"官方文件：{len(corpus.documents)} 份")
            for skipped in corpus.skipped:
                click.echo(f"跳过：{skipped.rel_path}（{skipped.reason}）")

    click.echo("")
    click.echo("## 出站端点与凭据位（只报存在 / 缺失，不打印密钥）")
    for endpoint in config.endpoints:
        state = "就绪" if endpoint.ready else "缺失"
        click.echo(
            f"{endpoint.name}：{state}"
            f"（{endpoint.base_url_var} {'有' if endpoint.base_url_present else '缺'}、"
            f"{endpoint.token_var} {'有' if endpoint.token_present else '缺'}）"
        )
        if not endpoint.ready:
            for var in (endpoint.base_url_var, endpoint.token_var):
                if var in CONFIG_HINTS and (
                    (var.endswith("BASE_URL") and not endpoint.base_url_present)
                    or (var.endswith("TOKEN") and not endpoint.token_present)
                ):
                    click.echo(f"  修法：{CONFIG_HINTS[var]}")

    click.echo("")
    click.echo("## 模型端点（OpenAI-compatible）")
    for var in ("MODEL_BASE_URL", "MODEL_API_KEY", "MODEL_NAME"):
        present = config.model.get(var, False)
        click.echo(f"{var}：{'有' if present else '缺'}")
        if not present:
            click.echo(f"  修法：{CONFIG_HINTS[var]}")
    click.echo("未配置时降级为纯检索 + 模板化时间轴，不影响本轮依据判定。")

    click.echo("")
    click.echo("## 依赖")
    for module, purpose, install in (
        ("click", "命令行入口", "pip install click"),
        ("httpx", "后续任务的院内出站读 / 写", "pip install httpx"),
        ("dotenv", "读取 .env", "pip install python-dotenv"),
    ):
        try:
            __import__(module)
            click.echo(f"{module}：已安装（{purpose}）")
        except ImportError:
            click.echo(f"{module}：未安装（{purpose}）")
            click.echo(f"  修法：{install}")

    click.echo("")
    if problems:
        click.echo("结论：有问题")
        for problem in problems:
            click.echo(f"- {problem}")
        raise click.ClickException("自检未通过：按上面的修法逐项处理后重跑")
    if strict and config.missing_env_vars():
        click.echo("结论：主路径可用，但严格模式下配置不完整")
        raise click.ClickException(
            "严格模式：以下变量缺失 → " + "、".join(config.missing_env_vars())
        )
    click.echo("结论：主路径可用")


def _host_of(var: str) -> str:
    """只回显 URL 主机名，绝不打印凭据。未配置返回空串。"""
    import os
    from urllib.parse import urlparse

    raw = os.environ.get(var, "").strip()
    if not raw:
        return ""
    try:
        return urlparse(raw).hostname or ""
    except Exception:
        return ""


def ctx_config() -> Config:
    """无 ctx 场景下读配置（供 doctor-json 等无需 group 参数的命令）。"""
    from .config import load_config as _load

    return _load()


@cli.command()
@click.option("--rebuild", is_flag=True, help="清空后全量重建索引（默认增量 upsert）")
@click.option("--fixtures", default="data/fixtures", show_default=True, help="夹具目录")
@click.option("--db", default="data/index/records.db", show_default=True, help="索引库路径")
@click.pass_context
def index(ctx: click.Context, rebuild: bool, fixtures: str, db: str) -> None:
    """索引：把夹具三源记录写入本地 SQLite FTS5（增量 / 重建）。"""
    from .index.store import IndexStore
    from .patient_pipeline import load_fixture_records, normalize_records

    config: Config = ctx.obj["config"]
    records: Dict[str, List[dict]] = {"EMR": [], "LIS": [], "RIS": []}
    root = _Path(fixtures)
    for source in records:
        path = root / f"{source.lower()}.jsonl"
        if path.exists():
            records[source] = [
                _json.loads(line)
                for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
    normalized = normalize_records(records)
    db_path = _Path(db)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    store = IndexStore(db_path)
    try:
        if rebuild:
            written = store.rebuild(normalized)
        else:
            written = store.upsert(normalized)
        click.echo(f"索引完成：{'重建' if rebuild else '增量'}写入 {written} 份文档")
        click.echo(f"索引库：{db_path}（当前共 {store.count()} 份）")
    finally:
        store.close()


@cli.command()
@click.option("--visit-no", required=True, help="就诊号（如 V0006-03）")
@click.option("--fixtures", default="data/fixtures", show_default=True, help="夹具目录")
@click.option("--out", default="reports", show_default=True, help="产物目录")
@click.option("--quiet", is_flag=True, help="只落产物，不打印回显")
@click.pass_context
def replay(ctx: click.Context, visit_no: str, fixtures: str, out: str, quiet: bool) -> None:
    """重放一次检索：三源取证 → 证据线 / 时间轴 / 冲突 / 申请 / 回执，全落 reports/。"""
    from .patient_pipeline import run_patient_pipeline, write_reports

    result = run_patient_pipeline(visit_no, fixture_dir=fixtures)
    paths = write_reports(result, out)
    if not quiet:
        click.echo(f"# 重放：就诊号 {visit_no}")
        click.echo(f"证据条目：{len(result.evidence)}｜时间轴：{len(result.timeline)}｜冲突：{len(result.conflicts)}")
        click.echo(f"提交闸门：{'通过' if result.payload else '未通过'}｜受理号：{result.receipt.get('request_no', '无')}")
        for warning in result.warnings:
            click.echo(f"告警：{warning.code} - {warning.message}")
        for name, path in paths.items():
            click.echo(f"产物：{path}")
    if result.degraded and not result.evidence:
        raise click.ClickException("重放未产出证据：三源均无可用记录")


@cli.command()
@click.option("--chain", default="data/audit/chain.jsonl", show_default=True, help="审计链文件")
@click.option("--out", default="reports/audit_package.jsonl", show_default=True, help="导出包路径")
@click.pass_context
def export(ctx: click.Context, chain: str, out: str) -> None:
    """导出只含指纹与脱敏摘要的审计包（可交内审查看）。"""
    from .audit.chain import AuditChain

    _p = _Path(chain)
    if not _p.exists():
        _p.parent.mkdir(parents=True, exist_ok=True)
        _p.write_text("", encoding="utf-8")
    audit = AuditChain(_p)
    count = audit.export(out)
    click.echo(f"审计包导出：{out}（{count} 条，仅含指纹与脱敏摘要）")
    click.echo(f"链摘要：{_json.dumps(audit.summary(), ensure_ascii=False)}")


def main(argv: Optional[List[str]] = None) -> int:
    """入口函数（``python -m consult_evidence`` 与控制台脚本共用）。"""
    try:
        cli.main(args=argv, standalone_mode=False)
    except click.ClickException as exc:
        exc.show()
        return exc.exit_code
    except click.Abort:
        click.echo("已中止", err=True)
        return 130
    return 0


if __name__ == "__main__":  # pragma: no cover - 模块直接运行时才触发
    import sys as _sys

    _sys.exit(main())
