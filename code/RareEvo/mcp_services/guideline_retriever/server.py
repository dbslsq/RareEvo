# -*- coding: utf-8 -*-
"""guideline_retriever —— MCP 入口。工具：retrieve_clauses（只读）。"""
from __future__ import annotations

import os
from typing import Dict, List, Optional

from mcp.server.fastmcp import FastMCP

from .locator import EvidenceLocator
from .retriever import HybridRetriever, Passage

mcp = FastMCP("guideline-retriever", host="0.0.0.0", port=8003)

_RETRIEVER = HybridRetriever(locator=EvidenceLocator())


def configure(embed_fn=None, vector_index=None, rerank_fn=None,
              metadata: Optional[Dict] = None) -> None:
    global _RETRIEVER
    _RETRIEVER = HybridRetriever(embed_fn=embed_fn, vector_index=vector_index,
                                 rerank_fn=rerank_fn,
                                 locator=EvidenceLocator(metadata or {}))


@mcp.tool()
def retrieve_clauses(query: str, doc_types: Optional[List[str]] = None,
                     top_k: int = 5, require_locator: bool = True) -> Dict:
    """在知识库中定位指南/目录/文献的条款级片段。

    Args:
        query: 自然语言或结构化查询（如 "ORDO:0003053 确诊依据"）
        doc_types: guideline / consensus / paper / catalog，留空表示不限
        top_k: 返回条数
        require_locator: 是否强制要求可定位坐标（溯源场景应保持 True）
    """
    passages = _RETRIEVER.retrieve(query, doc_types=doc_types, top_k=top_k,
                                   require_locator=require_locator)
    return {"passages": [p.to_dict() for p in passages]}


def main() -> None:
    """以包方式启动：保证 bootstrap 与工具共用同一个模块实例。"""
    from ..bootstrap import bootstrap_retriever
    bootstrap_retriever()
    print("guideline_retriever listening on :8003")
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
