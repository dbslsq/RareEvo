# -*- coding: utf-8 -*-
"""L1 评测：本体构建（suggests 关系抽取）的Top-K 同源一致性曲线。

用法：
    python eval/eval_ontology.py --gold data/processed/gold.jsonl \
        --pred artifacts/relations.jsonl --budgets 100 --output reports/l1.csv
"""
from __future__ import annotations

import argparse
import json
import os
import random
from typing import Dict, List, Set, Tuple


def load_jsonl(path: str) -> List[Dict]:
    with open(path, "r", encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def prf(pred: Set[Tuple[str, str]], gold: Set[Tuple[str, str]]) -> Tuple[float, float, float]:
    tp = len(pred & gold)
    p = tp / len(pred) if pred else 0.0
    r = tp / len(gold) if gold else 0.0
    f1 = 2 * p * r / (p + r) if (p + r) else 0.0
    return p, r, f1


def budget_curve(gold: List[Dict], ranked: List[Dict],
                 budgets: List[int]) -> List[Dict]:
    """按置信度截断预测，输出预算-性能曲线。"""
    gold_pairs = {(g["disease_id"], g["phenotype_id"]) for g in gold}
    rows = []
    for b in budgets:
        pred = {(p["disease_id"], p["phenotype_id"]) for p in ranked[:b]}
        p, r, f1 = prf(pred, gold_pairs)
        rows.append({"budget": b, "precision": round(p, 4),
                     "recall": round(r, 4), "f1": round(f1, 4),
                     "predicted": len(pred), "gold": len(gold_pairs)})
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", required=True)
    ap.add_argument("--pred", required=True)
    ap.add_argument("--budgets", default="10,25,50,100,200")
    ap.add_argument("--output", default="reports/l1_topk.csv")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    random.seed(args.seed)   # 评测切分固定随机种子，保证可复现
    gold = load_jsonl(args.gold)
    if not gold:
        ap.error("empty gold")
    scope = {row["disease_id"] for row in gold}
    best = {}
    with open(args.pred, encoding="utf8") as src:
        for line in src:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("rel", "suggests") != "suggests":
                continue
            d = row.get("disease_id") or row.get("src")
            hp = row.get("phenotype_id") or row.get("dst")
            if not d or not hp:
                ap.error("missing disease/phenotype")
            if d in scope:
                best[d,hp] = max(best.get((d,hp),-1), float(row.get("confidence",0)))
    if not best:
        ap.error("no predictions in scope")
    ranked = [dict(disease_id=d,phenotype_id=h) for d,h in sorted(best,key=lambda p:(-best[p],p))]
    budgets = [int(b) for b in args.budgets.split(",")]

    if not budgets or min(budgets)<1:
        ap.error("top_k must be positive")
    rows = budget_curve(gold, ranked, sorted(set(budgets+[len(ranked)])))
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write("top_k,precision,recall,f1,predicted,gold\n")
        for r in rows:
            f.write("{budget},{precision},{recall},{f1},{predicted},{gold}\n".format(**r))
    print("== L1 本体构建评测 ==")
    for r in rows:
        print("top_k=%-5d P=%.3f R=%.3f F1=%.3f" % (r["budget"], r["precision"], r["recall"], r["f1"]))
    print("saved ->", args.output)


if __name__ == "__main__":
    main()
