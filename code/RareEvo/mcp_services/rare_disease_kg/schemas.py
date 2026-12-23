# -*- coding: utf-8 -*-
"""rare_disease_kg 的出参结构（MCP 工具的结构化返回契约）。"""
from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class Node(BaseModel):
    id: str
    label: str = ""
    type: str = ""
    level_path: Optional[List[str]] = Field(default=None, description="层级路径，如 ['罕见病','代谢病']")
    standard_anchor: Optional[str] = Field(default=None, description="ORDO / HPO / ICD-10 等标准锚点")


class Edge(BaseModel):
    src: str
    dst: str
    rel: str
    confidence: float = 0.0
    evidence_ids: List[str] = Field(default_factory=list)


class SubGraph(BaseModel):
    nodes: List[Node] = Field(default_factory=list)
    edges: List[Edge] = Field(default_factory=list)
    paths: List[List[str]] = Field(default_factory=list, description="命中的路径，便于展示推理链")


class ReverseRefs(BaseModel):
    evidence_id: str
    edges: List[Edge] = Field(default_factory=list, description="依赖该证据的全部关系边")
