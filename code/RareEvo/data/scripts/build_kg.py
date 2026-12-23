# -*- coding: utf-8 -*-
"""RareEvo 数据接入层 · 第 2 步：本体与关系图谱构建

输入
  data/raw/hp.obo                 HPO 本体（术语、同义词、is-a 层级）
  data/raw/phenotype.hpoa        HPO 疾病-表型人工标注（12900+ 罕见病，含 PMID 证据）
  data/processed/rare_disease_catalog.json  国家罕见病目录 207 种（中文名）

输出
  artifacts/ontology/hpo_terms.jsonl     表型节点
  artifacts/ontology/diseases.jsonl      疾病节点（英文名 + 中文名 + 目录编码）
  artifacts/relations.jsonl              关系边（带置信度与证据锚点）
  data/processed/kg_stats.json           统计（供文档「实测值」章节引用）

关系边 schema（与 mcp_services/rare_disease_kg/schemas.py 保持一致）
  {"src","src_type","src_label","rel","dst","dst_type","dst_label",
   "confidence","evidence_ids","stage","frequency","onset"}

证据锚点 evidence_id 形如  ev:HPOA:OMIM:619340:HP:0011097  —— 可反查回
phenotype.hpoa 原始行与 PMID 引用，实现「结论 → 原文段落」的双向可溯源。
"""
from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter, defaultdict

# ------------------------------------------------------------------ HPO OBO


def parse_hp_obo(path: str) -> dict:
    """解析 hp.obo：id / label / synonyms / is_a 父节点。"""
    terms = {}
    cur = None

    def flush():
        if cur and cur.get("id"):
            terms[cur["id"]] = cur

    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.rstrip("\n").rstrip("\r")
            if line.startswith("[") and line.endswith("]"):
                flush()                      # 上一段结束，落盘
                if line == "[Term]":
                    cur = {"id": "", "label": "", "synonyms": [], "parents": [],
                           "is_obsolete": False, "alt_ids": []}
                else:
                    cur = None
                continue
            if cur is None or ":" not in line:
                continue
            k, v = line.split(":", 1)
            v = v.strip()
            if k == "id":
                cur["id"] = v
            elif k == "name":
                cur["label"] = v
            elif k == "is_a":
                cur["parents"].append(v.split("!")[0].strip())
            elif k == "alt_id":
                cur["alt_ids"].append(v)
            elif k == "is_obsolete" and v == "true":
                cur["is_obsolete"] = True
            elif k == "synonym" and '"' in v:
                m = re.search(r'"([^"]*)"', v)
                if m and m.group(1) != cur.get("label"):
                    cur["synonyms"].append(m.group(1))
    flush()
    return terms


# ------------------------------------------------------------------ HPOA

HPOA_COLS = ["database_id", "disease_name", "qualifier", "hpo_id", "reference",
             "evidence", "onset", "frequency", "sex", "modifier", "aspect",
             "biocuration"]

# 表型关联强度（frequency）→ 先验置信度
FREQ_CONF = {
    "1/1": 0.99, "1/2": 0.85, "3/4": 0.70, "1/3": 0.60, "2/3": 0.60,
    "1/4": 0.50, "3/5": 0.50, "4/5": 0.50, "2/5": 0.45, "1/5": 0.40,
    "3/6": 0.42, "4/6": 0.42, "5/6": 0.42, "2/6": 0.38, "1/6": 0.35,
    "4/7": 0.40, "5/7": 0.40, "6/7": 0.40, "3/7": 0.38,
}
EVIDENCE_CONF = {"PCS": 0.06, "IEA": 0.0, "TAS": 0.04, "NAS": 0.02,
                 "IC": 0.03, "ISS": 0.02}


def parse_hpoa(path: str):
    """解析 phenotype.hpoa，返回 (edges, diseases)。"""
    edges = []
    diseases = {}
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 11:
                continue
            row = dict(zip(HPOA_COLS, parts + [""] * (12 - len(parts))))
            if row["aspect"] != "P":
                continue          # 只保留表型异常（P），丢弃基因（P）/疾病（D）
            q = row["qualifier"].strip().upper()
            if q in ("NOT", "EXCLUDED"):
                continue          # 否定/排除关联不做正向 suggests 边
            db = row["database_id"].strip()
            if not db:
                continue
            hpo = row["hpo_id"].strip()
            if not hpo:
                continue

            freq = row["frequency"].strip()
            conf = FREQ_CONF.get(freq, 0.55 if freq else 0.60)
            conf = min(0.99, max(0.05, conf + EVIDENCE_CONF.get(row["evidence"].strip(), 0.0)))

            ev_id = f"ev:HPOA:{db}:{hpo}"
            refs = [r.strip() for r in row["reference"].split(";") if r.strip()]
            edges.append({
                "src": db,
                "src_type": "Disease",
                "src_label": row["disease_name"].strip(),
                "rel": "suggests",
                "dst": hpo,
                "dst_type": "Phenotype",
                "dst_label": "",
                "confidence": round(conf, 3),
                "evidence_ids": [ev_id],
                "stage": "curated",          # 人工策展阶段（区别于 LLM 抽取阶段）
                "frequency": freq,
                "onset": row["onset"].strip(),
                "evidence_code": row["evidence"].strip(),
                "references": refs,
            })
            d = diseases.setdefault(db, {
                "id": db, "type": "Disease", "label": row["disease_name"].strip(),
                "n_edges": 0, "references": set(), "alt_labels": set(),
            })
            d["n_edges"] += 1
            d["references"].update(refs)
            if row["disease_name"].strip() != d["label"]:
                d["alt_labels"].add(row["disease_name"].strip())
    return edges, diseases


# ------------------------------------------------- 中文目录 ↔ 疾病对齐

def norm_en(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[\"'`(),\[\]]", "", s)
    s = re.sub(r"[^a-z0-9]+", "", s)
    return s


def match_catalog(catalog: dict, diseases: dict) -> dict:
    """把中文目录条目对齐到 hpoa 的英文疾病节点上。

    匹配策略（逐级降级，命中即止）：
      1. 人工别名表（目录英文名与 HPOA 命名体系差异较大时的显式映射）
      2. 英文名完全一致（规范化后）
      3. 英文名前 12 字符一致（处理 "病/综合征" 括注差异）
      4. token 集合 Jaccard ≥ 0.6
      5. difflib 相似度 ≥ 0.80
    """
    import difflib

    # 目录英文名 → HPOA 疾病名 的显式映射（目录命名与 HPOA 命名体系差异较大）
    # 值为一组候选名，按顺序取第一个命中者；命中同名的疾病节点取表型数最多者。
    ALIAS = {
        "21-hydroxyulase deficiency": [
            "Adrenal hyperplasia, congenital, due to 21-hydroxylase deficiency"],
        "general myathenic gravis": ["Myasthenia gravis"],
        "hepatolenticular degeneration（wilson disease）": ["Wilson disease"],
        "hereditary epidermolysis bullosa": [
            "Epidermolysis bullosa dystrophica, autosomal dominant"],
        "homocysteinemia": ["Homocystinuria, B6-responsive and nonresponsive types"],
        "inborn errors of bile acid synthesis": [
            "Bile acid synthesis defect, congenital, 1"],
        "primary combined immune deficiency": [
            "Severe combined immunodeficiency, autosomal recessive, T cell-deficient"],
        "primary hereditary dystonia": ["Dystonia 1, torsion, autosomal dominant"],
        "primary light chain amyloidosis": ["AL amyloidosis"],
        "severe myoclonic epilepsy in infancy（dravet syndrome）": [
            "Myoclonic epilepsy of infancy"],
        "sickle cell disease": ["Sickle cell anemia"],
        "anca-associated vasculitis": [
            "Granulomatosis with polyangiitis", "Microscopic polyangiitis",
            "Eosinophilic granulomatosis with polyangiitis"],
        "cryopyrin associated periodic syndrome/ nlrp3相关自身炎症性疾病": [
            "Familial cold inflammatory syndrome 1",
            "Familial cold autoinflammatory syndrome 2"],
        "gastroenteropancreatic neuroendocrine neoplasm": [
            "Neuroendocrine tumor of pancreas", "Neuroendocrine tumor of stomach"],
        "genetic hypoparathyroidism": ["Hypoparathyroidism, familial isolated"],
        "monogenic non-syndromic obesity": ["Lipodystrophy, familial partial, type 2"],
        "primary growth hormone deficiency": [
            "Growth hormone deficiency, isolated, type IA"],
        "transthyretin amyloidosis": ["Amyloidosis, hereditary, transthyretin-related"],
        "tumor-induced osteomalacia": ["Oncogenic osteomalacia"],
        "giant cell tumor of bone": ["Giant cell tumor of bone"],
        "hidradenitis suppurativa": ["Hidradenitis suppurativa"],
        "cutaneous t-cell lymphomas": ["Cutaneous T-cell lymphoma"],
        "epithelioid sarcoma": ["Epithelioid sarcoma"],
        "clear cell sarcoma of kidney": ["Clear cell sarcoma of kidney"],
        "cardic ion channelopathies": ["Cardiac ion channelopathy"],
        "congenital scoliosis": ["Congenital scoliosis"],
        "persistent pulmonary hypertension of the newborn": [
            "Persistent pulmonary hypertension of the newborn"],
        "recurrent pericarditis": ["Recurrent pericarditis"],
        "primary hereditary dystonia（肌张力不全）": ["Dystonia 1, torsion, autosomal dominant"],
    }

    # 候选名 → 疾病 id（同名多节点时取表型数最多者）
    alias_pool = defaultdict(list)
    for did, d in diseases.items():
        alias_pool[norm_en(d["label"])].append((d["n_edges"], did))
        for alt in d["alt_labels"]:
            alias_pool[norm_en(alt)].append((d["n_edges"], did))
    for k in alias_pool:
        alias_pool[k].sort(reverse=True)

    by_norm = {}
    for did, d in diseases.items():
        by_norm.setdefault(norm_en(d["label"]), []).append(did)
    for did, d in diseases.items():
        for alt in d["alt_labels"]:
            by_norm.setdefault(norm_en(alt), []).append(did)

    out = {}
    unmatched = []
    for item in catalog["diseases"]:
        en = item.get("name_en") or ""
        n = norm_en(en)
        cand = []

        # 1) 人工别名
        for k, cands in ALIAS.items():
            if norm_en(k) == n:
                for cn in cands:
                    hit = alias_pool.get(norm_en(cn))
                    if hit:
                        cand = [hit[0][1]]
                        break
                break

        # 2) 精确
        if not cand:
            cand = by_norm.get(n, [])

        # 3) 前缀
        if not cand and n:
            for k, v in by_norm.items():
                if len(k) >= 8 and (k.startswith(n[:12]) or n.startswith(k[:12])):
                    cand = v
                    break

        # 4) Jaccard
        if not cand and n:
            toks = set(re.findall(r"[a-z]{4,}", en.lower()))
            best, score = None, 0.0
            for did, d in diseases.items():
                dt = set(re.findall(r"[a-z]{4,}", d["label"].lower()))
                if not dt or not toks:
                    continue
                j = len(toks & dt) / len(toks | dt)
                if j > score:
                    best, score = did, j
            if score >= 0.6:
                cand = [best]

        # 5) difflib
        if not cand and n:
            keys = list(by_norm.keys())
            close = difflib.get_close_matches(n, keys, n=3, cutoff=0.80)
            if close:
                cand = by_norm[close[0]]

        if cand:
            out[cand[0]] = {
                "catalog_id": item["catalog_id"],
                "name_zh": item["name_zh"],
                "name_en": item["name_en"],
                "batch": item["batch"],
                "doc_no": item["doc_no"],
                "issued": item["issued"],
                "source_url": item["source_url"],
            }
        else:
            unmatched.append(item["name_zh"])
    return out, unmatched


# ------------------------------------------------------------------ 主流程

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--raw", default=None)
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    raw = args.raw or os.path.join(root, "data", "raw")
    proc = os.path.join(root, "data", "processed")
    art = os.path.join(root, "artifacts")
    os.makedirs(proc, exist_ok=True)
    os.makedirs(os.path.join(art, "ontology"), exist_ok=True)

    # 1) HPO 本体
    hp_path = os.path.join(raw, "hp.obo")
    print(f"[1/5] 解析 HPO 本体 {hp_path}")
    hpo = parse_hp_obo(hp_path)
    print(f"      术语 {len(hpo)} 条")
    with open(os.path.join(art, "ontology", "hpo_terms.jsonl"), "w",
              encoding="utf-8") as f:
        for tid, t in hpo.items():
            f.write(json.dumps({
                "id": tid, "type": "Phenotype", "label": t["label"],
                "synonyms": t["synonyms"], "parents": t["parents"],
                "is_obsolete": t["is_obsolete"],
            }, ensure_ascii=False) + "\n")

    # 2) 疾病-表型边
    hpoa_path = os.path.join(raw, "phenotype.hpoa")
    print(f"[2/5] 解析 HPOA {hpoa_path}")
    edges, diseases = parse_hpoa(hpoa_path)
    print(f"      边 {len(edges)} 条 / 疾病 {len(diseases)} 种")

    # 3) 中文目录对齐
    cat_path = os.path.join(proc, "rare_disease_catalog.json")
    catalog = json.load(open(cat_path, encoding="utf-8"))
    zh_map, unmatched = match_catalog(catalog, diseases)
    print(f"[3/5] 中文目录对齐：命中 {len(zh_map)} / {catalog['counts']['total']} "
          f"（未命中 {len(unmatched)}）")
    if unmatched:
        print("      未命中样例:", "、".join(unmatched[:8]))

    # 4) 写关系边
    for e in edges:
        t = hpo.get(e["dst"])
        if t:
            e["dst_label"] = t["label"]
        z = zh_map.get(e["src"])
        if z:
            e["src_label_zh"] = z["name_zh"]
    rel_path = os.path.join(art, "relations.jsonl")
    with open(rel_path, "w", encoding="utf-8") as f:
        for e in edges:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    print(f"[4/5] 关系边 -> {rel_path}")

    # 5) 写疾病节点
    dis_path = os.path.join(art, "ontology", "diseases.jsonl")
    with open(dis_path, "w", encoding="utf-8") as f:
        for did, d in sorted(diseases.items()):
            z = zh_map.get(did, {})
            rec = {
                "id": did, "type": "Disease", "label": d["label"],
                "label_zh": z.get("name_zh", ""),
                "catalog_id": z.get("catalog_id", ""),
                "name_en_catalog": z.get("name_en", ""),
                "batch": z.get("batch", ""),
                "doc_no": z.get("doc_no", ""),
                "source_url": z.get("source_url", ""),
                "n_phenotypes": d["n_edges"],
                "references": sorted(d["references"])[:50],
                "alt_labels": sorted(d["alt_labels"])[:10],
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # 统计
    hpo_used = Counter(e["dst"] for e in edges)
    freq_dist = Counter(e["frequency"] or "unspecified" for e in edges)
    ev_dist = Counter(e["evidence_code"] for e in edges)
    stats = {
        "hpo_terms": len(hpo),
        "hpo_terms_used": len(hpo_used),
        "diseases_total": len(diseases),
        "diseases_with_zh": len(zh_map),
        "catalog_total": catalog["counts"]["total"],
        "catalog_matched": len(zh_map),
        "catalog_unmatched": unmatched,
        "relations_total": len(edges),
        "relations_mean_confidence": round(
            sum(e["confidence"] for e in edges) / max(1, len(edges)), 4),
        "frequency_distribution": dict(freq_dist.most_common()),
        "evidence_code_distribution": dict(ev_dist.most_common()),
        "top_hpo": [{"hpo_id": h, "n": n, "label": hpo.get(h, {}).get("label", "")}
                    for h, n in hpo_used.most_common(30)],
        "sources": {
            "hpo_obo": "https://purl.obolibrary.org/obo/hp.obo",
            "phenotype_hpoa": "https://github.com/obophenotype/human-phenotype-ontology"
                              "/releases/latest/download/phenotype.hpoa",
            "catalog_first": "https://www.gov.cn/gongbao/content/2018/content_5338244.htm",
            "catalog_second": "https://www.gov.cn/zhengce/zhengceku/202309/"
                               "P020260429440050482485.doc",
        },
    }
    with open(os.path.join(proc, "kg_stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=1)

    print(f"[5/5] 统计 -> {os.path.join(proc, 'kg_stats.json')}")
    print(json.dumps({k: v for k, v in stats.items()
                      if k not in ("catalog_unmatched", "top_hpo",
                                   "frequency_distribution",
                                   "evidence_code_distribution")},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
