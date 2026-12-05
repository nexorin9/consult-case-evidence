# RUNBOOK · 会诊病例证据检索系统（命令行通道）

> **唯一入口**：`python3 -m consult_evidence`
> 本轮交付形态是**纯命令行**：不启动窗口、不起常驻托盘进程。
> 本文件是这份交付的**唯一操作说明**——命令、参数、默认值、输入样例、产物路径、
> 字段核对方式全在这里，README 只讲产品是什么。

---

## 0. 三句话说清这条命令干什么

输入一个**制度要件 id**（如 `consult_time_limit` 会诊时限）→ 在院内制度依据库里
检索并逐条做要件判定 → 落两份可打开的产物：一份 JSON（机器核对）、一份 Markdown（人读）。

依据每一条都带 **文号 + 条款原文 + 字符偏移 + sha256 指纹**，可以回查原文核对。

本轮这条主路径作用在**制度依据层**（`domain/corpus/` 的官方全文）；患者记录层
（EMR / LIS / RIS）按 `spec.md` 的出站协议在后续任务接入，本轮**没有**假装已接通院内接口。

---

## 1. 前置条件

### 依赖

| 组件 | 用途 | 本轮是否必需 |
|---|---|---|
| Python ≥ 3.10 | 运行时 | 必需 |
| `click` | 命令行入口 | 必需 |
| `httpx` | 后续任务的院内出站读 / 写 | 本轮不需要 |
| `python-dotenv` | 读取 `.env` | 可选（不读 `.env` 也能跑） |
| `pytest` | 跑测试 | 跑测试时需要 |

`requirements.txt` 里还列了 `PySide6`（后续任务的桌面形态用）。**本轮只跑命令行时不必装它**：

```bash
pip install click          # 只跑本轮命令行主干
pip install -r requirements.txt   # 装全套（含后续任务的 GUI 与出站客户端依赖）
```

### 语料

需要一份含 `corpus/` 的 `domain/` 目录。本仓库自带：`../../domain`（相对本项目目录）。
程序按 **显式参数 → `DOMAIN_ROOT` 环境变量 → 当前工作目录向上 → 包所在位置向上** 的顺序找它，
找到就直接用，找不到会报错并告诉你怎么配。

### 定位到项目目录

下面所有命令都在**项目目录**（`consult-case-evidence/`）里执行。

```bash
cd consult-case-evidence
```

---

## 2. 命令速查

| 命令 | 干什么 | 必需参数 |
|---|---|---|
| `python3 -m consult_evidence evidence` | 跑一次依据判定，落 JSON + Markdown | `--topic` |
| `python3 -m consult_evidence topics` | 列出全部制度要件与官方出处 | 无 |
| `python3 -m consult_evidence gold` | 把金标准夹具逐例对拍 | 无 |
| `python3 -m consult_evidence doctor` | 自检：语料、配置、依赖 | 无 |

没有 `PYTHONPATH=src` 也能跑的前提是**已安装本包**（`pip install -e .`）。
下文统一写 `PYTHONPATH=src` 形式，复制即可重跑，不依赖安装。

---

## 3. `evidence`：判定一次并落产物

```bash
PYTHONPATH=src python3 -m consult_evidence evidence --topic consult_time_limit --out out
```

### 参数与默认值

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--topic` / `-t` | **必填** | 制度要件 id，取值见 `topics` 子命令 |
| `--query` / `-q` | 要件自带候选词 | 自定义检索词；不填就用要件表里的候选词 |
| `--filter` / `-f` | 无（不筛） | 结构化过滤 `key=value`，**可重复**；多个值用逗号分隔（同一维度取「或」） |
| `--top-k` | `5` | 召回条数 |
| `--out` | `out` | 产物目录（不存在会自建） |
| `--quiet` | 关 | 只落产物，不打印回显 |

### 支持的过滤维度（维度名写错会**报错中止**，不会悄悄放宽成全库检索）

| 维度 | 含义 | 例子 |
|---|---|---|
| `doc_no` | 文号 | `--filter doc_no=国卫医发〔2018〕8号` |
| `doc_id` | 语料 id | `--filter doc_id=core_systems_18` |
| `category` | 语料分类 | `--filter category=records` |
| `issuer` | 发文机关 | `--filter issuer=国家卫生健康委` |
| `year` | 年份 | `--filter year=2018` |
| `section` | 章节标题（命中标题路径任一段） | `--filter section=会诊制度` |

维度之间是「且」。**不认识的维度直接报错退出（退出码 1）**，这是产品设计：
参考实现里未知的过滤条件会退化成「不过滤」，写错一个维度名，检索范围会悄悄放大到全院。

### 输入样例

**样例 A**：查「会诊时限」的官方依据（不带过滤）

```bash
PYTHONPATH=src python3 -m consult_evidence evidence --topic consult_time_limit --out out
```

**样例 B**：只看 18 项核心制度里「会诊制度」一章的前 3 条

```bash
PYTHONPATH=src python3 -m consult_evidence evidence \
  --topic consult_record \
  --filter doc_no=国卫医发〔2018〕8号 \
  --filter section=会诊制度 \
  --top-k 3 \
  --out out/filtered
```

**样例 C**：自定义检索词（覆盖要件自带候选词）

```bash
PYTHONPATH=src python3 -m consult_evidence evidence \
  --topic consult_time_limit \
  --query "会诊 24小时 完成" \
  --out out/custom
```

### 产物路径

| 产物 | 路径 | 谁看 |
|---|---|---|
| 证据线（机器可读） | `<out>/evidence_line.json` | 下游程序、对拍脚本 |
| 证据线（人读报告） | `<out>/evidence_line.md` | 人：直接打开看依据、覆盖度、边界条款 |

`<out>` 默认 `out/`（相对当前工作目录）。

### 产物字段怎么核对

`evidence_line.json` 顶层：

| 字段 | 含义 | 怎么核对 |
|---|---|---|
| `topic.id` / `topic.name` | 本次判定的制度要件 | 与 `--topic` 传入的一致 |
| `topic.citation` | 要件的官方出处（文号 + 条款位置） | 与 `topics` 子命令输出一致 |
| `topic.source_quote` | 要件所依据的原文摘录 | 在来源文件里能搜到这句话 |
| `query` | 实际用的检索词 | 与命令行 `--query` 或要件候选词一致 |
| `filters` | 实际生效的结构化过滤 | 与命令行 `--filter` 一致 |
| `corpus.documents` / `corpus.clauses` | 本次装载的语料规模 | 与 `doctor` 的「官方文件」数一致 |
| `corpus.skipped[]` | 被跳过的语料与原因 | 编码损坏的文件不应出现在依据里 |
| `verdict_summary` | 依据 / 边界 / 不相关的条数 | `basis` 就是要拿进会诊单的条数 |
| `coverage[]` | 逐要素覆盖情况 | `covered=false` 的要素就是本轮没查到的口径 |
| `hits[]` | 逐条命中 | 见下 |

`hits[]` 每条：

| 字段 | 含义 | 怎么核对 |
|---|---|---|
| `verdict` | `basis` / `adjacent` / `not_relevant` | 只有 `basis` 能进会诊单 |
| `reason` | 判定理由（缺哪个要素 / 命中哪个排除项） | 与 `missing_elements` / `excluded_by` 对得上 |
| `source.doc_no` / `source.issuer` / `source.source_url` | 出处 | 出处可追到官方原文 |
| `source.corpus_path` | 语料文件相对路径 | 文件真实存在于 `domain/` 下 |
| `offset.start` / `offset.end` | 原文的**字符偏移** | `source.corpus_path` 文件里 `[start, end)` 区间逐字等于 `clause_text` |
| `quote_hash` | 条款正文的 sha256 指纹 | 对原文重算 sha256 必须一致 |
| `quote_check.ok` / `quote_check.reason` | 出处回查结果 | 必须是 `ok=true`；不通过就不能引用 |
| `stage` | `要件出处文件` / `全库检索` | 官方出处文件里的条款优先 |

**一条依据的核对动作**（三步，缺一不可）：

1. 打开 `source.corpus_path`，跳到 `[offset.start, offset.end)`，看是不是 `clause_text`；
2. 用 `sha256sum` 重算这段正文的指纹，和 `quote_hash` 比；
3. 看 `verdict` 是不是 `basis`——`adjacent` 是「同主题但不能当依据」，别拿错条。

命令行就有这个核对：`quote_check.ok` 为真表示第 1、2 步已经过了。

---

## 4. `topics`：查有哪些制度要件

```bash
PYTHONPATH=src python3 -m consult_evidence topics
```

输出 `id  名称｜文号 + 条款位置`。本轮共 16 条要件，覆盖会诊制度（时限 / 组织 / 单据 / 记录 /
机构外）、危急值（报告 / 通知 / 核对）、术前讨论、抗菌药物分级、处方审核、智能审核三道防线、
飞行检查、麻精处方登记、病历书写时限（判不出依据，见金标准夹具说明）。

---

## 5. `gold`：金标准对拍（判定质量可证伪）

```bash
PYTHONPATH=src python3 -m consult_evidence gold            # 汇总
PYTHONPATH=src python3 -m consult_evidence gold --verbose  # 逐例
```

- 夹具：`fixtures/gold/gold_cases.jsonl`，**67 例**（正样本 23 + 负样本 44）；
- 每例写清来源文件与文号，负样本含「应判不出 / 应拒绝 / 应报错」；
- 判定不通过时**退出码非 0**，可直接挂 CI。

夹具的标注口径与人工复核记录见 `fixtures/gold/README.md`。

---

## 6. `doctor`：自检与修复提示

```bash
PYTHONPATH=src python3 -m consult_evidence doctor
```

分四块逐项报：

| 块 | 查什么 | 缺了怎么办 |
|---|---|---|
| 语料 | 语料根目录、官方文件数、跳过的文件与原因 | `DOMAIN_ROOT=/path/to/domain` 或在仓库根目录下运行 |
| 出站端点与凭据位 | `EMR / LIS / RIS / CONSULT` 的端点与令牌变量**存在 / 缺失**（不打印密钥） | 按提示在 `.env` 里补；本轮不阻塞 |
| 模型端点 | `MODEL_BASE_URL / MODEL_API_KEY / MODEL_NAME` 存在 / 缺失 | 不配则降级为纯检索，不影响依据判定 |
| 依赖 | `click / httpx / dotenv` 是否装 | 按提示 `pip install` |

`doctor --strict` 会在端点 / 模型配置缺失时也返回非零退出码。

---

## 7. 测试

```bash
python3 -m pytest -q                    # 全量
python3 -m pytest tests/test_gold.py -q # 只跑金标准对拍
```

---

## 8. 一次真实运行（完整回显）

**命令**（在本项目目录下）：

```bash
PYTHONPATH=src python3 -m consult_evidence evidence --topic consult_time_limit --out out
```

**回显**：

```text
制度要件：会诊时限（consult_time_limit）
要件出处：国卫医发〔2018〕8号 三、会诊制度（二）基本要求 第2项
检索词：会诊 10分钟 24小时 机构内 普通会诊
判定：构成依据 1 条 / 同主题但非依据 2 条 / 不相关 2 条
要素覆盖：3/3
依据 1. 国卫医发〔2018〕8号 · 三、会诊制度 / （二）基本要求 第27段｜sha256:33fefbaad0bd2c6d…｜回查通过
    原文：2.按病情紧急程度，会诊分为急会诊和普通会诊。机构内急会诊应当在会诊请求发出后10分钟内到位，普通会诊应当在会诊发出后24小时内完成。
产物：out/evidence_line.json
产物：out/evidence_line.md
```

**产物**（本次运行真实写出）：

```text
out/evidence_line.json
out/evidence_line.md
```

**核对**：打开 `out/evidence_line.md` 的「依据」一节，条款原文旁的偏移是
`[1331, 1398)`；在 `domain/corpus/records/core_systems_18_医疗质量安全核心制度要点18项全文.txt`
里截这一段重算 sha256，应等于 `33fefbaad0bd2c6d4749389dc64cf49a73604c56116fad2d1de175f1459bddce`。

---

## 9. 已知边界（本轮不装作已完成）

| 项 | 状态 |
|---|---|
| 患者记录层（EMR / LIS / RIS 出站读） | 未接入。协议与凭据位写在 `spec.md` / `.env.example`，代码由后续任务实现 |
| 会诊申请写回（`POST` + 幂等键） | 未实现。本轮产物是**依据线**，不是申请 |
| 模型语义归并（`ai_role=core`） | 未接入。本轮判定是确定性要件规则，不依赖模型 |
| 病历书写时限类条款 | 依据文件《病历书写基本规范》抓取时编码损坏，本轮判不出依据（见 `fixtures/gold/README.md`） |
