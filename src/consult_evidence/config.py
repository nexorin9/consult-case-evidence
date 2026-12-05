"""运行配置：端点、凭据位、语料根目录，全部从环境变量读。

原则（与 spec.md 的「凭据位」一节对齐）：

- 凭据只从环境变量读，代码里不出现密钥，doctor 也不打印密钥内容；
- 缺项不填假值兜底：需要某个端点却没配，直接报错并点名缺失的变量名；
- 语料根目录同样可配（``DOMAIN_ROOT``），默认向上寻找仓库里的 ``domain/corpus``。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:  # python-dotenv 是可选依赖：装了就在启动时读 .env，没装不影响标准库路径
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - 取决于运行环境
    load_dotenv = None  # type: ignore[assignment]


class ConfigError(RuntimeError):
    """配置不满足调用前提。消息只说缺什么，不含任何密钥内容。"""


#: 院内出站读 / 写端点：(显示名, 端点变量, 凭据变量)
ENDPOINTS: Tuple[Tuple[str, str, str], ...] = (
    ("院内病历系统 EMR", "EMR_BASE_URL", "EMR_API_TOKEN"),
    ("院内检验系统 LIS", "LIS_BASE_URL", "LIS_API_TOKEN"),
    ("院内影像系统 RIS", "RIS_BASE_URL", "RIS_API_TOKEN"),
    ("院内会诊系统", "CONSULT_BASE_URL", "CONSULT_API_TOKEN"),
)

#: 模型端点（OpenAI-compatible）：变量名与 spec.md 一致
MODEL_VARS: Tuple[str, ...] = ("MODEL_BASE_URL", "MODEL_API_KEY", "MODEL_NAME", "MODEL_TIMEOUT")


@dataclass(frozen=True)
class EndpointStatus:
    """一个端点的配置状态：只记在不在，不记密钥内容。"""

    name: str
    base_url_var: str
    token_var: str
    base_url_present: bool
    token_present: bool

    @property
    def ready(self) -> bool:
        return self.base_url_present and self.token_present


@dataclass(frozen=True)
class Config:
    """一次运行的全部配置快照。"""

    domain_root: Optional[Path]
    endpoints: Tuple[EndpointStatus, ...]
    model: Dict[str, bool]
    operator_id: Optional[str]
    operator_role: str
    index_dir: Path
    index_ttl_days: int
    max_results_per_query: int
    rrf_penalty: int
    hybrid_alpha: float
    model_base_url: Optional[str] = None
    model_api_key_present: bool = False
    model_name: str = ""
    model_timeout: float = 30.0
    embedding_base_url: Optional[str] = None
    embedding_api_key_present: bool = False
    embedding_model: str = ""

    @property
    def embedding_enabled(self) -> bool:
        """向量一路是否已配置端点；未配置即降级为纯词法召回。"""
        return bool(self.embedding_base_url and self.embedding_model)

    @property
    def model_enabled(self) -> bool:
        return bool(self.model_base_url and self.model_name)

    @property
    def corpus_root(self) -> Optional[Path]:
        """语料根目录（``domain/corpus``）。找不到时返回 None。"""
        if self.domain_root is None:
            return None
        return self.domain_root / "corpus"

    def missing_env_vars(self) -> List[str]:
        """列出缺失的环境变量名（不含值）。doctor 用它给可执行的修复提示。"""
        missing: List[str] = []
        for ep in self.endpoints:
            if not ep.base_url_present:
                missing.append(ep.base_url_var)
            if not ep.token_present:
                missing.append(ep.token_var)
        for var in MODEL_VARS:
            if var == "MODEL_TIMEOUT":
                continue
            if not self.model.get(var, False):
                missing.append(var)
        return missing

    def require_domain_root(self) -> Path:
        """拿不到语料根目录就报错，并给出怎么配。"""
        if self.domain_root is None:
            raise ConfigError(
                "找不到语料根目录（需要含 corpus/ 的 domain/ 目录）。"
                "修法：用 DOMAIN_ROOT=/path/to/domain 指定，或在仓库根目录下运行本命令。"
            )
        return self.domain_root


def _env(name: str) -> Optional[str]:
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def find_domain_root(explicit: Optional[str] = None) -> Optional[Path]:
    """向上寻找含 ``corpus/`` 的 ``domain/`` 目录。

    查找顺序：显式参数 → ``DOMAIN_ROOT`` 环境变量 → 当前工作目录向上 → 包所在位置向上。
    """
    candidates: List[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    env_root = _env("DOMAIN_ROOT")
    if env_root:
        candidates.append(Path(env_root).expanduser())

    here = Path.cwd().resolve()
    candidates.extend(parent / "domain" for parent in [here, *here.parents])
    pkg = Path(__file__).resolve()
    candidates.extend(parent / "domain" for parent in pkg.parents)

    for cand in candidates:
        try:
            if (cand / "corpus").is_dir():
                return cand.resolve()
        except OSError:  # pragma: no cover - 权限异常时跳过该候选
            continue
    return None


def load_config(domain_root: Optional[str] = None) -> Config:
    """读取环境变量装配配置；不因缺项抛错，缺项由 doctor 报告。"""
    if load_dotenv is not None:
        load_dotenv(override=False)

    endpoints = tuple(
        EndpointStatus(
            name=name,
            base_url_var=base_var,
            token_var=token_var,
            base_url_present=_env(base_var) is not None,
            token_present=_env(token_var) is not None,
        )
        for name, base_var, token_var in ENDPOINTS
    )

    model = {var: _env(var) is not None for var in MODEL_VARS}
    role = _env("OPERATOR_ROLE") or "consult_organizer"

    return Config(
        domain_root=find_domain_root(domain_root),
        endpoints=endpoints,
        model=model,
        operator_id=_env("OPERATOR_ID"),
        operator_role=role,
        index_dir=Path(_env("INDEX_DIR") or "./data/index").expanduser(),
        index_ttl_days=_env_int("INDEX_TTL_DAYS", 30),
        max_results_per_query=_env_int("MAX_RESULTS_PER_QUERY", 50),
        rrf_penalty=_env_int("RRF_PENALTY", 60),
        hybrid_alpha=_env_float("HYBRID_ALPHA", 0.6),
        model_base_url=_env("MODEL_BASE_URL"),
        model_api_key_present=_env("MODEL_API_KEY") is not None,
        model_name=_env("MODEL_NAME") or "",
        model_timeout=_env_float("MODEL_TIMEOUT", 30.0),
        embedding_base_url=_env("EMBEDDING_BASE_URL"),
        embedding_api_key_present=_env("EMBEDDING_API_KEY") is not None,
        embedding_model=_env("EMBEDDING_MODEL") or "",
    )
