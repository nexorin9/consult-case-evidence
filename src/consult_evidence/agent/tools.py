"""工具注册表：把取数与本地分析封装成网关可调用的固定工具集。

设计要点：

- 工具清单固定在 ``TOOL_SCHEMAS``，**提交类动作不在其中**（提交必须走人工确认，
  见 ``workflow.py`` 的反向改写）；
- 拉源类工具统一经 ``ingest.readers`` 的出站函数，便于在测试里注入替身计数；
- 越权集合在出站前拦截，并写一条审计事件（不含条数，只含谁/何时/集合标识）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from ..types import SOURCE_EMR, SOURCE_LIS, SOURCE_RIS


def _now() -> str:
    """审计事件时间戳（本地时区，秒精度）。"""
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


# 角色可访问的源集合。优先复用 audit.policy 的定义（若 G 组已就位），
# 否则用本地最小权限兜底，保证本模块可独立测试。
try:  # pragma: no cover - 集成时由 audit 组提供
    from ..audit.policy import ROLE_SETS as _POLICY_ROLE_SETS  # type: ignore

    ROLE_SETS: Dict[str, set] = {k: set(v) for k, v in _POLICY_ROLE_SETS.items()}
except Exception:  # noqa: BLE001 - 模块尚未就位时降级为本地定义
    ROLE_SETS = {
        "consult_organizer": {SOURCE_EMR, SOURCE_LIS, SOURCE_RIS},
        "attending": {SOURCE_EMR, SOURCE_LIS, SOURCE_RIS},
        "participant": {SOURCE_EMR},
    }


#: 五个固定工具。cost 用语义档位表示（不绑定具体资费），readonly 表示不改院内状态。
TOOL_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "pull_emr": {
        "name": "pull_emr",
        "description": "按就诊号拉取电子病历文书（EMR）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "visit_no": {"type": "string", "description": "就诊号"},
                "base_url": {"type": "string"},
                "token": {"type": "string"},
                "from_": {"type": "string"},
                "to": {"type": "string"},
                "timeout": {"type": "number"},
            },
            "required": ["visit_no"],
        },
        "readonly": True,
        "cost": "high",
    },
    "pull_lis": {
        "name": "pull_lis",
        "description": "按患者参照号拉取检验结果（LIS）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "patient_ref": {"type": "string", "description": "患者参照号"},
                "base_url": {"type": "string"},
                "token": {"type": "string"},
                "from_": {"type": "string"},
                "to": {"type": "string"},
                "timeout": {"type": "number"},
            },
            "required": ["patient_ref"],
        },
        "readonly": True,
        "cost": "high",
    },
    "pull_ris": {
        "name": "pull_ris",
        "description": "按患者参照号拉取影像报告（RIS）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "patient_ref": {"type": "string", "description": "患者参照号"},
                "base_url": {"type": "string"},
                "token": {"type": "string"},
                "from_": {"type": "string"},
                "to": {"type": "string"},
                "timeout": {"type": "number"},
            },
            "required": ["patient_ref"],
        },
        "readonly": True,
        "cost": "high",
    },
    "extract_section": {
        "name": "extract_section",
        "description": "从已取回的文档中按关键词抽取带字符偏移的段落（本地计算，不出站）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "doc_id": {"type": "string"},
                "text": {"type": "string"},
                "keyword": {"type": "string"},
                "max_sections": {"type": "integer"},
            },
            "required": [],
        },
        "readonly": True,
        "cost": "low",
    },
    "check_conflicts": {
        "name": "check_conflicts",
        "description": "对已取回的数值记录做轻量口径冲突检查（本地计算，不出站）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "values": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "含 item_code / unit / value 的记录列表",
                }
            },
            "required": [],
        },
        "readonly": True,
        "cost": "low",
    },
}


def _field(obj: Any, key: str, default: Any = None) -> Any:
    """同时兼容 dataclass 与 dict 形式的 reader 返回。"""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _default_reader() -> Any:
    """延迟解析 ingest.readers 模块：readers.py 就位后 monkeypatch 才生效。"""
    from ..ingest import readers  # 延迟导入，避免尚未就位时 import 失败

    return readers


class ToolRegistry:
    """工具执行器：固定工具集 + 越权前置拦截 + reader 注入点。"""

    PULL_SOURCE = {
        "pull_emr": SOURCE_EMR,
        "pull_lis": SOURCE_LIS,
        "pull_ris": SOURCE_RIS,
    }

    @staticmethod
    def _allowed(role: str, source: str) -> bool:
        """未知/缺失角色一律最小权限拒绝。"""
        if not role:
            return False
        return source in ROLE_SETS.get(role, set())

    def execute(
        self,
        name: str,
        args: Dict[str, Any],
        ctx: Dict[str, Any],
        audit_sink: Optional[List[Dict[str, Any]]] = None,
        reader: Any = None,
    ) -> Dict[str, Any]:
        """执行一个工具并返回结构化结果；任何异常都不外抛。"""
        if name not in TOOL_SCHEMAS:
            return {"ok": False, "error": f"未知工具：{name}"}

        args = dict(args or {})
        ctx = dict(ctx or {})

        # 越权集合在出站前拦截：只记一条审计，不泄漏条数。
        source = self.PULL_SOURCE.get(name)
        if source is not None:
            role = str(ctx.get("role") or ctx.get("operator_role") or "")
            if not self._allowed(role, source):
                if audit_sink is not None:
                    audit_sink.append(
                        {
                            "who": str(ctx.get("operator_id") or role or "anonymous"),
                            "when": _now(),
                            "role": role or "(缺失)",
                            "source_type": source,
                            "action": "deny",
                            "detail": "越权访问被拒",
                        }
                    )
                return {
                    "ok": False,
                    "error": f"越权：角色「{role or '缺失'}」无权访问 {source}",
                    "rejected": True,
                    "source": source,
                }

        try:
            if name in self.PULL_SOURCE:
                return self._pull(name, args, ctx, source, reader)
            if name == "extract_section":
                return self._extract_section(args, ctx)
            if name == "check_conflicts":
                return self._check_conflicts(args, ctx)
        except Exception as exc:  # noqa: BLE001 - 工具层统一结构化错误
            return {"ok": False, "error": f"工具执行失败：{exc}"}
        return {"ok": False, "error": f"未实现的工具：{name}"}

    # ---- 拉源类：统一走 ingest.readers 出站函数 ----
    def _pull(
        self,
        name: str,
        args: Dict[str, Any],
        ctx: Dict[str, Any],
        source: str,
        reader: Any,
    ) -> Dict[str, Any]:
        api = reader if reader is not None else _default_reader()

        def pick(key: str, default: str = "") -> str:
            value = args.get(key, ctx.get(key, default))
            return "" if value is None else str(value)

        base_url = pick("base_url") or pick("model_base_url")
        token = pick("token")
        from_ = pick("from_")
        to = pick("to")
        timeout = args.get("timeout", ctx.get("timeout", 10.0))

        if name == "pull_emr":
            result = api.fetch_emr_documents(
                visit_no=pick("visit_no"),
                base_url=base_url,
                token=token,
                from_=from_,
                to=to,
                timeout=timeout,
            )
            id_keys = ("doc_id",)
        elif name == "pull_lis":
            result = api.fetch_lis_results(
                patient_ref=pick("patient_ref"),
                base_url=base_url,
                token=token,
                from_=from_,
                to=to,
                timeout=timeout,
            )
            id_keys = ("result_id", "doc_id")
        else:
            result = api.fetch_ris_reports(
                patient_ref=pick("patient_ref"),
                base_url=base_url,
                token=token,
                from_=from_,
                to=to,
                timeout=timeout,
            )
            id_keys = ("report_id", "doc_id")

        error = str(_field(result, "error", "") or "")
        if error:
            return {"ok": False, "source": source, "error": error}

        records = list(_field(result, "records", []) or [])
        doc_ids: List[str] = []
        for record in records:
            if not isinstance(record, dict):
                continue
            for key in id_keys:
                value = record.get(key)
                if value not in (None, ""):
                    doc_ids.append(str(value))
                    break

        return {
            "ok": True,
            "source": source,
            "doc_ids": doc_ids,
            "count": len(records),
            "records": records,
            "time_window_specified": bool(_field(result, "time_window_specified", True)),
        }

    # ---- 本地分析类：不调用任何出站函数 ----
    @staticmethod
    def _extract_section(args: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        doc_id = str(args.get("doc_id") or "")
        text = args.get("text")
        if text is None:
            docs = ctx.get("documents") or {}
            if isinstance(docs, dict):
                text = docs.get(doc_id, "")
        text = "" if text is None else str(text)
        keyword = str(args.get("keyword") or "")
        max_sections = int(args.get("max_sections") or 20)

        sections: List[Dict[str, Any]] = []
        offset = 0
        for raw_line in text.splitlines(keepends=True):
            line_start = offset
            offset += len(raw_line)
            line = raw_line.strip()
            if not line:
                continue
            if keyword and keyword not in line:
                continue
            sections.append(
                {"doc_id": doc_id, "text": line, "start": line_start, "end": line_start + len(line)}
            )
            if len(sections) >= max_sections:
                break

        return {"ok": True, "doc_id": doc_id, "sections": sections, "count": len(sections)}

    @staticmethod
    def _check_conflicts(args: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        values = args.get("values")
        if values is None:
            values = ctx.get("values") or []
        values = [v for v in (values or []) if isinstance(v, dict)]

        by_item: Dict[str, List[Dict[str, Any]]] = {}
        for value in values:
            code = str(value.get("item_code") or "")
            if code:
                by_item.setdefault(code, []).append(value)

        conflicts: List[Dict[str, Any]] = []
        for code, group in sorted(by_item.items()):
            units = {str(v.get("unit") or "") for v in group}
            if len(units) > 1:
                conflicts.append(
                    {
                        "kind": "unit_mismatch",
                        "item_code": code,
                        "units": sorted(units),
                        "needs_review": True,
                    }
                )
        return {"ok": True, "conflicts": conflicts, "count": len(conflicts)}


__all__ = ["TOOL_SCHEMAS", "ROLE_SETS", "ToolRegistry"]
