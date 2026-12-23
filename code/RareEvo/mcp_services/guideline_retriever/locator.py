# -*- coding: utf-8 -*-
"""evidence_id 解析：文档 → 段落 → 字符偏移。

决策溯源的地基。没有可定位坐标的证据，溯源链就断了——1.4.1 第 (4) 类问题
正是「证据缺失时模型仍给出确定性结论」，本模块保证返回的每一段证据都能
反查到原文的确切位置。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional

EVIDENCE_RE = re.compile(r"^(?P<doc_id>[A-Za-z0-9\-]+)#(?P<para>\d+)(?:#(?P<off>\d+))?$")


@dataclass
class Locator:
    """段落级定位结果。"""
    doc_id: str
    doc_title: str
    chapter_path: str
    paragraph_index: int
    char_start: int
    char_end: int
    text: str = ""

    @property
    def evidence_id(self) -> str:
        return "%s#p%d" % (self.doc_id, self.paragraph_index)

    def to_dict(self) -> Dict:
        d = self.__dict__.copy()
        d["evidence_id"] = self.evidence_id
        return d


class EvidenceLocator:
    """把证据 ID 解析成可定位坐标。

    依赖知识库切片时保留的元数据（doc_id / doc_title / chapter_path /
    paragraph_index / char_offset）。
    """

    def __init__(self, metadata: Optional[Dict[str, Dict]] = None):
        # doc_id -> {doc_title, chapter_path, paragraphs: [...]}
        self.metadata = metadata or {}

    def add_document(self, doc_id: str, doc_title: str, chapter_path: str,
                     paragraphs: List[str]) -> None:
        self.metadata[doc_id] = {
            "doc_title": doc_title, "chapter_path": chapter_path,
            "paragraphs": paragraphs}

    def resolve(self, evidence_id: str) -> Optional[Locator]:
        m = EVIDENCE_RE.match(evidence_id)
        if not m:
            return None
        doc_id, para_idx = m.group("doc_id"), int(m.group("para"))
        doc = self.metadata.get(doc_id)
        if doc is None or para_idx >= len(doc["paragraphs"]):
            return None
        text = doc["paragraphs"][para_idx]
        return Locator(doc_id=doc_id, doc_title=doc["doc_title"],
                       chapter_path=doc["chapter_path"],
                       paragraph_index=para_idx, char_start=0,
                       char_end=len(text), text=text)

    @staticmethod
    def build_evidence_id(doc_id: str, paragraph_index: int) -> str:
        return "%s#p%d" % (doc_id, paragraph_index)
