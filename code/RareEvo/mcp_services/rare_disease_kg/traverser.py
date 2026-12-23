# -*- coding: utf-8 -*-
"""受约束多跳遍历器：关系白名单 + 置信度剪枝 + 证据锚点挂载。

白名单约束保证「问什么答什么」——例如诊断路径只允许
diagnosed_by / managed_in，不允许 presents，避免检索路径被无关关系带偏。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Set

from .graph_store import GraphStore, ProvenanceResolver
from .schemas import Edge, Node, SubGraph

# 六类关系的方向约定（与本体 Schema 一致）
RELATION_DOMAIN: Dict[str, Set[str]] = {
    "presents": {"Disease"},
    "suggests": {"Phenotype"},
    "diagnosed_by": {"Disease"},
    "treated_by": {"Disease"},
    "managed_in": {"Disease"},
    "supported_by": {"Disease", "Phenotype"},
}


def traverse(root_id: str, hop: int, relation_types: Sequence[str],
             min_confidence: float, with_provenance: bool,
             graph: GraphStore,
             provenance: Optional[ProvenanceResolver] = None) -> SubGraph:
    """受约束多跳遍历：关系白名单 + 置信度剪枝 + 证据锚点挂载。"""
    frontier: Set[str] = {root_id}
    visited: Set[str] = set()
    edges: List[Edge] = []
    paths: List[List[str]] = []
    white = set(relation_types)
    provenance = provenance or ProvenanceResolver()

    for _ in range(max(0, hop)):
        nxt: Set[str] = set()
        for node in frontier:
            for e in graph.out_edges(node):
                if white and e.rel not in white:        # 关系白名单
                    continue
                if e.confidence < min_confidence:       # 置信度剪枝
                    continue
                if with_provenance:
                    e.evidence_ids = provenance.resolve(e)   # 证据锚点解析
                edges.append(e)
                if e.dst not in visited:
                    nxt.add(e.dst)
                    paths.append([node, e.rel, e.dst])
        visited |= nxt
        frontier = nxt
        if not frontier:
            break

    nodes = [n for n in (graph.get_node(i) for i in visited | {root_id}) if n is not None]
    return SubGraph(nodes=nodes, edges=edges, paths=paths)


def reverse_reference(evidence_id: str, graph: GraphStore) -> List[Edge]:
    """反向引用查询：找出所有依赖某段指南证据的结论，支撑溯源场景 S4。"""
    return graph.edges_by_evidence(evidence_id)
