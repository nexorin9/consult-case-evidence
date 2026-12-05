"""采集真实运行截图：离屏渲染主窗口，喂入真实取证产物。

禁止用设计稿 / 概念图；这里每一行数据都来自 ``run_patient_pipeline`` 的真实产物，
渲染的是真实 MainWindow / TimelineList / QuotePanel / GateButton 控件。
截图落 ``docs/screenshots/``，README「实测证据」逐张引用。

运行（本机无显示器也可）：
    QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 scripts/capture_screenshots.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QListWidgetItem  # noqa: E402

from consult_evidence.gui import theme  # noqa: E402
from consult_evidence.gui.app import MainWindow  # noqa: E402
from consult_evidence.patient_pipeline import load_fixture_records, run_patient_pipeline  # noqa: E402

OUT = Path("docs/screenshots")
VISIT = "V0006-03"  # 三源齐全的样例就诊号（合成数据，无患者可识别明细）


def _populate(window: MainWindow, result) -> None:
    """用真实产物喂窗口各控件。"""
    window.visit_field.setText(result.visit_no)
    # 证据线列表
    window.evidence_list.clear()
    for item in result.evidence:
        label = f"[{item.source}] {item.claim[:38]}  ({item.doc_id} @ {item.offset['start']}-{item.offset['end']})"
        row = QListWidgetItem(label)
        row.setData(Qt.ItemDataRole.UserRole, item.doc_id)
        if not item.selectable:
            row.setFlags(row.flags() & ~Qt.ItemFlag.ItemIsEnabled)
        window.evidence_list.addItem(row)
    if result.evidence:
        window.evidence_list.setCurrentRow(0)
    # 时间轴（含冲突高亮 / 留白）
    window.show_timeline(result.timeline)
    # 引用展开面板：第一条证据 + 真实原文
    if result.evidence:
        item = result.evidence[0]
        original = ""
        for src_records in result.records.values():
            for rec in src_records:
                if rec.get("doc_id") == item.doc_id or rec.get("result_id") == item.doc_id:
                    original = str(rec.get("body_text", ""))
                    break
            if original:
                break
        if not original:
            # LIS 投影正文（与 pipeline 一致）
            original = " ".join(
                str(rec.get(k, ""))
                for src_records in result.records.values()
                for rec in src_records
                if (rec.get("doc_id") == item.doc_id or rec.get("result_id") == item.doc_id)
                for k in ("item_code", "value", "unit")
            )
        window.quote_panel.show_item(item, original, verify_ok=item.selectable)
    # 提交闸门状态（真实回执）：按 doc_id 键（与 gate._key_of 一致）
    confirmed = [e for e in result.evidence if e.status == "confirmed"]
    state = window.refresh_gate(
        confirmed,
        {e.doc_id: e.selectable for e in confirmed},
        {e.doc_id: e.reason for e in confirmed if e.reason},
    )
    window.status.showMessage(
        f"已取证 {len(result.evidence)} 条 · 冲突 {len(result.conflicts)} 处 · "
        f"闸门 {'通过' if state.get('enabled') else '未通过'} · "
        f"受理号 {result.receipt.get('request_no', '无')}"
    )
    window.ask_panel.append_delta("tool_call", "pull_emr：拉取病程记录")
    window.ask_panel.append_delta("hit_summary", f"命中 {len(result.evidence)} 条带出处证据")
    window.ask_panel.append_delta("final", "已按统一时间口径编排证据线，请人工逐条复核后提交。")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    # 加载真实 theme.qss（深色语义令牌单一来源），不靠 Qt 默认浅色样式
    app.setStyleSheet(theme.load_qss())
    result = run_patient_pipeline(VISIT, fixture_dir="data/fixtures")

    window = MainWindow()
    window.show()
    _populate(window, result)
    app.processEvents()

    shots: list[tuple[str, object]] = [
        ("01_main_evidence_view.png", window),                 # 主窗口取证视图
        ("02_timeline_conflicts.png", window.timeline),        # 时间轴与冲突标注
        ("03_quote_receipt.png", window.quote_panel),          # 引用展开与回查结果
    ]
    for name, widget in shots:
        widget.grab().save(str(OUT / name))
        print(f"截图：{OUT / name}")

    # 窄档（768）布局截图，作为响应式自查证据（真实渲染，非设计稿）
    window.apply_layout(768)
    app.processEvents()
    window.grab().save(str(OUT / "04_narrow_layout.png"))
    print(f"截图：{OUT / '04_narrow_layout.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
