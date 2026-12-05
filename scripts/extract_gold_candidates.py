#!/usr/bin/env python3
"""金标准候选条款抽取：把语料里相关的条款连同出处打印出来，供人工判读标注。

**这个脚本不产生标签**。它只做机械动作——按锚点词筛出候选条款、逐字复制正文、
给出文号 / 章节 / 字符偏移。判定「这条是不是依据」由人读原文后写进
``fixtures/gold/gold_cases.jsonl``；因此不会构成自证循环。

用法::

    PYTHONPATH=src python3 scripts/extract_gold_candidates.py --topic consult_time_limit
    PYTHONPATH=src python3 scripts/extract_gold_candidates.py --topic consult_time_limit --doc core_systems_18
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from consult_evidence.config import load_config  # noqa: E402
from consult_evidence.ingest.corpus import load_corpus  # noqa: E402
from consult_evidence.ingest.parsing import parse_document  # noqa: E402
from consult_evidence.rules.topics import get_topic  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="抽取金标准候选条款（不含标注）")
    parser.add_argument("--topic", required=True, help="制度要件 id")
    parser.add_argument("--doc", default=None, help="只看某个 doc_id")
    parser.add_argument("--limit", type=int, default=40, help="最多打印多少条")
    parser.add_argument("--json", action="store_true", help="输出 JSON 行（便于抄进夹具）")
    args = parser.parse_args()

    topic = get_topic(args.topic)
    config = load_config()
    domain_root = config.require_domain_root()
    corpus = load_corpus(domain_root)

    shown = 0
    for doc in corpus.documents:
        if args.doc and doc.doc_id != args.doc:
            continue
        parsed = parse_document(doc)
        for clause in parsed.clauses:
            if not any(anchor in clause.text for anchor in topic.anchor):
                continue
            shown += 1
            if shown > args.limit:
                print("…（超出 --limit，已截断）")
                return 0
            record = {
                "doc_id": doc.doc_id,
                "doc_no": doc.doc_no,
                "source_file": f"domain/{doc.rel_path}",
                "locator": clause.locator,
                "start": clause.start,
                "end": clause.end,
                "text": clause.text,
            }
            if args.json:
                print(json.dumps(record, ensure_ascii=False))
            else:
                print(f"[{doc.doc_id} · {doc.doc_no} · {clause.locator}]")
                print(f"  offset: [{clause.start}, {clause.end})")
                print(f"  {clause.text}")
                print()
    if shown == 0:
        print(f"没有命中锚点 {topic.anchor} 的条款（要件：{topic.name}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
