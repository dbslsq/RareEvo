# -*- coding: utf-8 -*-
"""图存储抽象层：读写、路径检索、反向引用。

默认提供内存实现（便于单测与演示）；接入 Neo4j / SQLite 时只需实现同样的
四个方法，图遍历器与 MCP 工具层不需要任何改动。
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, Iterable, List, Optional

from .schemas import Edge, Node


class GraphStore:
    """只读图存储接口。"""

    def get_node(self, node_id: str) -> Optional[Node]:
        raise NotImplementedError

    def out_edges(self, node_id: str) -> List[Edge]:
        raise NotImplementedError

    def in_edges(self, node_id: str) -> List[Edge]:
        raise NotImplementedError

    def edges_by_evidence(self, evidence_id: str) -> List[Edge]:
        raise NotImplementedError


class InMemoryGraphStore(GraphStore):
    """内存图实现：列表 + 邻接索引。"""

    def __init__(self):
        self._nodes: Dict[str, Node] = {}
        self._out: Dict[str, List[Edge]] = defaultdict(list)
        self._in: Dict[str, List[Edge]] = defaultdict(list)
        self._by_evidence: Dict[str, List[Edge]] = defaultdict(list)

    # ---- 写入 ----
    def add_node(self, node: Node) -> None:
        self._nodes[node.id] = node

    def add_edge(self, edge: Edge) -> None:
        self._out[edge.src].append(edge)
        self._in[edge.dst].append(edge)
        for ev in edge.evidence_ids:
            self._by_evidence[ev].append(edge)

    # ---- 读取 ----
    def get_node(self, node_id: str) -> Optional[Node]:
        return self._nodes.get(node_id)

    def out_edges(self, node_id: str) -> List[Edge]:
        return list(self._out.get(node_id, []))

    def in_edges(self, node_id: str) -> List[Edge]:
        return list(self._in.get(node_id, []))

    def edges_by_evidence(self, evidence_id: str) -> List[Edge]:
        """反向引用查询的数据来源：找出所有绑定该证据的关系边。"""
        return list(self._by_evidence.get(evidence_id, []))

    def nodes(self) -> Iterable[Node]:
        return self._nodes.values()


class ProvenanceResolver:
    """证据锚点解析：把关系边映射到可定位的证据坐标。"""

    def __init__(self, locator=None):
        self.locator = locator

    def resolve(self, edge: Edge) -> List[str]:
        if not edge.evidence_ids:
            return []
        if self.locator is None:
            return list(edge.evidence_ids)
        out = []
        for ev in edge.evidence_ids:
            loc = self.locator.resolve(ev)
            out.append(loc if loc else ev)
        return out
