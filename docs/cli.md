# CLI 参考手册

命令行是运维与排障通道，不是产品的主入口。日常岗位的主入口是桌面窗口加系统托盘，即不带参数运行 `python -m consult_evidence`。只有自检、索引维护、重放、导出审计包、制度要件判定等对拍排障动作才用本手册的子命令。

入口统一为 `python -m consult_evidence <子命令>`；安装包后也可用 `consult-evidence <子命令>`。所有子命令共享一个顶层配置对象，配置来自环境变量与 `.env`，凭据只报告存在或缺失，绝不打印密钥内容。

## 通用约定

- 子命令清单：`doctor`、`index`、`replay`、`export`、`evidence`、`topics`、`gold`。
- 帮助：`python -m consult_evidence --help`，任一子命令后加 `--help` 看自身选项。
- 顶层选项 `--domain-root`：指定含 `corpus/` 的目录，默认自动向上寻找，主要影响 `evidence` 与 `gold`。
- 退出码：`0` 成功；`1` 业务失败或配置缺失（由 `ClickException` 抛出）；`130` 用户中断；`2` 在缺 PySide6 时尝试起图形界面失败。
- 所有产物路径相对于当前工作目录，目录不存在时自动创建。

## doctor：自检

检查 Python 版本、操作人与角色、语料根目录与官方文件数、跳过文件、四个端点与凭据位、模型端点、依赖安装情况。凭据位只报存在或缺失。

选项：

| 选项 | 默认值 | 说明 |
|---|---|---|
| `--strict` | 关 | 端点或模型配置缺失时也返回非零退出码 |
| `--json` | 关 | 机器可读输出，端点状态加层级化运行摘要，不打印文本报告 |

典型用法：

```bash
python -m consult_evidence doctor
python -m consult_evidence doctor --strict
python -m consult_evidence doctor --json
```

文本退出码：语料根目录缺失或缺官方文件目录时返回 `1`；开 `--strict` 且环境变量有缺失时返回 `1`；否则 `0`。`--json` 分支只输出 JSON 并正常返回 `0`，用于脚本采集。

### `doctor --json` 字段清单

| 字段 | 类型 | 含义 |
|---|---|---|
| `endpoints` | 数组 | 四个端点逐项状态 |
| `endpoints[].name` | 字符串 | 端点名，EMR / LIS / RIS / CONSULT |
| `endpoints[].base_url_var` | 字符串 | 地址变量名，如 `EMR_BASE_URL` |
| `endpoints[].base_url_present` | 布尔 | 地址变量是否已设置 |
| `endpoints[].token_var` | 字符串 | 凭据变量名，如 `EMR_API_TOKEN` |
| `endpoints[].token_present` | 布尔 | 凭据变量是否已设置 |
| `endpoints[].ready` | 布尔 | 地址与凭据都齐备才为真 |
| `endpoints[].host` | 字符串 | URL 主机名，未配置为空串，不含凭据 |
| `model.enabled` | 布尔 | 模型网关是否启用 |
| `model.name` | 字符串或空 | 模型名称 |
| `model.base_url_var_present` | 布尔 | `MODEL_BASE_URL` 是否设置 |
| `model.api_key_present` | 布尔 | 模型凭据是否设置 |
| `summary` | 对象 | 本次运行摘要 |
| `summary.hit_count` | 整数 | 真实命中条数 |
| `summary.route_composition` | 对象 | 各召回路径被计入的次数 |
| `summary.truncated` | 整数 | 截断或丢弃条数 |
| `summary.conflict_count` | 整数 | 冲突条数 |
| `summary.degraded` | 布尔 | 是否出现降级告警 |
| `summary_json` | 字符串 | `summary` 加脱敏日志条目的 JSON 字符串，供下游直接消费 |
| `operator_role` | 字符串 | 当前操作人角色 |
| `missing_env_vars` | 数组 | 缺失的环境变量名清单 |

`summary_json` 解析后的 `entries[]` 每条含 `logger`（层级名 `consult.evidence.<component>`）、`who`、`when`、`query_hash`、`result_count`、`scores`、`elapsed_ms`、`warnings`。自由文本一律指纹化为 `*_hash`，患者标识符字段直接丢弃，不落明文。降级告警码包括 `VECTOR_DISABLED`、`DEGRADED`、`MODEL_DEGRADED`、`EMBEDDING_DISABLED`。

## index：索引维护

把夹具三源记录写入本地 SQLite FTS5 索引。结构化元数据存普通表，可回查段落存 FTS5 虚表，中文在写入前先做二元组切词，不依赖 FTS5 自带分词器。默认增量 upsert，按文档去重。

选项：

| 选项 | 默认值 | 说明 |
|---|---|---|
| `--rebuild` | 关 | 清空后全量重建，默认增量 upsert |
| `--fixtures` | `data/fixtures` | 夹具目录，读取 `emr.jsonl`、`lis.jsonl`、`ris.jsonl` |
| `--db` | `data/index/records.db` | 索引库路径 |

典型用法：

```bash
python -m consult_evidence index
python -m consult_evidence index --rebuild
python -m consult_evidence index --fixtures data/fixtures --db data/index/records.db
```

输出两行：`索引完成：增量/重建写入 N 份文档` 与 `索引库：<路径>（当前共 M 份）`。夹具文件不存在时按空源处理，不报错。退出码正常为 `0`。

## replay：重放一次检索

给定就诊号跑通完整患者主流程：三源取证、正文标准化、过滤与混合召回、跨源归并、冲突检测、人工闸门、申请载荷、受理回执，全部落盘到 `reports/`。验证用的数据源是 `data/fixtures/` 下的确定性合成夹具，不是最终对接方式。

选项：

| 选项 | 默认值 | 说明 |
|---|---|---|
| `--visit-no` | 必填 | 就诊号，如 `V0006-03` |
| `--fixtures` | `data/fixtures` | 夹具目录 |
| `--out` | `reports` | 产物目录 |
| `--quiet` | 关 | 只落产物，不打印回显 |

产物清单：

| 文件 | 内容 |
|---|---|
| `<out>/evidence_line.json` | 证据条目数组，每条带结论、来源、字符区间、指纹、时间口径、状态 |
| `<out>/timeline.json` | 按统一时间口径排序的时间轴 |
| `<out>/conflicts.json` | 跨源口径冲突明细 |
| `<out>/consult_request.json` | 会诊申请载荷，含 `agenda[]` 与 `evidence_refs[]` |
| `<out>/receipt.json` | 受理回执，含申请号、受理时间与幂等键 |
| `<out>/run_summary.json` | 真实命中条数、各源状态、告警与降级标记 |

典型用法：

```bash
python -m consult_evidence replay --visit-no V0006-03
python -m consult_evidence replay --visit-no V0006-03 --out out/replay --quiet
```

回显示例：`证据条目：3｜时间轴：3｜冲突：0`、`提交闸门：通过｜受理号：REQ-...`，随后逐条列出告警码与产物路径。三源均无可用记录且处于降级态时返回 `1`，其余正常为 `0`。

### 关键 JSON 形状

`evidence_line.json` 是数组，单项字段：

| 字段 | 含义 |
|---|---|
| `claim` | 结论或原文摘要 |
| `source` | 来源系统，EMR / LIS / RIS |
| `doc_id` | 来源文档标识 |
| `offset.start` / `offset.end` | 原文字符区间 `[start, end)` |
| `quote_hash` | 片段 sha256 指纹 |
| `confidence` | 置信度，候选分数 |
| `time` / `time_basis` | 归一时间与时间口径，如 sampled / narrated / reported |
| `status` | pending_review / confirmed / submitted，confirmed 只由人工勾选产生 |
| `selectable` | 是否可勾选，回查不过为 false |
| `reason` | 不可勾选原因 |
| `conflicts` | 该条命中的冲突 |
| `draft` | 是否为模型草稿 |

`receipt.json` 字段：`request_no`、`accepted_at`、`status`、`idempotency_key`。幂等键只由就诊号、会诊场次与主诉算出，不含时间戳与重试次数。

## export：导出审计包

从只读追加的审计链导出审计包，只含指纹与脱敏摘要，可交内审查看。链文件不存在时先建空文件再导出。

选项：

| 选项 | 默认值 | 说明 |
|---|---|---|
| `--chain` | `data/audit/chain.jsonl` | 审计链文件 |
| `--out` | `reports/audit_package.jsonl` | 导出包路径 |

典型用法：

```bash
python -m consult_evidence export
python -m consult_evidence export --chain data/audit/chain.jsonl --out reports/audit_package.jsonl
```

输出导出条数与链摘要 JSON。正常返回 `0`。导出内容不含患者姓名、住院号与原文正文。

## evidence：制度要件判定

对指定制度要件在官方制度语料里检索并逐条判定，落一份 JSON 与一份 Markdown。每条依据带文号、条款原文、字符偏移与 sha256 指纹，可回查原文核对。这是制度依据层的判定命令，与患者证据线的 `replay` 不同。

选项：

| 选项 | 默认值 | 说明 |
|---|---|---|
| `--topic` / `-t` | 必填 | 制度要件 id，取值见 `topics` |
| `--query` / `-q` | 要件自带候选词 | 自定义检索词 |
| `--filter` / `-f` | 无 | 结构化过滤 `key=value`，可重复；维度写错报错中止 |
| `--top-k` | `5` | 召回条数 |
| `--out` | `out` | 产物目录 |
| `--quiet` | 关 | 只落产物，不打印回显 |

支持的过滤维度：`doc_no`、`doc_id`、`category`、`issuer`、`year`、`section`。维度之间是「且」，同一维度多个值取「或」。不认识的维度直接报错退出 `1`，不放开成全库检索。

典型用法：

```bash
python -m consult_evidence evidence --topic consult_time_limit --out out
python -m consult_evidence evidence --topic consult_record --filter section=会诊制度 --top-k 3
```

产物 `<out>/evidence_line.json` 顶层字段：`topic.id`、`topic.name`、`topic.citation`、`topic.source_quote`、`query`、`filters`、`corpus.documents`、`corpus.clauses`、`corpus.skipped[]`、`verdict_summary`、`coverage[]`、`hits[]`。`hits[]` 每条含 `verdict`（basis / adjacent / not_relevant）、`reason`、`source.doc_no`、`source.corpus_path`、`offset.start`、`offset.end`、`quote_hash`、`quote_check.ok`、`stage`。`quote_check.ok` 为真表示原文比对与指纹重算均通过。另产出 `<out>/evidence_line.md` 供人读。

要件在本轮语料判不出时如实返回 0 条依据，不硬凑；编码损坏的文件跳过并在 `corpus.skipped[]` 写明原因。正常返回 `0`，要件 id 不存在、过滤维度非法、语料根目录缺失时返回 `1`。

## topics：列出制度要件

列出全部制度要件 id、名称与官方出处，无选项。

```bash
python -m consult_evidence topics
```

输出形如 `<id>  <名称>｜<文号 + 条款位置>`，正常返回 `0`。

## gold：金标准对拍

把金标准夹具逐例对拍，判定不通过时非零退出，可直接挂 CI。

选项：

| 选项 | 默认值 | 说明 |
|---|---|---|
| `--gold` | `fixtures/gold/gold_cases.jsonl` | 夹具路径 |
| `--verbose` / `-v` | 关 | 逐例回显，默认只在失败时打印 |

典型用法：

```bash
python -m consult_evidence gold
python -m consult_evidence gold --verbose
```

夹具逐例写明来源文件、文号与期望判定，负样本含应判不出、应拒绝、应报错。失败回显指名是哪一例、差在哪个字段，退出码 `1`；夹具文件不存在也返回 `1`；全部通过返回 `0`。

## 顶层入口分流

不带子命令运行时，`python -m consult_evidence` 先判断是否带子命令或 `--help`。带子命令则走本手册的 CLI 通道；否则检测图形会话，有会话则启动 PySide6 窗口加托盘，没有则降级 headless，在 stderr 写明原因与可用子命令并打印帮助后返回。显式设置 `CONSULT_HEADLESS=1` 可强制 headless。图形依赖缺失时返回 `2`。
