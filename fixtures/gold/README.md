# 金标准夹具 · 会诊制度依据判定

> 一句话：**这 67 条判定结论是人工读官方原文判出来的**，正文逐字取自 `domain/` 真实语料，
> 每例写清来源文件与文号。脚本只负责搬运，不负责判断。

## 构成

| 项 | 数量 | 说明 |
|---|---|---|
| 总例数 | 67 | `gold_cases.jsonl`，一行一例 |
| 正样本 | 23 | 期望判定 `basis`（构成该要件的依据） |
| 负样本 | 44 | 期望判定 `adjacent` / `not_relevant` / `reject` / `no_evidence` |

负样本的四种形态：

| 期望值 | 含义 | 例数 |
|---|---|---|
| `adjacent` | 同主题但不构成依据（要素不全，或命中排除项） | 27 |
| `not_relevant` | 连主题锚点都没命中 | 11 |
| `reject` | 请求本身要被拒绝（未知过滤维度 → fail-closed 报错） | 4 |
| `no_evidence` | 该要件在本轮语料里判不出依据 | 1 |

## 谁定的标签、脚本做了什么

分工写在 `scripts/build_gold_fixture.py` 里，两件事分开：

- **脚本（机械动作）**：按 `doc_id` + 条款序号从 `domain/` 真实语料里**逐字复制**正文，
  取解析器给出的字符偏移，附上 `.meta.json` 里的文号、发文机关、来源 URL；
- **人（判断）**：读原文，写下 `expect`（期望判定）与 `note`（判读说明）。

脚本**不推导、不推断、不按规则生成标签**——所以这批夹具不是「用被测规则造出来的自证样本」。
对拍由 `tests/test_gold.py` 与 `python -m consult_evidence gold` 执行。

## 每例字段

```json
{"case_id": "G001", "kind": "positive", "类别": "正样本", "expect": "basis",
 "topic_id": "consult_time_limit",
 "clause_text": "2.按病情紧急程度，会诊分为急会诊和普通会诊。…",
 "source_doc_id": "core_systems_18", "source_doc_no": "国卫医发〔2018〕8号",
 "source_file": "domain/corpus/records/core_systems_18_医疗质量安全核心制度要点18项全文.txt",
 "source_locator": "三、会诊制度 / （二）基本要求 第27段",
 "start": 1331, "end": 1398,
 "note": "人工判读：写明「机构内急会诊 10 分钟内到位、普通会诊 24 小时内完成」…"}
```

- `start` / `end` 是**原文的字符偏移**：`source_file` 里 `[start, end)` 区间逐字等于 `clause_text`，
  对拍时会逐例回查校验（改了原文就报错，不会悄悄跟着变）。
- `expect` 取值：`basis` / `adjacent` / `not_relevant` / `reject` / `no_evidence`。

## 判读口径

| 判定 | 口径 |
|---|---|
| `basis` | 该要件的**全部必备要素**都在这段文字里，且没命中排除项 |
| `adjacent` | 命中主题锚点，但要素不全或命中排除项——**同主题，不能当依据** |
| `not_relevant` | 连主题锚点都没命中 |
| `reject` | 请求要报错中止（未知过滤维度） |
| `no_evidence` | 要件在本轮语料里找不到依据 |

要件与要素表在 `src/consult_evidence/rules/topics.py`，每条要件都带文号、条款位置与原文摘录。

## 三处人工复核记录（判错过，改了标签或口径）

对拍首轮跑出 5 例不符，逐条回原文看过，其中 3 例改了标注或口径、2 例改了产品行为：

1. `N006`（疑难病例讨论条款）初判 `adjacent`，重读原文确认全段没有「会诊」二字 → 改判 `not_relevant`。
2. `N035`（麻精印鉴卡条款）初判 `not_relevant`，重读原文确认含「麻醉药品」→ 改判 `adjacent`。
3. `G018`（处方审核组织管理条款）初判 `basis`，复核后认定「药学服务」不是**审核主体** →
   要件要素表收紧为只认「药师 / 药学专业技术人员」，该例改判 `adjacent`（正样本变负样本）。
4. `G016` / `G017`（处方审核主体条款）首轮没被端到端召回命中——根因是「处方」二字在语料里太常见，
   通用查询排在前面的都是《处方管理办法》的条款。改法：要件的官方出处已知（`source_doc_id`），
   召回阶段给出处文件加权（`SOURCE_DOC_BOOST`），出处文件之外的同主题条款仍进候选、标注为「全库检索」。
5. `N043`（应判不出）对应的是真实语料缺陷：卫医政发〔2010〕11号《病历书写基本规范》的 `.txt`
   在抓取阶段编码已损坏（5553 处替换字符），装载时按规则跳过，所以本轮查不到 8 小时 / 24 小时这类时限数值。

## 缺口与待补

- **待人工标注，缺口 4 例**：`critical_value_notify` 与 `critical_value_check` 两个要件，
  官方原文里各只有 2–3 条相关条款，已全部纳入；扩充需要新的官方文件，而不是造句子。
- **病历书写时限类条款待补录**：见上第 5 条，依据文件修好后（重新抓取并转码），
  `record_timing` 这条要件的数值要素可直接补进夹具。
- 本轮夹具只覆盖**制度依据层**；患者记录层（EMR / LIS / RIS）的金标准需要院内脱敏样本，
  按 spec.md 在后续任务接入。

## 复跑

```bash
PYTHONPATH=src python3 scripts/build_gold_fixture.py        # 重新落夹具（语料变了才需要）
PYTHONPATH=src python3 -m consult_evidence gold --verbose  # 逐例对拍
python3 -m pytest tests/test_gold.py -q                     # 断言式对拍
```
