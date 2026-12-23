# -*- coding: utf-8 -*-
"""RareEvo 数据接入层 · 第 4 步：PubMed 文献层抓取

用 NCBI E-utilities 检索罕见病主题文献，抽取标题/摘要/期刊/年份/PMID，
作为「文献层」知识库文档与证据锚点的 PMID 来源。

输出  data/raw/pubmed_rare_disease.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
UA = {"User-Agent": "RareEvo/0.1 (rare disease literature harvester)"}

# 检索式：罕见病主题 + 几个高频病种，覆盖诊断标准/表型/管理三类文献
QUERIES = [
    '("rare disease"[Title/Abstract] AND "diagnostic criteria"[Title/Abstract])',
    '("rare disease"[Title/Abstract] AND "phenotype"[Title/Abstract])',
    '("rare disease"[Title/Abstract] AND "consensus"[Title/Abstract])',
    '("rare disease"[Title/Abstract] AND "case report"[Title/Abstract])',
    '("rare disease"[Title/Abstract] AND "HPO"[Title/Abstract])',
    '("Behcet"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
    '("pulmonary hypertension"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
    '("osteogenesis imperfecta"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
    '("Wilson disease"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
    '("phenylketonuria"[Title/Abstract] AND "screening"[Title/Abstract])',
    '("Duchenne muscular dystrophy"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
    '("Marfan syndrome"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
    '("Alport syndrome"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
    '("Gaucher disease"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
    '("myelodysplastic syndrome"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
    '("systemic lupus erythematosus"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
    '("amyotrophic lateral sclerosis"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
    '("achondroplasia"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
    '("Prader-Willi syndrome"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
    '("Kawasaki disease"[Title/Abstract] AND "diagnosis"[Title/Abstract])',
]


def fetch(url: str, timeout: int = 90, retries: int = 4) -> bytes:
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:
            last = e
            time.sleep(2 * (i + 1))
    raise last


def esearch(term: str, retmax: int) -> list:
    url = (f"{EUTILS}/esearch.fcgi?db=pubmed&retmode=json&retmax={retmax}"
           f"&sort=relevance&term={urllib.parse.quote(term)}")
    d = json.loads(fetch(url).decode("utf-8"))
    return d.get("esearchresult", {}).get("idlist", [])


def efetch(pmids: list) -> list:
    url = (f"{EUTILS}/efetch.fcgi?db=pubmed&retmode=xml&rettype=abstract"
           f"&id={','.join(pmids)}")
    xml = fetch(url)
    root = ET.fromstring(xml)
    out = []
    for art in root.findall(".//PubmedArticle"):
        pmid = art.findtext(".//PMID", "")
        title = "".join(art.find(".//ArticleTitle").itertext()) \
            if art.find(".//ArticleTitle") is not None else ""
        abstract_parts = []
        for a in art.findall(".//Abstract/AbstractText"):
            label = a.get("Label") or a.get("NlmCategory") or ""
            txt = "".join(a.itertext()).strip()
            if txt:
                abstract_parts.append(f"{label}: {txt}" if label else txt)
        journal = art.findtext(".//Journal/Title", "") or ""
        year = art.findtext(".//JournalIssue/PubDate/Year", "") or \
            art.findtext(".//JournalIssue/PubDate/MedlineDate", "") or ""
        doi = ""
        for aid in art.findall(".//ArticleId"):
            if aid.get("IdType") == "doi":
                doi = (aid.text or "").strip()
        mesh = [m.text for m in art.findall(".//MeshHeading/DescriptorName") if m.text]
        if not title and not abstract_parts:
            continue
        out.append({
            "pmid": pmid, "title": title.strip(),
            "abstract": "\n".join(abstract_parts),
            "journal": journal.strip(), "year": str(year).strip()[:4],
            "doi": doi, "mesh": mesh[:8],
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/raw/pubmed_rare_disease.json")
    ap.add_argument("--per-query", type=int, default=40)
    args = ap.parse_args()

    seen, arts = set(), []
    for qi, q in enumerate(QUERIES):
        try:
            ids = esearch(q, args.per_query)
        except Exception as e:
            print(f"[{qi+1}/{len(QUERIES)}] esearch 失败: {str(e)[:60]}")
            continue
        new = [i for i in ids if i not in seen]
        seen.update(new)
        if not new:
            continue
        try:
            got = efetch(new)
        except Exception as e:
            print(f"[{qi+1}/{len(QUERIES)}] efetch 失败: {str(e)[:60]}")
            continue
        arts.extend(got)
        print(f"[{qi+1}/{len(QUERIES)}] {q[:52]:54s} +{len(got)} 累计 {len(arts)}",
              flush=True)
        time.sleep(0.4)

    # 去重
    uniq = {}
    for a in arts:
        uniq[a["pmid"]] = a
    arts = list(uniq.values())
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    json.dump(arts, open(args.out, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"\n共 {len(arts)} 篇 -> {args.out}")
    withabs = sum(1 for a in arts if len(a["abstract"]) > 200)
    print(f"其中含完整摘要 {withabs} 篇")


if __name__ == "__main__":
    main()
