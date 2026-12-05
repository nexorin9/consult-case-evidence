"""ingest/normalize.py 的真实行为测试：口径留痕、单位透传、字段齐备、缺字段标注。"""

from __future__ import annotations

from consult_evidence.ingest.normalize import (
    normalize_diagnosis,
    normalize_emr,
    normalize_lis,
    normalize_procedure,
    normalize_ris,
    split_sections,
)
from consult_evidence.types import BASIS_NARRATED, BASIS_REPORTED, BASIS_SAMPLED

EMR_ROW = {
    "doc_id": "EMR-001",
    "patient_ref": "P10086",
    "visit_no": "V2024001",
    "source_type": "病程记录",
    "authored_at": "2024-01-05 09:30:00",
    "title": "首次病程记录",
    "body_text": "患者因胸闷就诊。\n  予心电监护。\n",
}

LIS_ROW = {
    "result_id": "LIS-001",
    "patient_ref": "P10086",
    "visit_no": "V2024001",
    "item_code": "GLU",
    "value": 5.6,
    "unit": "mg/dL",
    "sampled_at": "2024/01/05 07:10:00",
    "abnormal_flag": "N",
}

RIS_ROW = {
    "report_id": "RIS-001",
    "patient_ref": "P10086",
    "visit_no": "V2024001",
    "modality": "CT",
    "exam_no": "EX-2024-001",
    "body_text": "未见明显异常。\n建议随访。",
    "reported_at": "2024-01-05T15:00:00",
}


def test_split_sections_offsets_round_trip() -> None:
    text = "第一段内容。\n  第二段内容。\n\n末段。"
    triples = split_sections(text)
    assert len(triples) == 3
    assert all(text[start:end] == segment for segment, start, end in triples)
    assert triples[1][0] == "第二段内容。"
    assert triples[2][1] > triples[1][2]  # 空行没有产出一个假段


def test_emr_time_basis_and_sections() -> None:
    items = normalize_emr([EMR_ROW])
    assert len(items) == 1
    item = items[0]

    assert item.doc_id == "EMR-001"
    assert item.source == "EMR"
    assert item.patient_ref == "P10086"
    assert item.visit_no == "V2024001"
    assert item.source_type == "病程记录"
    assert item.title == "首次病程记录"
    assert item.body_text == EMR_ROW["body_text"]

    assert item.time is not None
    assert item.time.basis == BASIS_NARRATED
    assert item.time.source == "EMR"
    assert item.time.raw == "2024-01-05 09:30:00"  # 原值留痕
    assert item.time.value == "2024-01-05T09:30:00"  # 归一后可排序

    assert len(item.sections) == 2
    assert all(item.body_text[s.start:s.end] == s.text for s in item.sections)
    assert item.missing_fields == []
    assert item.fields["authored_at"] == EMR_ROW["authored_at"]


def test_lis_unit_passthrough_and_sampled_basis() -> None:
    items = normalize_lis([LIS_ROW])
    assert len(items) == 1
    item = items[0]

    assert item.doc_id == "LIS-001"
    assert item.source == "LIS"
    assert item.item_code == "GLU"
    assert item.value == "5.6"
    assert item.unit == "mg/dL"  # 原样透传，未换算成 mmol/L
    assert item.time is not None
    assert item.time.basis == BASIS_SAMPLED
    assert item.time.raw == "2024/01/05 07:10:00"
    assert item.time.value == "2024-01-05T07:10:00"
    assert item.fields["abnormal_flag"] == "N"
    assert item.missing_fields == []


def test_ris_reported_basis_and_sections() -> None:
    items = normalize_ris([RIS_ROW])
    assert len(items) == 1
    item = items[0]

    assert item.doc_id == "RIS-001"
    assert item.source == "RIS"
    assert item.title == "EX-2024-001"
    assert item.time is not None
    assert item.time.basis == BASIS_REPORTED
    assert item.time.raw == "2024-01-05T15:00:00"
    assert item.body_text == RIS_ROW["body_text"]
    assert len(item.sections) == 2
    assert all(item.body_text[s.start:s.end] == s.text for s in item.sections)
    assert item.missing_fields == []


def test_missing_fields_are_marked_not_defaulted() -> None:
    broken = {k: v for k, v in LIS_ROW.items() if k != "unit"}
    item = normalize_lis([broken])[0]
    assert "unit" in item.missing_fields
    assert item.unit == ""  # 不臆造单位值

    broken_ris = {k: v for k, v in RIS_ROW.items() if k != "reported_at"}
    ris_item = normalize_ris([broken_ris])[0]
    assert "reported_at" in ris_item.missing_fields
    assert ris_item.time is None  # 缺时间就不造时间点


def test_normalize_diagnosis_official_shape() -> None:
    entry = {
        "primary": {
            "diagnosis_name": "冠状动脉粥样硬化性心脏病",
            "code": "I25.1",
            "admission_condition": "有",
        },
        "others": [
            {
                "name": "高血压病3级",
                "diagnosis_code": "I10.x05",
                "admission_condition": "有",
            }
        ],
    }
    out = normalize_diagnosis(entry)

    assert set(out) == {"primary_diagnosis", "other_diagnoses"}
    primary = out["primary_diagnosis"]
    assert primary == {
        "name": "冠状动脉粥样硬化性心脏病",
        "diagnosis_code": "I25.1",
        "admission_condition": "有",
    }
    assert out["other_diagnoses"] == [
        {
            "name": "高血压病3级",
            "diagnosis_code": "I10.x05",  # 位数与值域原样保留
            "admission_condition": "有",
        }
    ]


def test_normalize_diagnosis_single_primary_from_flat_list() -> None:
    entry = {
        "diagnoses": [
            {"name": "次要诊断", "diagnosis_code": "Z99", "principal": False},
            {"name": "主要诊断", "diagnosis_code": "I25.1", "principal": True},
            {"name": "另一主诊", "diagnosis_code": "I10", "principal": True},
        ]
    }
    out = normalize_diagnosis(entry)
    assert out["primary_diagnosis"]["name"] == "主要诊断"  # 唯一主诊，取首个标记
    assert [d["name"] for d in out["other_diagnoses"]] == ["次要诊断", "另一主诊"]


def test_normalize_procedure_passthrough() -> None:
    entry = {
        "name": "冠状动脉造影术",
        "code": "45.0100",
        "date": "2024-01-06",
        "anesthesia": "局部麻醉",
        "operator": "王医师",
    }
    assert normalize_procedure(entry) == entry

    batch = normalize_procedure({"procedures": [entry]})
    assert batch == {"procedures": [entry]}
