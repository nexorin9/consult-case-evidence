#!/usr/bin/env python3
"""把人工标注表落成金标准夹具（JSONL）。

分工写死在这里，避免自证循环：

- **正文、字符偏移、文号、来源路径**：由脚本从 ``domain/`` 真实语料**逐字复制**
  （机械动作，不改一个字；偏移直接取解析器的字符区间，保证回查能对上）；
- **判定标签（``expect``）与判读说明（``note``）**：由人读原文后写在下面的表格里，
  脚本不推导、不推断、不按规则生成。

所以：脚本只搬运，人工负责判断。换语料后重跑本脚本，若某条原文变了，
金标准对拍会立刻报错，不会悄悄跟着变。

用法::

    PYTHONPATH=src python3 scripts/build_gold_fixture.py
    PYTHONPATH=src python3 scripts/build_gold_fixture.py --out fixtures/gold/gold_cases.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from consult_evidence.config import load_config  # noqa: E402
from consult_evidence.ingest.corpus import load_corpus  # noqa: E402
from consult_evidence.ingest.parsing import parse_document  # noqa: E402

# (case_id, kind, expect, topic_id, doc_id, clause_index, 人工判读说明)
CLAUSE_CASES: Tuple[Tuple[str, str, str, str, str, int, str], ...] = (
    # ---- 会诊时限 ------------------------------------------------------
    ("G001", "positive", "basis", "consult_time_limit", "core_systems_18", 27,
     "人工判读：写明「机构内急会诊 10 分钟内到位、普通会诊 24 小时内完成」，主体、时限、场景三个要素齐备，是该要件的依据。"),
    ("N001", "negative", "adjacent", "consult_time_limit", "core_systems_18", 26,
     "人工判读：这条讲会诊范围划分与组织主体，命中排除项「机构外」，不能当时限依据。"),
    ("N002", "negative", "adjacent", "consult_time_limit", "core_systems_18", 25,
     "人工判读：会诊的定义，没有时限要素。"),
    ("N003", "negative", "not_relevant", "consult_time_limit", "core_systems_18", 22,
     "人工判读：三级查房的查房周期里有「24 小时」，但与会诊无关，不能因为数字相同就算依据。"),
    ("N004", "negative", "not_relevant", "consult_time_limit", "core_systems_18", 54,
     "人工判读：抢救记录 6 小时内记入病历，时限口径与会诊无关。"),
    # ---- 会诊组织主体 --------------------------------------------------
    ("G002", "positive", "basis", "consult_organizer", "core_systems_18", 26,
     "人工判读：机构内多学科会诊由医疗管理部门组织——正是「谁组织」这一要件的依据。"),
    ("N005", "negative", "adjacent", "consult_organizer", "core_systems_18", 27,
     "人工判读：这条是时限条款，没有组织主体的表述。"),
    ("N006", "negative", "not_relevant", "consult_organizer", "core_systems_18", 47,
     "人工判读：疑难病例讨论也写「由科室或医疗管理部门组织开展讨论」，但通篇讲讨论、没有「会诊」二字，"
     "属不相关（复核时更正过一次：初判 adjacent，重读原文后确认 anchor 未命中）。"),
    ("N007", "negative", "not_relevant", "consult_organizer", "core_systems_18", 38,
     "人工判读：医院总值班制度，与会诊组织无关。"),
    # ---- 会诊单格式 ----------------------------------------------------
    ("G003", "positive", "basis", "consult_form", "core_systems_18", 28,
     "人工判读：明确统一会诊单格式及填写规范，是格式要件的依据。"),
    ("N008", "negative", "adjacent", "consult_form", "core_systems_18", 29,
     "人工判读：同在会诊制度里，但讲的是记录去向，不讲格式，不能当格式依据。"),
    ("N009", "negative", "not_relevant", "consult_form", "core_systems_18", 48,
     "人工判读：疑难病例讨论记录也要统一格式，但载体不是会诊单。"),
    # ---- 会诊记录去向 --------------------------------------------------
    ("G004", "positive", "basis", "consult_record", "core_systems_18", 29,
     "人工判读：会诊情况记在会诊单、会诊意见处置记在病程，载体与记录动作都齐备。"),
    ("N010", "negative", "adjacent", "consult_record", "core_systems_18", 28,
     "人工判读：会诊单格式条款，没有记录动作。"),
    ("N011", "negative", "not_relevant", "consult_record", "core_systems_18", 43,
     "人工判读：值班期间的诊疗活动记入病历，是病历不是病程，也不涉及会诊。"),
    # ---- 机构外会诊 ----------------------------------------------------
    ("G005", "positive", "basis", "consult_out_of_institution", "core_systems_18", 30,
     "人工判读：机构外会诊要遵照国家有关规定，范围与外部规定两个要素齐备。"),
    ("N012", "negative", "adjacent", "consult_out_of_institution", "core_systems_18", 26,
     "人工判读：出现「机构外会诊」但只是范围划分，没有讲外部规定。"),
    ("N013", "negative", "not_relevant", "consult_out_of_institution", "core_systems_18", 32,
     "人工判读：分级护理制度，与机构外会诊无关。"),
    # ---- 危急值报告 ----------------------------------------------------
    ("G006", "positive", "basis", "critical_value_report", "core_systems_18", 84,
     "人工判读：危急值报告具体管理流程与记录规范，是报告要件的依据。"),
    ("G007", "positive", "basis", "critical_value_report", "core_systems_18", 86,
     "人工判读：危急值报出前双人核对并签字，含报告与复核动作。"),
    ("G008", "positive", "basis", "critical_value_report", "core_systems_18", 87,
     "人工判读：外送标本危急值要建立可追溯的报告流程。"),
    ("G009", "positive", "basis", "critical_value_report", "core_systems_18", 89,
     "人工判读：危急值登记专册与模板，报告全流程可追溯。"),
    ("N014", "negative", "adjacent", "critical_value_report", "core_systems_18", 85,
     "人工判读：危急值清单怎么定，没有报告或复核动作。"),
    ("N015", "negative", "adjacent", "critical_value_report", "core_systems_18", 88,
     "人工判读：讲的是接收与通知，不是报告流程。"),
    ("N016", "negative", "not_relevant", "critical_value_report", "core_systems_18", 83,
     "人工判读：危急值报告制度的定义段，文字里没有「危急值」三字，不能算命中。"),
    # ---- 危急值通知到人 ------------------------------------------------
    ("G010", "positive", "basis", "critical_value_notify", "core_systems_18", 87,
     "人工判读：外送危急值要协商通知方式、确保及时接收，含通知动作。"),
    ("G011", "positive", "basis", "critical_value_notify", "core_systems_18", 88,
     "人工判读：接收危急值后立即通知相关医师，通知要素齐备。"),
    ("N017", "negative", "adjacent", "critical_value_notify", "core_systems_18", 84,
     "人工判读：报告流程条款，讲传递及时但没有通知动作。"),
    ("N018", "negative", "adjacent", "critical_value_notify", "core_systems_18", 85,
     "人工判读：危急值清单条款，与通知无关。"),
    # ---- 危急值双人核对 ------------------------------------------------
    ("G012", "positive", "basis", "critical_value_check", "core_systems_18", 86,
     "人工判读：报出前双人核对并签字确认，核对要素齐备。"),
    ("N019", "negative", "adjacent", "critical_value_check", "core_systems_18", 88,
     "人工判读：接收后记录、复读、确认，不是报出前双人核对。"),
    ("N020", "negative", "adjacent", "critical_value_check", "core_systems_18", 89,
     "人工判读：登记专册与模板，没有核对动作。"),
    # ---- 术前讨论与相关科室参与 ----------------------------------------
    ("G013", "positive", "basis", "pre_op_consult", "core_systems_18", 57,
     "人工判读：手术涉及多学科的应当邀请相关科室参与讨论，或事先完成相关学科的会诊。"),
    ("N021", "negative", "adjacent", "pre_op_consult", "core_systems_18", 56,
     "人工判读：术前讨论必须做、术者必须参加，没提邀请相关科室。"),
    ("N022", "negative", "adjacent", "pre_op_consult", "core_systems_18", 58,
     "人工判读：术后才能开医嘱、签知情同意书，与邀请相关科室无关。"),
    ("N023", "negative", "adjacent", "pre_op_consult", "core_systems_18", 59,
     "人工判读：术前讨论结论记入病历，没提相关科室参与。"),
    # ---- 特殊使用级抗菌药物会诊专家库 ----------------------------------
    ("G014", "positive", "basis", "special_antibiotic_consult", "core_systems_18", 99,
     "人工判读：建立全院特殊使用级抗菌药物会诊专家库，等级与专家库两个要素齐备。"),
    ("N024", "negative", "adjacent", "special_antibiotic_consult", "core_systems_18", 97,
     "人工判读：抗菌药物三级分类，只有等级没有专家库。"),
    ("N025", "negative", "adjacent", "special_antibiotic_consult", "core_systems_18", 98,
     "人工判读：分级目录与处方权限，不是会诊专家库。"),
    # ---- 抗菌药物分级目录与处方权限 ------------------------------------
    ("G015", "positive", "basis", "antibiotic_graded_catalog", "core_systems_18", 98,
     "人工判读：建立本机构抗菌药物分级管理目录和医师处方权限，要素齐备。"),
    ("N026", "negative", "adjacent", "antibiotic_graded_catalog", "core_systems_18", 97,
     "人工判读：三级分类的定义，没有目录也没有处方权限。"),
    ("N027", "negative", "adjacent", "antibiotic_graded_catalog", "core_systems_18", 100,
     "人工判读：遴选采购调剂的全流程，不含目录或处方权限。"),
    # ---- 处方审核主体 --------------------------------------------------
    ("G016", "positive", "basis", "rx_review", "rx_review_spec_full", 32,
     "人工判读：处方审核的主体是药学专业技术人员、动作是审核，定义条款齐备。"),
    ("G017", "positive", "basis", "rx_review", "rx_review_spec_full", 17,
     "人工判读：配备从事处方审核的药学专业技术人员、临床药师队伍建设，主体与动作齐备。"),
    ("G018", "negative", "adjacent", "rx_review", "rx_review_spec_full", 16,
     "人工判读：这条讲处方审核的组织管理与工作流程，没有写明审核主体（药师 / 药学专业技术人员），"
     "属同主题但非依据（复核时更正过一次：初判 basis，重读原文并复核要件要素表后改为 adjacent）。"),
    ("N028", "negative", "adjacent", "rx_review", "rx_review_spec_full", 35,
     "人工判读：未审核不得收费调配，讲的是闸口没讲审核主体。"),
    ("N029", "negative", "adjacent", "rx_review", "rx_review_spec_full", 33,
     "人工判读：审核的处方包括哪些形式，没有审核主体。"),
    ("N030", "negative", "adjacent", "rx_review", "rx_review_spec_full", 18,
     "人工判读：处方审核质量监测指标，没有审核主体。"),
    # ---- 智能审核三道防线 ----------------------------------------------
    ("G019", "positive", "basis", "smart_review_defense", "smart_review_briefing", 83,
     "人工判读：事前提醒、事中预警、事后监控的全流程防线，三段口径齐备。"),
    ("G020", "positive", "basis", "smart_review_defense", "smart_review_briefing", 53,
     "人工判读：加强事前提醒、事中审核、事后核查的全过程管理，三段口径齐备。"),
    ("G021", "positive", "basis", "smart_review_defense", "case_payment_mgmt_2025", 50,
     "人工判读：按病种付费智能审核和监控、推进事前提醒接入和应用，含主题与事前提醒。"),
    ("N031", "negative", "adjacent", "smart_review_defense", "smart_review_briefing", 97,
     "人工判读：讲智能审核监控的重要性与两库建设，没有三段口径。"),
    ("N032", "negative", "adjacent", "smart_review_defense", "smart_review_briefing", 94,
     "人工判读：提问两库内容，与三道防线无关。"),
    ("N033", "negative", "adjacent", "smart_review_defense", "hosp_fixed_mgmt_no2", 80,
     "人工判读：经办机构通过智能审核审核医疗费用，没有事前事中事后三段口径。"),
    # ---- 麻精处方专册登记与保存 ----------------------------------------
    ("G022", "positive", "basis", "narcotic_prescription_register", "narcotic_reg_442", 43,
     "人工判读：麻精处方专册登记、麻醉药品处方保存 3 年，登记与保存要素齐备。"),
    ("G023", "positive", "basis", "narcotic_prescription_register", "narcotic_reg_442", 44,
     "人工判读：同一条款并含及时报送处方信息，登记与保存要素齐备。"),
    ("N034", "negative", "not_relevant", "narcotic_prescription_register", "narcotic_reg_442", 126,
     "人工判读：第二类精神药品零售企业保存处方 2 年备查，主体不是麻醉药品处方。"),
    ("N035", "negative", "adjacent", "narcotic_prescription_register", "narcotic_reg_442", 133,
     "人工判读：印鉴卡与购用流程，主体里有「麻醉药品」但没有专册登记或保存年限，"
     "属同主题但非依据（复核时更正过一次：初判 not_relevant，重读原文后确认 anchor 命中）。"),
    # ---- 飞行检查不预先告知 --------------------------------------------
    ("G024", "positive", "basis", "flight_check_unannounced", "flycheck_mgmt_2023", 10,
     "人工判读：飞检是被检查对象不预先告知的现场监督检查，要素齐备。"),
    ("N036", "negative", "adjacent", "flight_check_unannounced", "flycheck_mgmt_2023", 26,
     "人工判读：双随机、一公开的年度检查方式，不是「不预先告知的现场检查」。"),
    ("N037", "negative", "adjacent", "flight_check_unannounced", "flycheck_mgmt_2023", 13,
     "人工判读：省级飞检组织与备案，没有检查方式表述。"),
    ("N038", "negative", "not_relevant", "flight_check_unannounced", "flycheck_mgmt_2023", 22,
     "人工判读：举报线索情形，文字里没有「飞行检查」。"),
)

# (case_id, kind, expect, request, 人工判读说明)
REQUEST_CASES: Tuple[Tuple[str, str, str, Dict[str, object], str], ...] = (
    ("N039", "negative", "reject", {"filters": {"ward": "心内科"}, "query": "会诊"},
     "人工判读：把科室当成过滤维度是常见误用——维度不认识必须报错中止，不能悄悄放宽成全库检索。"),
    ("N040", "negative", "reject", {"filters": {"dept": "心血管内科"}, "query": "会诊"},
     "人工判读：同上，dept 不在支持的维度里。"),
    ("N041", "negative", "reject", {"filters": {"visit_no": "ZY20260312001"}, "query": "会诊"},
     "人工判读：就诊号是患者层字段，制度依据检索没有这个维度；患者记录层由后续任务的出站读承担。"),
    ("N042", "negative", "reject", {"filters": {"doc_type": "会诊单"}, "query": "会诊"},
     "人工判读：doc_type 不在支持的维度里（文档类型要用 section 或 doc_no 表达）。"),
    ("N043", "negative", "no_evidence", {"topic_id": "record_timing"},
     "人工判读：卫医政发〔2010〕11号《病历书写基本规范》的正文在抓取阶段编码已损坏、装载时被跳过，"
     "本轮语料里查不到 8 小时 / 24 小时 / 48 小时这类时限数值，应判不出依据而不是硬凑一条。"),
)


def main() -> int:
    parser = argparse.ArgumentParser(description="把人工标注表落成金标准夹具")
    parser.add_argument("--out", default="fixtures/gold/gold_cases.jsonl", help="输出 JSONL 路径")
    args = parser.parse_args()

    config = load_config()
    corpus = load_corpus(config.require_domain_root())

    by_doc: Dict[str, Dict[int, object]] = {}
    for doc in corpus.documents:
        parsed = parse_document(doc)
        by_doc[doc.doc_id] = {clause.index: clause for clause in parsed.clauses}

    rows: List[Dict[str, object]] = []
    for case_id, kind, expect, topic_id, doc_id, clause_index, note in CLAUSE_CASES:
        doc = corpus.by_id(doc_id)
        if doc is None:
            raise SystemExit(f"{case_id}: 语料里没有文档 {doc_id}")
        clause = by_doc[doc_id].get(clause_index)
        if clause is None:
            raise SystemExit(f"{case_id}: {doc_id} 没有第 {clause_index} 段")
        rows.append(
            {
                "case_id": case_id,
                "kind": kind,
                "类别": "正样本" if kind == "positive" else "负样本",
                "expect": expect,
                "topic_id": topic_id,
                "clause_text": clause.text,
                "source_doc_id": doc_id,
                "source_doc_no": doc.doc_no,
                "source_file": f"domain/{doc.rel_path}",
                "source_locator": clause.locator,
                "start": clause.start,
                "end": clause.end,
                "note": note,
            }
        )

    for case_id, kind, expect, request, note in REQUEST_CASES:
        row = {
            "case_id": case_id,
            "kind": kind,
            "类别": "负样本",
            "expect": expect,
            "topic_id": str(request.get("topic_id") or ""),
            "clause_text": "",
            "source_doc_id": "",
            "source_doc_no": "",
            "source_file": "",
            "source_locator": "",
            "start": None,
            "end": None,
            "request": request,
            "note": note,
        }
        rows.append(row)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    positives = sum(1 for r in rows if r["kind"] == "positive")
    negatives = sum(1 for r in rows if r["kind"] == "negative")
    print(f"已写出 {len(rows)} 例：正样本 {positives} + 负样本 {negatives} → {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
