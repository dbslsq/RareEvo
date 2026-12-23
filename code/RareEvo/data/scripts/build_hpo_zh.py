# -*- coding: utf-8 -*-
"""RareEvo 数据接入层 · 第 3 步：HPO 中文表型词表构建

HPO 官方本体只提供英文术语，而业务层是中文病历。为此用 DeepSeek-Chat 对
「高频表型术语」做批量中文术语对齐——这是**翻译/术语标准化**任务而非知识
生成任务，输出可逐条回溯到 HPO ID，人工抽样即可校验。

输入  artifacts/ontology/hpo_terms.jsonl + artifacts/relations.jsonl
输出  data/processed/hpo_zh.json   { "HP:0001945": {"zh": "发热", "syn": ["体温升高"]} }

环境变量： DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL / DEEPSEEK_MODEL
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from collections import Counter

API = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
KEY = os.environ.get("DEEPSEEK_API_KEY", "")

PROMPT = """你是医学术语标准化专家。下面给出 HPO（人类表型本体）的术语条目，
请为每个术语给出**简体中文标准名称**与**中文常用同义词**。

严格要求：
1. 只翻译/规范化术语本身，不要输出解释、病因、诊断建议。
2. 中文名用临床通用表述（如 HP:0001945 Fever → 发热；HP:0001252 Hypotonia → 肌张力低下）。
3. syn 给出 0-2 个真实存在的临床同义说法；没有就给空数组。
4. 只输出 JSON 对象，键是 HPO ID，值是 {"zh": "...", "syn": ["..."]}。

待处理术语（JSON 数组，元素形如 {"id":"HP:0001945","label":"Fever"}）：
"""


def call_deepseek(payload: dict, retries: int = 4) -> dict:
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(
                f"{API}/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {KEY}"},
            )
            with urllib.request.urlopen(req, timeout=120) as r:
                out = json.loads(r.read().decode("utf-8"))
            return out
        except Exception as e:
            last = e
            time.sleep(2 * (i + 1))
    raise last


def translate_batch(items: list) -> dict:
    payload = {
        "model": MODEL,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system",
             "content": "你是一个只输出 JSON 的医学术语标准化引擎。"},
            {"role": "user",
             "content": PROMPT + json.dumps(items, ensure_ascii=False)},
        ],
    }
    out = call_deepseek(payload)
    content = out["choices"][0]["message"]["content"]
    content = re.sub(r"^```(?:json)?|```$", "", content.strip(), flags=re.M)
    try:
        return json.loads(content)
    except Exception:
        m = re.search(r"\{.*\}", content, re.S)
        return json.loads(m.group(0)) if m else {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--top", type=int, default=2500, help="翻译覆盖的最高频表型个数")
    ap.add_argument("--batch", type=int, default=40)
    args = ap.parse_args()

    if not KEY:
        print("缺少 DEEPSEEK_API_KEY", file=sys.stderr)
        sys.exit(1)

    root = os.path.abspath(args.root)
    art = os.path.join(root, "artifacts")

    usage = Counter()
    with open(os.path.join(art, "relations.jsonl"), encoding="utf-8") as f:
        for line in f:
            usage[json.loads(line)["dst"]] += 1

    terms = {}
    with open(os.path.join(art, "ontology", "hpo_terms.jsonl"), encoding="utf-8") as f:
        for line in f:
            t = json.loads(line)
            terms[t["id"]] = t

    todo = [hid for hid, _ in usage.most_common(args.top) if hid in terms]
    print(f"待翻译表型 {len(todo)} 个（覆盖 {len(todo)}/{len(usage)} 个被引用表型，"
          f"覆盖边数 {sum(usage[h] for h in todo)}/{sum(usage.values())}）")

    out_path = os.path.join(root, "data", "processed", "hpo_zh.json")
    done = {}
    if os.path.exists(out_path):
        done = json.load(open(out_path, encoding="utf-8"))
        print(f"断点续跑，已有 {len(done)} 条")

    B = args.batch
    for s in range(0, len(todo), B):
        chunk = todo[s:s + B]
        items = [{"id": h, "label": terms[h]["label"]} for h in chunk
                 if h not in done]
        if not items:
            continue
        try:
            got = translate_batch(items)
        except Exception as e:
            print(f"  批次 {s//B} 失败: {str(e)[:80]}", flush=True)
            continue
        n = 0
        for it in items:
            v = got.get(it["id"])
            if isinstance(v, dict) and v.get("zh"):
                done[it["id"]] = {"zh": str(v["zh"]).strip(),
                                  "syn": [str(x).strip() for x in (v.get("syn") or [])
                                          if str(x).strip()][:3]}
                n += 1
        json.dump(done, open(out_path, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=0)
        print(f"  [{s+B}/{len(todo)}] 本批翻译 {n}/{len(items)} 累计 {len(done)}",
              flush=True)
        time.sleep(0.4)

    print(f"\n完成：{len(done)} 条 -> {out_path}")
    for h in list(done)[:6]:
        print("  ", h, terms[h]["label"], "->", done[h]["zh"], done[h]["syn"])


if __name__ == "__main__":
    main()
