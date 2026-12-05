"""唯一的大模型网关：OpenAI 兼容端点，httpx 直连，不引入任何厂商 SDK。

设计要点（与接口契约 E 组一致）：

- 出站只有一条路径 ``POST {model_base_url}/chat/completions``，Bearer 鉴权；
- 错误分六类，只有可重试类（timeout/connection/rate_limit/server）退避重试，
  401 鉴权类绝不重试，无法解析类按降级处理；
- 审计元数据只含模型名 / base_url 主机名 / 提示词指纹 / 耗时 / 重试次数 /
  结果类别，绝不写回原文正文或患者明细；
- ``structured_call`` 做 JSON + schema 校验，失败重试一次仍失败即降级，
  降级时返回 ``parsed=None`` 与 ``degraded=True``，网关本身不确认任何证据；
- ``tool_call`` 解析 tool_calls，非法 arguments 以结构化错误返回而非抛异常。
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from .common import sha256_text
from .config import Config

# ---- 常量 ----
#: 默认重试次数（不含首次调用）。
MAX_RETRIES = 1
#: 退避基数（秒）：第 n 次重试等待 base * 2**n。保持很小以便测试快速。
RETRY_BACKOFF_BASE = 0.05
#: 降级标记：语义归并不可用时由上层（GUI/审计）消费。
DEGRADED_MARKER = "语义归并不可用"

_KIND_TIMEOUT = "timeout"
_KIND_CONNECTION = "connection"
_KIND_AUTH = "auth"
_KIND_RATE_LIMIT = "rate_limit"
_KIND_SERVER = "server"
_KIND_UNPARSEABLE = "unparseable"

_RETRYABLE_KINDS = frozenset(
    {_KIND_TIMEOUT, _KIND_CONNECTION, _KIND_RATE_LIMIT, _KIND_SERVER}
)
_DEFAULT_ACTION = {
    _KIND_TIMEOUT: "retry",
    _KIND_CONNECTION: "retry",
    _KIND_RATE_LIMIT: "retry",
    _KIND_SERVER: "retry",
    _KIND_AUTH: "no_retry",
    _KIND_UNPARSEABLE: "degrade",
}

_RESULT_OK = "ok"
_RESULT_DEGRADED = "degraded"
_RESULT_ERROR = "error"


class ModelError(Exception):
    """模型调用错误：携带分类、是否可重试、建议动作与审计元数据。

    ``kind`` 取六类之一；``action`` 取 ``retry`` / ``no_retry`` / ``degrade``。
    """

    def __init__(
        self,
        kind: str,
        message: str = "",
        *,
        action: str = "",
        retry_count: int = 0,
        meta: Optional[dict[str, Any]] = None,
    ) -> None:
        if kind not in _DEFAULT_ACTION:
            # 未知分类一律按不可重试的降级处理，绝不悄悄变成可重试。
            kind = _KIND_UNPARSEABLE
        self.kind = kind
        self.retryable = kind in _RETRYABLE_KINDS
        self.action = action or _DEFAULT_ACTION[kind]
        self.retry_count = retry_count
        self.meta: dict[str, Any] = dict(meta or {})
        super().__init__(message or f"model error: {kind}")


@dataclass
class GatewayResult:
    """网关调用结果。

    ``tool_calls`` 每项形如
    ``{"id": str, "name": str, "arguments": dict|None, "error": str}``；
    ``error`` 非空表示 arguments 解析失败（结构化错误，不抛异常）。
    """

    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolCallResult:
    """``tool_call`` 的返回值：合法调用与结构化错误分离。"""

    calls: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    text: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


def _check_type(value: Any, typ: Any) -> bool:
    """极简 JSON Schema 类型判定，支持 type 为字符串或字符串数组。"""
    if isinstance(typ, list):
        return any(_check_type(value, t) for t in typ)
    if typ == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if typ == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    mapping: dict[str, Any] = {
        "object": dict,
        "array": list,
        "string": str,
        "boolean": bool,
        "null": type(None),
    }
    py = mapping.get(typ)
    if py is None:
        return True  # 未知类型不拦截
    return isinstance(value, py)


def _validate_schema(value: Any, schema: Any, path: str = "$") -> tuple[bool, str]:
    """够用的 JSON Schema 子集校验：type/required/properties/items/enum/边界。

    返回 ``(是否通过, 可读原因)``。不引入第三方 jsonschema，保证零外部依赖。
    """
    if not isinstance(schema, dict):
        return True, ""
    typ = schema.get("type")
    if typ is not None and not _check_type(value, typ):
        return False, f"{path}: 期望类型 {typ}，实际 {type(value).__name__}"
    if "enum" in schema and value not in schema["enum"]:
        return False, f"{path}: 取值不在枚举内"
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                return False, f"{path}.{key}: 缺少必填字段"
        props = schema.get("properties", {})
        for key, val in value.items():
            if key in props:
                ok, reason = _validate_schema(val, props[key], f"{path}.{key}")
                if not ok:
                    return False, reason
            elif schema.get("additionalProperties") is False:
                return False, f"{path}.{key}: 不允许的额外字段"
    if isinstance(value, list):
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for i, val in enumerate(value):
                ok, reason = _validate_schema(val, item_schema, f"{path}[{i}]")
                if not ok:
                    return False, reason
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            return False, f"{path}: 小于最小值"
        if "maximum" in schema and value > schema["maximum"]:
            return False, f"{path}: 大于最大值"
    return True, ""


class ModelGateway:
    """唯一的模型网关。``config`` 提供端点/模型名/超时；``client`` 可注入 httpx 客户端。"""

    def __init__(self, config: Config, *, client: Optional[httpx.Client] = None) -> None:
        if not config.model_base_url:
            raise ValueError("model_base_url 未配置，无法构造模型网关")
        self.config = config
        self._client = client

    # ---- 内部工具 ----
    def _endpoint(self) -> str:
        return f"{self.config.model_base_url.rstrip('/')}/chat/completions"

    def _api_key(self) -> str:
        """密钥只从环境变量读取，绝不写进 config 快照或日志。"""
        return os.environ.get("MODEL_API_KEY", "")

    @staticmethod
    def _prompt_hash(messages: list[dict[str, Any]]) -> str:
        """提示词指纹：确定性序列化后取 sha256，只留指纹不留原文。"""
        try:
            serialized = json.dumps(
                messages, ensure_ascii=False, sort_keys=True, default=str
            )
        except (TypeError, ValueError):
            serialized = repr(messages)
        return sha256_text(serialized)

    def _base_meta(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "model": self.config.model_name,
            "base_url_host": urlparse(self._endpoint()).hostname or "",
            "prompt_hash": self._prompt_hash(messages),
            "elapsed": 0.0,
            "retry_count": 0,
            "result_category": _RESULT_ERROR,
            "degraded": False,
            "warnings": [],
        }

    def _post(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str],
    ) -> httpx.Response:
        if self._client is not None:
            return self._client.post(url, json=payload, headers=headers, timeout=self.config.model_timeout)
        with httpx.Client() as client:
            return client.post(url, json=payload, headers=headers, timeout=self.config.model_timeout)

    @staticmethod
    def _classify_status(status_code: int) -> Optional[ModelError]:
        """把 HTTP 状态码映射到错误分类。"""
        if 200 <= status_code < 300:
            return None
        if status_code in (401, 403):
            return ModelError(_KIND_AUTH, f"鉴权失败（HTTP {status_code}）")
        if status_code == 429:
            return ModelError(_KIND_RATE_LIMIT, "请求被限流（HTTP 429）")
        if status_code >= 500:
            return ModelError(_KIND_SERVER, f"服务端错误（HTTP {status_code}）")
        # 其余 4xx 属客户端错误，重试无意义；归入唯一不可重试类 auth。
        return ModelError(_KIND_AUTH, f"客户端请求被拒（HTTP {status_code}）")

    @staticmethod
    def _parse_body(response: httpx.Response) -> tuple[str, list[dict[str, Any]]]:
        """解析 2xx 响应体，提取 content 与 tool_calls。"""
        try:
            body = json.loads(response.text)
        except (ValueError, TypeError) as exc:
            raise ModelError(_KIND_UNPARSEABLE, f"响应体不是合法 JSON: {exc}") from exc
        if not isinstance(body, dict):
            raise ModelError(_KIND_UNPARSEABLE, "响应体不是 JSON 对象")
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ModelError(_KIND_UNPARSEABLE, "响应体缺少 choices")
        first = choices[0]
        if not isinstance(first, dict):
            raise ModelError(_KIND_UNPARSEABLE, "choices[0] 不是对象")
        message = first.get("message")
        if not isinstance(message, dict):
            raise ModelError(_KIND_UNPARSEABLE, "choices[0].message 不是对象")
        text = message.get("content")
        if text is None:
            text = ""
        if not isinstance(text, str):
            raise ModelError(_KIND_UNPARSEABLE, "message.content 不是字符串")
        raw_tool_calls = message.get("tool_calls") or []
        if not isinstance(raw_tool_calls, list):
            raise ModelError(_KIND_UNPARSEABLE, "message.tool_calls 不是数组")
        return text, [ModelGateway._parse_tool_call(tc) for tc in raw_tool_calls]

    @staticmethod
    def _parse_tool_call(raw: Any) -> dict[str, Any]:
        """解析单个 tool_call；arguments 非法时写入结构化 error 而非抛异常。"""
        if not isinstance(raw, dict):
            return {"id": "", "name": "", "arguments": None, "error": "tool_call 条目不是对象"}
        call_id = str(raw.get("id", ""))
        fn = raw.get("function")
        name = str(fn.get("name", "")) if isinstance(fn, dict) else ""
        raw_args = fn.get("arguments", "") if isinstance(fn, dict) else ""
        error = ""
        args: Any = None
        if isinstance(raw_args, (dict, list)):
            args = raw_args
        elif isinstance(raw_args, str):
            if raw_args.strip() == "":
                args = {}
            else:
                try:
                    parsed = json.loads(raw_args)
                except (ValueError, TypeError):
                    args = None
                    error = "arguments 不是合法 JSON"
                else:
                    if isinstance(parsed, dict):
                        args = parsed
                    else:
                        args = None
                        error = "arguments 不是 JSON 对象"
        else:
            error = "arguments 类型无法解析"
        return {"id": call_id, "name": name, "arguments": args, "error": error}

    @staticmethod
    def _normalize_tool_choice(tool_choice: Any) -> Any:
        """auto/none 原样透传；具体函数名转成 OpenAI function 选择对象。"""
        if tool_choice is None:
            return "auto"
        if isinstance(tool_choice, dict):
            return tool_choice
        if tool_choice in ("auto", "none", "required"):
            return tool_choice
        return {"type": "function", "function": {"name": str(tool_choice)}}

    def _sleep(self, attempt: int) -> None:
        time.sleep(RETRY_BACKOFF_BASE * (2 ** attempt))

    # ---- 公开接口 ----
    def call(
        self,
        messages: list[dict[str, Any]],
        *,
        response_format: Optional[dict[str, Any]] = None,
        tools: Optional[list[dict[str, Any]]] = None,
        tool_choice: Any = "auto",
        schema: Optional[dict[str, Any]] = None,
    ) -> GatewayResult:
        """调用模型一次（可重试可重试类错误），返回 GatewayResult。

        ``schema`` 若提供，则在返回前对 content 做 JSON+schema 校验，
        失败按 unparseable 抛出（由上层决定降级）。
        """
        url = self._endpoint()
        headers = {
            "Authorization": f"Bearer {self._api_key()}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self.config.model_name,
            "messages": messages,
        }
        if response_format is not None:
            payload["response_format"] = response_format
        if tools is not None:
            payload["tools"] = tools
            payload["tool_choice"] = self._normalize_tool_choice(tool_choice)

        base_meta = self._base_meta(messages)
        start = time.monotonic()
        retry_count = 0

        for attempt in range(MAX_RETRIES + 1):
            try:
                response = self._post(url, payload, headers)
                status_error = self._classify_status(response.status_code)
                if status_error is not None:
                    raise status_error
                text, tool_calls = self._parse_body(response)
                if schema is not None:
                    parsed = self._parse_json(text)
                    ok, reason = _validate_schema(parsed, schema)
                    if not ok:
                        raise ModelError(_KIND_UNPARSEABLE, reason)
                meta = dict(base_meta)
                meta.update(
                    {
                        "elapsed": round(time.monotonic() - start, 6),
                        "retry_count": retry_count,
                        "result_category": _RESULT_OK,
                    }
                )
                return GatewayResult(text=text, tool_calls=tool_calls, meta=meta)
            except httpx.TimeoutException as exc:
                err = ModelError(_KIND_TIMEOUT, f"模型请求超时: {exc}")
            except httpx.RequestError as exc:
                err = ModelError(_KIND_CONNECTION, f"模型连接失败: {exc}")
            except ModelError as exc:
                err = exc

            err.retry_count = retry_count
            err.meta = dict(base_meta)
            err.meta.update(
                {
                    "elapsed": round(time.monotonic() - start, 6),
                    "retry_count": retry_count,
                    "result_category": _RESULT_ERROR,
                }
            )
            if err.retryable and attempt < MAX_RETRIES:
                retry_count += 1
                self._sleep(attempt)
                continue
            raise err

        # 理论上不可达：循环必然 return 或 raise。
        raise ModelError(_KIND_SERVER, "模型调用未返回结果", retry_count=retry_count)

    @staticmethod
    def _parse_json(text: str) -> Any:
        try:
            return json.loads(text)
        except (ValueError, TypeError) as exc:
            raise ModelError(_KIND_UNPARSEABLE, f"结构化输出不是合法 JSON: {exc}") from exc

    def structured_call(
        self,
        messages: list[dict[str, Any]],
        schema: dict[str, Any],
    ) -> tuple[Optional[Any], bool, dict[str, Any]]:
        """按 schema 取结构化输出。解析/校验失败重试一次，仍失败则降级。

        返回 ``(parsed, degraded, meta)``。降级时 ``parsed`` 恒为 ``None``，
        网关不产出也不确认任何证据。
        """
        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": "structured_output",
                "schema": schema,
                "strict": True,
            },
        }
        total_retries = 0
        last_meta: dict[str, Any] = self._base_meta(messages)

        for parse_attempt in range(2):
            if parse_attempt > 0:
                # 结构化解析层的这一次重试也计入「重试次数」。
                total_retries += 1
            try:
                result = self.call(messages, response_format=response_format)
            except ModelError as exc:
                total_retries += exc.retry_count
                last_meta = dict(exc.meta) or last_meta
                if exc.kind != _KIND_UNPARSEABLE:
                    raise
                continue  # 解析类失败：结构化层再试一次

            total_retries += result.meta.get("retry_count", 0)
            last_meta = dict(result.meta)
            try:
                parsed = self._parse_json(result.text)
            except ModelError:
                continue
            ok, _reason = _validate_schema(parsed, schema)
            if not ok:
                continue
            meta = dict(last_meta)
            meta["retry_count"] = total_retries
            meta["result_category"] = _RESULT_OK
            meta["degraded"] = False
            meta["warnings"] = []
            return parsed, False, meta

        # 两次解析尝试都失败：显式降级。
        meta = dict(last_meta)
        meta.update(
            {
                "retry_count": total_retries,
                "result_category": _RESULT_DEGRADED,
                "degraded": True,
                "warnings": [DEGRADED_MARKER],
            }
        )
        return None, True, meta

    def tool_call(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tool_choice: Any = "auto",
    ) -> ToolCallResult:
        """发起工具调用；非法 arguments 以结构化错误返回，不抛异常。"""
        result = self.call(messages, tools=tools, tool_choice=tool_choice)
        calls: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        for tc in result.tool_calls:
            if tc.get("error"):
                errors.append(
                    {"id": tc.get("id", ""), "name": tc.get("name", ""), "error": tc["error"]}
                )
            else:
                calls.append(
                    {
                        "id": tc.get("id", ""),
                        "name": tc.get("name", ""),
                        "arguments": tc.get("arguments", {}),
                    }
                )
        return ToolCallResult(
            calls=calls, errors=errors, text=result.text, meta=result.meta
        )
