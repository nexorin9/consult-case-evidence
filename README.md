# 会诊病例证据检索系统

> 输入一个就诊号，产出一条跨病历、检验、影像的可执行证据线：每条结论可点回原文段落，跨源时间口径冲突当场标出，人工逐条勾选后幂等提交为正式会诊申请。

会诊排期定下的那一晚，医务科会诊组织岗要在普通会诊 24 小时窗口前备齐材料。本工具常驻工位机系统托盘，双击图标打开取证窗口，输入就诊号后从院内病历、检验、影像三个系统取回资料，按统一时间口径排成一条竖向证据线。主持人逐条勾选、提交，申请进入会诊排期与签到流程。

渲染栈为 PySide6，交付形态是窗口加系统托盘的本地常驻进程，不部署院内服务器、不占对外端口。视觉基线是 `uis/UI_BASELINE.md`，令牌先行：颜色、字号、间距、圆角、动效先定义为语义令牌，界面只引用令牌名，不写裸色值；深色工位主题与四态、两档断点由令牌统一派生。检测到无图形会话时自动降级为 headless，并在 stderr 说明原因与可用子命令。

## 适用场景 / 目标岗位

| 岗位 | 触发时刻 | 现状做法 | 本产品给出 |
|---|---|---|---|
| 医务科会诊组织岗 | 机构内多学科会诊排期确定后，开会前一晚 | 在病历、检验、影像系统分别搜，按文件名与日期找，手拼时间轴 | 一条按统一时间口径排序的证据线，带待答问题清单与可提交的会诊申请 |
| 主诊医师 | 收到会诊申请，需要提前读懂病人近三年记录 | 逐份翻文档，判断这份说的是哪次事件 | 每条结论点开即见原文段落与出处，含 source、doc_id、offset、quote_hash |
| 参与科室医师 | 进场前快速了解病情 | 口头听讲，无可复核出处 | 同一条证据线，只读、按时序浏览 |
| 病案与质控人员 | 事后核查会诊单引用材料是否站得住 | 人工翻找引用痕迹 | 只增不改的检索审计链，导出只含指纹与脱敏摘要的审计包 |

岗位与触发窗口来自院内会诊制度原文：机构内多学科会诊由医疗管理部门组织，急会诊 10 分钟内到位、普通会诊 24 小时内完成，统一会诊单格式并将会诊情况记录在会诊单中。本产品因此把使用者定位为医务科会诊组织岗，把材料准备作为 24 小时窗口前的前置动作，把会诊单的证据附件作为出口载体。

## 能力要点

- 一条证据线替代多系统翻找：输入就诊号后自动取回三类材料，按统一时间口径排成时间轴，轴上每条挂来源角标，省掉分别搜、人工找、手拼时间轴、手工摘抄几步重复劳动。
- 每条结论都点得回原文：引用精确到字符区间 `[start, end)`，点开右侧面板可见等宽原文与出处标识，回查不过的条目不提供勾选框，提交按钮置灰并说明原因。
- 跨源时间口径冲突当场标出：同一指标不同单位、叙述时间早于采样时间、报告时间与叙述对不上，只陈述两侧取值与两侧出处，不替临床人员下判断。
- 提交前三道闸门：未勾选、引用回查不过、幂等键算不出，任一条不满足就提交不了，并指明卡在哪一条；模型无权触发提交。
- 确定性先行：字段相等判断、时间比较、偏移回查、指纹计算、幂等键生成、过滤谓词拼装、TTL 与截断规则全部由代码完成，不做成模型推理。
- 模型不可用也能继续用：语义归并不可用时退化为纯检索加模板化时间轴，显式标注语义归并不可用；模型完全不可达时只出按时间排序的原文清单，仍可人工勾选，绝不自动提交。
- 只落指纹不落患者明细：审计链与导出包只含引用片段的摘要指纹与脱敏摘要，不含姓名、住院号与原文正文。

## 快速开始

### 依赖

- Python 3.10 及以上。
- `PySide6` 负责窗口与托盘渲染；`httpx` 负责院内三读一写的出站客户端；`click` 提供运维通道；`python-dotenv` 读取 `.env`；`pytest` 用于验证。
- 一份含 `corpus/` 的 `domain/` 目录，仓库自带，制度要件判定会用到。
- 院内三个只读端点与一个写入端点的访问凭据，由环境变量注入，不写进代码。

### 安装

```bash
cd consult-case-evidence
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
```

### 配置

复制示例文件后按院内实际填写。`.env` 已被忽略规则排除，示例文件只有占位、不含任何密钥。

```bash
cp .env.example .env && chmod 600 .env
```

完整变量清单见 `.env.example` 与「关键配置项」表。凭据只报存在或缺失，任何命令都不打印密钥内容。

### 构建与验证

按下列顺序跑通：装依赖、配好 `.env`、启动桌面形态、看机器可读自检、重放一次检索、跑全量测试。

```bash
pip install -r requirements.txt
# 按 .env.example 配置 .env
python -m consult_evidence                         # 起托盘 + 窗口；无图形会话降级 headless
python -m consult_evidence doctor --json            # 机器可读自检
python -m consult_evidence replay --visit-no V0006-03
PYTHONPATH=src python3 -m pytest -q
```

合成夹具由脚本生成，种子固定为 42，产物落在 `data/fixtures/`：

```bash
python scripts/make_fixtures.py --out data/fixtures --patients 200 --docs 800
```

### 主命令速查

```bash
python -m consult_evidence doctor --json                       # 自检，输出端点与运行摘要 JSON
python -m consult_evidence replay --visit-no V0006-03           # 重放一次，全量落 reports/
python -m consult_evidence index --rebuild                      # 全量重建本地索引
python -m consult_evidence export --out reports/audit_package.jsonl
python -m consult_evidence evidence --topic consult_time_limit --out out
python -m consult_evidence topics
python -m consult_evidence gold
```

完整参数、默认值、退出码与 JSON 形状见 `docs/cli.md`。

## 命令 / API / 配置说明

### 关键配置项表

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `EMR_BASE_URL` / `EMR_API_TOKEN` | 空 | 院内病历系统地址与只读凭据 |
| `LIS_BASE_URL` / `LIS_API_TOKEN` | 空 | 院内检验系统地址与只读凭据 |
| `RIS_BASE_URL` / `RIS_API_TOKEN` | 空 | 院内影像系统地址与只读凭据 |
| `CONSULT_BASE_URL` / `CONSULT_API_TOKEN` | 空 | 院内会诊系统地址与写入凭据 |
| `MODEL_BASE_URL` / `MODEL_API_KEY` / `MODEL_NAME` | 空 | 院内自建推理端点，OpenAI 兼容协议；不配则降级为纯检索 |
| `MODEL_TIMEOUT` | `30` | 模型调用超时，单位秒 |
| `OPERATOR_ID` / `OPERATOR_ROLE` | 空 | 操作人与角色，取值 consult_organizer / attending / participant；角色缺失按最小权限处理 |
| `DOMAIN_ROOT` | 自动向上寻找 | 含 `corpus/` 的目录，制度要件判定的取数入口 |
| `INDEX_DIR` | `./data/index` | 本地索引目录，TTL 到期自动清理 |
| `INDEX_TTL_DAYS` | `30` | 索引条目保留天数 |
| `MAX_RESULTS_PER_QUERY` | `50` | 单次召回上限，超出截断并留告警 |
| `RRF_PENALTY` | `60` | 名次融合的惩罚常数 |
| `HYBRID_ALPHA` | `0.6` | 加权融合里词法一路的权重 |
| `CANDIDATE_BOOST` | `10` | 融合前的候选放大倍数 |
| `MAX_AGENT_ITERATIONS` | `20` | 多跳编排迭代上限 |
| `FOLLOWUP_HISTORY_TURNS` | `3` | 追问历史保留轮数 |

### CLI 子命令表

| 命令 | 用途 | 关键选项 |
|---|---|---|
| `doctor` | 自检端点、凭据位、语料、依赖 | `--strict`、`--json` |
| `index` | 三源记录写入本地 SQLite FTS5 | `--rebuild`、`--fixtures`、`--db` |
| `replay` | 重放一次检索，全量产物落盘 | `--visit-no`、`--fixtures`、`--out`、`--quiet` |
| `export` | 导出只含指纹与脱敏摘要的审计包 | `--chain`、`--out` |
| `evidence` | 制度要件判定，落 JSON 与 Markdown | `--topic`、`--query`、`--filter`、`--top-k`、`--out`、`--quiet` |
| `topics` | 列出制度要件与官方出处 | 无 |
| `gold` | 金标准夹具逐例对拍 | `--gold`、`--verbose` |

命令行是运维与排障通道，产品的主入口是桌面窗口加托盘。全部选项、默认值、退出码与 JSON 形状见 `docs/cli.md`。

### 错误与降级表

| 场景 | 表现 | 处理方式 |
|---|---|---|
| 院内真实端点 | 本轮不可得，无法实连生产系统 | 本轮交付正式接口规范 + 可调用出站客户端；协议字段逐项对齐规范，凭据位由环境变量注入 |
| 测试数据来源 | 验证用确定性合成夹具只存在于 `data/fixtures/` 与 `tests/fixtures/` | 这些夹具是本地协议替身，不是最终对接方式；上线前须按规范接入院内真实端点 |
| 向量一路未配端点 | 运行摘要写入 `VECTOR_DISABLED` 告警 | 降级为纯词法召回，证据仍按时间排序并带出处 |
| 模型不可达或超时 | 结构化输出不可解析时重试一次，仍失败则标注语义归并不可用 | 只出按时间排序的原文清单，人工仍可勾选；任何降级都不推进状态、不自动提交、不静默改写结论 |
| 托盘数字角标不支持 | 系统托盘能力探测为不支持 | 场次数写入 tooltip，并在窗口内补徽标与显式降级说明，不编造数字 |
| 过滤维度不认识 | 报错中止，退出码 1 | fail-closed，不放开成全院检索，并列出支持的维度 |
| 引用回查不过 | 该条不提供勾选框，提交按钮置灰 | 写明未定位条数与具体原因，修好引用后恢复 |
| 单源取数失败 | 时间轴对应位置留带原因的占位条 | 不是空白，不静默丢弃来源 |
| 写入被拒（4xx） | 不重试，状态停在待人工处理 | 报错并保留人工入口，不静默改数据 |

### 对接现有系统

| 方向 | 对端系统 | 方法与最小字段 | 凭据 |
|---|---|---|---|
| 读 | 院内病历系统 | `GET {EMR_BASE_URL}/api/v1/encounters/{visit_no}/documents?from=&to=` | `Authorization: Bearer $EMR_API_TOKEN` |
| 读 | 院内检验系统 | `GET {LIS_BASE_URL}/api/v1/results?patient_ref=&from=&to=` | `Authorization: Bearer $LIS_API_TOKEN` |
| 读 | 院内影像系统 | `GET {RIS_BASE_URL}/api/v1/imaging-reports?patient_ref=&from=&to=` | `Authorization: Bearer $RIS_API_TOKEN` |
| 写 | 院内会诊系统 | `POST {CONSULT_BASE_URL}/api/v1/consult-requests`，头带 `Idempotency-Key` | `Authorization: Bearer $CONSULT_API_TOKEN` |

提交体字段为 `patient_ref`、`visit_no`、`mdt_slot`、`chief_complaint`、`agenda[]`、`evidence_refs[]`，每条引用含 `source`、`doc_id`、`offset`、`quote_hash` 与 `claim`。幂等键只由就诊号、会诊场次与主诉算出，不含时间戳与重试次数；重复提交返回同一申请号，内容变更则生成修订版并保留前版。

## 典型场景

### 场景 1：会诊组织岗在开会前一晚备材料

岗位是医务科会诊组织岗，触发时刻是排期确定后、开会前一晚。面板路径：双击托盘图标打开窗口，在顶部就诊号框输入号码，点「取证」，时间轴出现后逐条勾选，最后点「提交会诊申请」。工具区回显 pull_emr 与命中条数，状态条给出取证条数、冲突数、网关状态与受理号。等价命令行一行：`python -m consult_evidence replay --visit-no V0006-03`。

### 场景 2：主诊医师进场前读懂近三年记录

岗位是主诊医师，触发时刻是收到会诊申请后、进场前。面板路径：从托盘菜单打开窗口，选中待会诊病人，按时间轴浏览，展开带冲突标记的条目看两侧取值，在底部追问框输入问题后回车，结论逐段追加并各带引用角标，点开即见原文。等价命令行一行：`python -m consult_evidence replay --visit-no V0006-03 --quiet`。

### 场景 3：一条引用对不上原文时挡住提交

岗位是会诊组织岗或质控人员，触发时刻是勾选复核阶段。面板路径：发现条目没有勾选框并标着未定位到原文，右侧面板给出定位失败原因，提交按钮保持置灰并写明还差几条，修好引用后按钮恢复可用。等价命令行一行：`python -m consult_evidence export --out reports/audit_package.jsonl`。

## 输出样例

产物按功能分批落在 `reports/` 与 `out/`，每类都有可机器核对的形状。

### 证据线（reports/evidence_line.json）

每条证据带结论、来源、字符区间、指纹、时间口径与选择状态。`status` 只能由人工勾选进入已确认，模型产出为草稿。

```json
{
  "claim": "HGB 109 mg/dL N",
  "source": "LIS",
  "doc_id": "LIS-00134",
  "offset": {"start": 0, "end": 15},
  "quote_hash": "743cf11b473833f364b8dc30586f11740bf0c8656d8f7f231811b1b652488a7e",
  "confidence": 0.7,
  "time": "2024-04-16T02:14:00",
  "time_basis": "sampled",
  "status": "confirmed",
  "selectable": true,
  "draft": false
}
```

### 时间轴与冲突（reports/timeline.json、reports/conflicts.json）

时间轴按归一时间升序排列，每条带时间口径标记与来源角标。冲突条目只陈述两侧取值与出处，不下临床判断。冲突检测在 30 个正例加 30 个对照上召回率 1.0、误报率 0.0，判定通过。

### 申请载荷与受理回执（reports/consult_request.json、reports/receipt.json）

申请携带勾选后的证据引用，回执给出申请号、受理时间与幂等键。真实对端回执由会诊系统写入端点返回。

```json
{"request_no": "REQ-51f2f716662f", "accepted_at": "2026-01-01T00:00:00+08:00", "status": "accepted", "idempotency_key": "51f2f716662f046ff9da188787cb96b32e954338bc2db08742a74cb76f93228b"}
```

### 运行摘要与检索评测实测数字（reports/）

| 报告 | 数据集 | 实测 | 阈值与判定 |
|---|---|---|---|
| recall_comparison.md | 32 条脱敏查询，种子 42 | 纯 BM25 命中率 1.0、MRR 1.0；混合命中率 1.0、MRR 1.0 | 混合不低于基线，判定混合≥基线 |
| scale_bench.md | 64 次检索，种子 42 | P50 与 P95 均小于 10 ms，top-10 命中率 1.0 | 阈值 P95 不超过 800 ms、top-10 命中率不低于 0.8，判定达标 |
| conflict_eval.md | 30 正例加 30 对照，种子 42 | 召回率 1.0，误报率 0.0 | 阈值召回率不低于 0.9、误报率不高于 0.05，判定通过 |

三份报告共用数据集 sha256 `7f8cb29d2aa53b61285c9864bde0f456c1d0ae3262b3bdaa04384bab74362772`，种子 42；同参重跑内容逐字节一致。运行摘要 `reports/run_summary.json` 记录真实命中条数、各源状态与告警码，不按有无响应记 0 或 1。

## 概念 / 实测对照

### 视觉目标

`docs/concepts/visual-target.md` 是结构化视觉目标卡，描述窗口的三态：自检待命态、首个可用瞬间、成形态。视觉基线 `uis/UI_BASELINE.md` 令牌先行，界面从上到下分为就诊号输入区、证据线列表、时间轴、引用面板、工具回显与追问框，宽屏三栏、窄屏两栏加引用覆盖层。状态标记坚持颜色、几何符号与文字三者齐全，不使用 emoji。

### 实测证据

下面四张是 `docs/screenshots/` 下真实运行截取的界面，不是设计稿。

![主界面三栏证据线视图](docs/screenshots/01_main_evidence_view.png)

![时间轴与跨源口径标注](docs/screenshots/02_timeline_conflicts.png)

![引用面板与原文回查回执](docs/screenshots/03_quote_receipt.png)

![窄屏两栏与引用覆盖层](docs/screenshots/04_narrow_layout.png)

诚实标注：视觉目标卡在左侧表示设计意图，上方四张实测截图在右侧表示真实运行；两者存在差距，例如托盘数字角标在不支持的系统上降级为 tooltip 加窗口徽标，而不是伪造一个数字角标。

## 架构与数据流

```
[EMR]  [LIS]  [RIS]  院内三源出站读，Bearer 凭据，字段按规范解析
   |      |      |
   +------+------+
          v
  +---------------------------+
  | 正文标准化 + 字段口径归一  |  标准段落 + 字符区间，时间口径留痕
  +---------------------------+
          v
  +---------------------------+
  | 本地索引 SQLite FTS5      |  结构化列 + 词法倒排，增量 upsert / TTL 清理
  +---------------------------+
          v
  +---------------------------+
  | 过滤谓词 + 混合召回 + 融合 |  fail-closed；候选放大 -> RRF -> alpha 加权 -> top-k
  +---------------------------+
          v
  +---------------------------+
  | 多跳编排 + 跨源归并 + 冲突 |  工具循环上限 20 轮 + 早停，语义不可用即降级
  +---------------------------+
          v
  +---------------------------+
  | 证据条目 + 时间轴 + 冲突   |  每条带 offset 与片段指纹，逐条可回查
  +---------------------------+
          v
   +---------+        +----------+
   | 桌面窗口 |        | 会诊系统  |
   | 人工勾选 |        | 幂等写入  |
   +----+----+        +----+-----+
        +---------------+
                v
        受理回执：申请号 + 受理时间
```

主入口 `python -m consult_evidence` 默认拉起托盘加窗口；检测到无图形会话则降级 headless，带子命令时走同进程运维通道。

### 关键不变量

- 幂等键与时间无关：只由就诊号、会诊场次与主诉算出，重复提交返回同一申请号。
- 过滤只收紧不放开：不认识的过滤维度直接报错中止召回，不会退化成全院检索。
- 模型不推进状态：归并与结论草稿都只是候选，已确认只能由人工勾选产生。
- 真实命中条数：审计与运行摘要里的条数等于实际返回条数，不按有无响应记 0 或 1。
- 失败可见：单源失败在时间轴留带原因的占位，引用回查不过的条目不给勾选框。
- 只落指纹：审计链与导出包只含片段指纹与脱敏摘要，不落姓名、住院号与原文正文。

## 安全与合规边界

- 只产出证据候选与结论草稿，一律由医务人员人工复核；不输出诊断或治疗建议，不代签，不自动推进任何业务状态。
- 会诊申请只能由会诊组织岗在窗口手动提交，模型没有任何途径触发出站写入。
- 审计链与导出包只落片段指纹与脱敏摘要，不落患者姓名、住院号与原文正文。
- 病历内容只在本机显示与本地索引中出现；送往模型端点的只有命中片段，模型端点由院内自行部署。
- 凭据全部来自环境变量，示例文件只放占位；代码与测试不连真实生产库。
- 角色缺失按最小权限处理，不放开任何集合；越权集合的检索请求被拒并记审计。

## 验收与自检

| 验收项 | 命令 | 期望结果 |
|---|---|---|
| 全量测试 | `PYTHONPATH=src python3 -m pytest -q` | 333 项全部通过 |
| 机器自检 | `python -m consult_evidence doctor --json` | 输出端点、模型、运行摘要与缺失变量清单，不打印密钥 |
| 重放一次 | `python -m consult_evidence replay --visit-no V0006-03` | 证据线、时间轴、冲突、申请、回执全落 reports/ |
| 构建夹具 | `python scripts/make_fixtures.py --out data/fixtures --patients 200 --docs 800` | 生成 200 患者 800 文档，种子 42，数据集指纹与报告一致 |
| 索引重建 | `python -m consult_evidence index --rebuild` | 全量重建本地索引，重复导入不产生重复记录 |
| 审计导出 | `python -m consult_evidence export --chain data/audit/chain.jsonl --out reports/audit_package.jsonl` | 导出包只含指纹与脱敏摘要 |
| 严格自检 | `python -m consult_evidence doctor --strict` | 配置缺失时非零退出并点名缺失变量 |
| 金标准对拍 | `python -m consult_evidence gold` | 夹具逐例通过，失败时非零退出 |

## 项目结构

```
consult-case-evidence/
├── README.md                  # 本文件：产品手册
├── qrcode.jpg                 # 关注区块配图
├── pyproject.toml             # 依赖、版本与命令入口定义
├── requirements.txt           # 运行时与测试依赖清单
├── .env.example               # 端点与凭据占位，不含密钥
├── src/consult_evidence/
│   ├── __main__.py            # 主入口：GUI / headless / CLI 分流
│   ├── cli.py                 # 运维子命令 group：doctor/index/replay/export/evidence/topics/gold
│   ├── config.py              # 环境变量配置与缺失项点名
│   ├── model_gateway.py       # 单一 OpenAI 兼容模型网关，业务层不耦合厂商 SDK
│   ├── patient_pipeline.py    # 患者证据线主流程与产物落盘
│   ├── pipeline.py            # 制度要件判定主流程
│   ├── ingest/                # 三源出站读与正文解析、标准化
│   ├── index/                 # SQLite FTS5 索引、结构化过滤、中文切词
│   ├── retrieval/             # BM25、向量、混合融合与排序召回
│   ├── agent/                 # 多跳编排工具循环与会话上下文
│   ├── merge/                 # 跨源归并、主索引歧义与冲突检测
│   ├── evidence/              # 证据模型、引用回查与要件判定
│   ├── writeback/             # 申请载荷组装与幂等写入
│   ├── audit/                 # 只增不改的审计链与策略门控
│   └── gui/                   # PySide6 窗口、托盘、时间轴、引用面板、主题令牌与事件契约
├── scripts/                   # 夹具生成、Fetch、召回与规模基准、冲突评测、截图采集
├── data/fixtures/             # 确定性合成夹具：emr/lis/ris/conflicts/queries
├── reports/                   # 重放产物与三份实测报告
├── fixtures/gold/             # 制度要件金标准夹具
├── tests/                     # 333 项单元与集成测试，含 tests/fixtures/ 协议替身
└── docs/
    ├── RUNBOOK.md             # 命令行操作说明
    ├── DESIGN.md              # 设计系统：令牌、四态、两档断点
    ├── cli.md                 # 完整 CLI 参考
    ├── concepts/              # 结构化视觉目标卡
    └── screenshots/           # 01 至 04 真实界面截图与终端回显
```

## License

MIT

---

## 关注我们

欢迎扫码关注公众号，获取项目更新与交流加群：

![关注我们](qrcode.jpg)