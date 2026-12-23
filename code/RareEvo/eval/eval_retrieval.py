# -*- coding: utf-8 -*-
"""L2 评测：检索质量（表型归一化 + 证据检索）。

指标：Top-1 / Top-5 命中率、MRR、证据定位准确率（返回坐标是否真落在标注段落上）。
"""
from __future__ import annotations

import argparse
import json
import os
from typing import Dict, List


def load_jsonl(path: str) -> List[Dict]:
    with open(path, "r", encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def mrr(ranked_ids: List[str], gold_ids: List[str]) -> float:
    gold = set(gold_ids)
    for i, x in enumerate(ranked_ids, 1):
        if x in gold:
            return 1.0 / i
    return 0.0


def hit(ranked_ids: List[str], gold_ids: List[str], k: int) -> float:
    return 1.0 if set(ranked_ids[:k]) & set(gold_ids) else 0.0


def locator_accuracy(records: List[Dict]) -> float:
    """证据定位准确率：返回的 (doc_id, paragraph_index) 是否等于标注坐标。"""
    ok = 0
    for r in records:
        retrieved = {(p.get("doc_id"), p.get("paragraph_index")) for p in r.get("retrieved", [])}
        gold = {(g["doc_id"], g["paragraph_index"]) for g in r.get("gold_passages", [])}
        if retrieved & gold:
            ok += 1
    return ok / len(records) if records else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, help="评测集 JSONL，每行一个 query")
    ap.add_argument("--output", default="reports/l2_retrieval.json")
    args = ap.parse_args()

    data = load_jsonl(args.input)
    if not data:
        ap.error("empty dataset")
    for i,r in enumerate(data,1):
        if not r.get("gold_hpo_ids") or not r.get("gold_passages"):
            ap.error(f"row {i}: missing annotations")
        if not isinstance(r.get("retrieved"),list) or not isinstance(r.get("candidates"),list):
            ap.error(f"row {i}: run collect_retrieval.py first")
        if any(not c.get("hpo_id") for c in r["candidates"]):
            ap.error(f"row {i}: missing hpo_id")
        for p in r["retrieved"]+r["gold_passages"]:
            if not p.get("doc_id") or type(p.get("paragraph_index")) is not int or p["paragraph_index"]<0:
                ap.error(f"row {i}: invalid passage")
    h1 = h5 = m = 0.0
    for r in data:
        ranked = [c["hpo_id"] for c in r["candidates"]]
        gold = r.get("gold_hpo_ids", [])
        h1 += hit(ranked, gold, 1)
        h5 += hit(ranked, gold, 5)
        m += mrr(ranked, gold)
    n = max(1, len(data))
    res = {"queries": len(data),
           "top1_hit_rate": round(h1 / n, 4),
           "top5_hit_rate": round(h5 / n, 4),
           "mrr": round(m / n, 4),
           "locator_accuracy": round(locator_accuracy(data), 4)}
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
