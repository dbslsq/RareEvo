# -*- coding: utf-8 -*-
"""phenotype_normalizer —— MCP 入口。工具：normalize_phenotype（只读）。"""
from __future__ import annotations

import os
from typing import Dict, List

from mcp.server.fastmcp import FastMCP

from .normalize import normalize
from .synonyms import SynonymIndex

mcp = FastMCP("phenotype-normalizer", host="0.0.0.0", port=8002)

_SYNONYMS = SynonymIndex()
_EMBED_FN = None
_VECTOR_INDEX = None
_LLM_SELECT = None


def configure(synonym_path: str = "", embed_fn=None, vector_index=None, llm_select=None) -> None:
    global _SYNONYMS, _EMBED_FN, _VECTOR_INDEX, _LLM_SELECT
    if synonym_path:
        _SYNONYMS = SynonymIndex.from_json(synonym_path)
    _EMBED_FN, _VECTOR_INDEX, _LLM_SELECT = embed_fn, vector_index, llm_select


@mcp.tool()
def normalize_phenotype(text: str, source_type: str = "chief_complaint",
                        top_k: int = 10) -> Dict:
    """将业务层自由文本映射到 HPO 标准概念空间。

    Args:
        text: 原始片段（主诉 / 现病史 / 检验异常描述 / 影像所见）
        source_type: chief_complaint / history / lab / imaging
        top_k: 返回候选数量上限
    """
    res = normalize(text, source_type, top_k=top_k,
                    synonyms=_SYNONYMS, embed_fn=_EMBED_FN,
                    vector_index=_VECTOR_INDEX, llm_select=_LLM_SELECT)
    return res.to_dict()


def main() -> None:
    """以包方式启动：保证 bootstrap 与工具共用同一个模块实例。"""
    from ..bootstrap import bootstrap_normalizer
    bootstrap_normalizer()
    print("phenotype_normalizer synonyms:", len(_SYNONYMS))
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
