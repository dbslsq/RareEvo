# -*- coding: utf-8 -*-
"""L3 评测：端到端（鉴别诊断智能体）。

指标：Top-1 / Top-3 正确率、证据完整率（结论是否带可定位证据）、
      平均检索轮数与端到端延迟。
"""
from __future__ import annotations

import argparse
import json
import os
import time
from typing import Dict, List


def load_jsonl(path: str) -> List[Dict]:
    with open(path, "r", encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def has_locatable_evidence(cand: Dict) -> bool:
    ev = cand.get("evidence") or []
    return any(e.get("doc_id") and type(e.get("paragraph_index")) is int and e["paragraph_index"] >= 0 for e in ev)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", default="reports/l3_e2e.json")
    ap.add_argument("--run", action="store_true", help="仅支持离线评分，禁止伪造在线调用")
    args = ap.parse_args()

    if args.run:
        ap.error("supply saved predictions; live Nexent invocation is not implemented")
    data = load_jsonl(args.input)
    if not data:
        ap.error("empty dataset")
    for i,row in enumerate(data,1):
        if not row.get("gold_disease_id") or not isinstance(row.get("candidates"),list):
            ap.error(f"row {i}: missing label or predictions")
        if any(not c.get("disease_id") for c in row["candidates"]):
            ap.error(f"row {i}: missing disease_id")
        if type(row.get("rounds")) is not int or row["rounds"]<0 or not isinstance(row.get("latency_ms"),(int,float)) or row["latency_ms"]<0:
            ap.error(f"row {i}: invalid timing")
    methods={r.get("method","external") for r in data}
    if len(methods)!=1:
        ap.error("mixed methods")
    top1 = top3 = evidence_complete = 0
    rounds, latencies = [], []
    for r in data:
        cands = r.get("candidates", [])
        gold = r.get("gold_disease_id")
        ids = [c["disease_id"] for c in cands]
        if ids[:1] == [gold]:
            top1 += 1
        if gold in ids[:3]:
            top3 += 1
        if cands and all(has_locatable_evidence(c) for c in cands):
            evidence_complete += 1
        rounds.append(int(r.get("rounds", 0)))
        latencies.append(float(r.get("latency_ms", 0.0)))

    n = max(1, len(data))
    res = {"method": methods.pop(), "queries": len(data),
           "top1_accuracy": round(top1 / n, 4),
           "top3_accuracy": round(top3 / n, 4),
           "evidence_complete_rate": round(evidence_complete / n, 4),
           "avg_rounds": round(sum(rounds) / n, 3),
           "avg_latency_ms": round(sum(latencies) / n, 5)}
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
