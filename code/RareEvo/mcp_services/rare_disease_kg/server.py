# -*- coding: utf-8 -*-
"""rare_disease_kg —— MCP 入口：工具注册与 Schema 声明。

工具：kg_query（受约束多跳遍历）、kg_reverse_refs（反向引用，支撑 S4 溯源）
声明：readOnlyHint=true, destructiveHint=false，全部只读、幂等、无副作用。
"""
from __future__ import annotations

import json
import os
from typing import Dict, List, Optional

from mcp.server.fastmcp import FastMCP

from .graph_store import InMemoryGraphStore, ProvenanceResolver
from .schemas import Edge, Node
from .traverser import reverse_reference, traverse

mcp = FastMCP("rare-disease-kg", host="0.0.0.0", port=8001)

_STORE = InMemoryGraphStore()
_PROVENANCE = ProvenanceResolver()


def load_graph(path: str = "artifacts/relations.jsonl") -> int:
    """从本体构建产物加载图谱。"""
    if not os.path.exists(path):
        return 0
    n = 0
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            src = Node(id=r["src"], label=r.get("src_label", ""), type=r.get("src_type", ""))
            dst = Node(id=r["dst"], label=r.get("dst_label", ""), type=r.get("dst_type", ""))
            _STORE.add_node(src)
            _STORE.add_node(dst)
            _STORE.add_edge(Edge(src=r["src"], dst=r["dst"], rel=r["rel"],
                                 confidence=r.get("confidence", 0.0),
                                 evidence_ids=r.get("evidence_ids", [])))
            n += 1
    return n


@mcp.tool()
def kg_query(entity_type: str, entity_id: str, relation_types: List[str],
             hop: int = 2, min_confidence: float = 0.3,
             with_provenance: bool = True) -> Dict:
    """在本体上执行受约束多跳遍历。

    Args:
        entity_type: 起点实体类型（Disease / Phenotype / LabTest / Drug / Department）
        entity_id: 起点实体标准 ID（如 ORDO:0003053）
        relation_types: 关系白名单，如 ["suggests","presents"]；空表示不限
        hop: 跳数上限，默认 2
        min_confidence: 置信度剪枝阈值
        with_provenance: 是否挂载证据锚点
    """
    sg = traverse(root_id=entity_id, hop=hop, relation_types=relation_types,
                  min_confidence=min_confidence, with_provenance=with_provenance,
                  graph=_STORE, provenance=_PROVENANCE)
    return sg.model_dump()


@mcp.tool()
def kg_reverse_refs(evidence_id: str) -> Dict:
    """反向引用查询：找出所有依赖某段指南证据的结论边，支撑决策溯源场景。

    Args:
        evidence_id: 证据锚点 ID（如 GDL-2019-CN-001#p12）
    """
    edges = reverse_reference(evidence_id, _STORE)
    return {"evidence_id": evidence_id,
            "edges": [e.model_dump() for e in edges]}


def main() -> None:
    """以包方式启动：保证 bootstrap 与工具共用同一个模块实例。"""
    from ..bootstrap import bootstrap_kg
    n = bootstrap_kg()
    print("rare_disease_kg loaded %d edges" % n)
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
