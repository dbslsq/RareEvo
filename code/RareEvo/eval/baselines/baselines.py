# -*- coding: utf-8 -*-
"""对照基线实现（对应文档 1.4.4 的三种对照）。

B1 纯向量检索 RAG：直接向量召回 top-k 段落，交给 LLM 生成答案
B2 LLM 直接问答：不检索，直接问模型
B3 LLM 抽取 + 规则后处理：LLM 自由抽取三元组，再按规则过滤

三者与本项目三阶段流水线的对比，就是文档中 F1 0.31 / 0.44 / 0.63 的来源。
"""
from __future__ import annotations

import argparse
import json
from typing import Dict, List


def baseline_vector_rag(query: str, embed_fn, index, llm, top_k: int = 5) -> Dict:
    """B1：纯向量检索 RAG。"""
    passages = index.search(embed_fn(query), top_k)
    ctx = "\n\n".join(p.get("text", "") for p in passages)
    ans = llm.chat(messages=[
        {"role": "system", "content": "仅依据以下资料回答，资料未提及的内容不要编造。"},
        {"role": "user", "content": ctx + "\n\n问题：" + query}])
    return {"answer": ans, "passages": passages}


def baseline_direct_llm(query: str, llm) -> Dict:
    """B2：LLM 直接问答（无检索）。"""
    ans = llm.chat(messages=[{"role": "user", "content": query}])
    return {"answer": ans, "passages": []}


def baseline_llm_rule(query: str, llm, relation_whitelist: List[str]) -> Dict:
    """B3：LLM 自由抽取三元组 + 规则后处理（关系白名单 + 置信度阈值）。"""
    raw = llm.chat(messages=[{"role": "user", "content":
        "从文本中抽取 (疾病, 表型) 三元组，输出 JSON 数组。文本：\n" + query}])
    try:
        triples = json.loads(raw)
    except json.JSONDecodeError:
        triples = []
    kept = [t for t in triples if t.get("rel") in relation_whitelist
            and float(t.get("confidence", 0)) >= 0.5]
    return {"triples": kept, "dropped": len(triples) - len(kept)}
