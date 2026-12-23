# -*- coding: utf-8 -*-
"""RareEvo MCP 运行时装配：把真实数据 + 真实模型接到三个自研工具上。

每个 server 在 __main__ 里调用本模块的对应函数完成 configure()，
保证「工具层只声明契约、数据与模型在装配层注入」的解耦设计。

环境变量
  RAREEVO_ROOT        项目根目录（默认当前工作目录）
  KG_PATH             关系图谱（默认 artifacts/relations.jsonl）
  HPO_SYNONYMS        同义词索引（默认 data/processed/synonyms_hpo.json）
  KB_MANIFEST         知识库段落清单（默认 data/processed/kb/manifest.json）
  EMBED_BASE_URL      OpenAI 兼容向量/重排端点
  DEEPSEEK_API_KEY    LLM 闭集判别用
"""
from __future__ import annotations

import os
import sys

ROOT = os.environ.get("RAREEVO_ROOT", os.getcwd())
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_RUNTIME = None


def get_runtime(rebuild: bool = False):
    """进程内单例：首次调用构建向量索引，后续复用。"""
    global _RUNTIME
    if _RUNTIME is None:
        from mcp_services.runtime import build_runtime
        _RUNTIME = build_runtime(ROOT, rebuild=rebuild)
    return _RUNTIME


def bootstrap_kg():
    """rare_disease_kg：加载真实关系图谱。"""
    from mcp_services.rare_disease_kg.server import load_graph
    path = os.environ.get("KG_PATH", os.path.join(ROOT, "artifacts", "relations.jsonl"))
    n = load_graph(path)
    print(f"[bootstrap] rare_disease_kg: 载入 {n} 条关系边 <- {path}", flush=True)
    return n


def bootstrap_normalizer():
    """phenotype_normalizer：加载双语同义词 + 概念向量库 + LLM 闭集判别。"""
    from mcp_services.phenotype_normalizer.server import configure
    rt = get_runtime()
    syn = os.environ.get("HPO_SYNONYMS",
                         os.path.join(ROOT, "data", "processed", "synonyms_hpo.json"))
    configure(synonym_path=syn,
              embed_fn=rt["embed_fn"],
              vector_index=rt["concept_index"],
              llm_select=rt["llm_select"])
    print(f"[bootstrap] phenotype_normalizer: 同义词 {syn}，概念向量库已就绪", flush=True)


def bootstrap_retriever():
    """guideline_retriever：加载段落向量库 + 重排 + 证据坐标表。"""
    from mcp_services.guideline_retriever.server import configure
    rt = get_runtime()
    configure(embed_fn=rt["embed_fn"],
              vector_index=rt["kb_index"],
              rerank_fn=rt["rerank_fn"],
              metadata=rt["metadata"])
    print(f"[bootstrap] guideline_retriever: 段落向量库 "
          f"{len(rt['kb_index'].meta)} 段已就绪", flush=True)


BOOTSTRAPS = {
    "rare_disease_kg": bootstrap_kg,
    "phenotype_normalizer": bootstrap_normalizer,
    "guideline_retriever": bootstrap_retriever,
}
