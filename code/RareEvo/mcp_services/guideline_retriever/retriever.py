# -*- coding: utf-8 -*-
"""指南条款级检索：混合检索 + 段落坐标定位。

「混合」= 向量语义召回 + 关键词/标准编码精确匹配。
标准编码（HPO/ORDO/ICD 编码）在语义检索里经常召不回，但对罕见病检索
往往是最强信号，必须显式加入。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

from .locator import EvidenceLocator, Locator

CODE_RE = re.compile(r"\b(ORPHA|OMIM|HP|ORDO|HPO|ICD-?1[01]|LOINC|ATC|MESH)[:\s]?([A-Za-z0-9\.\-]+)", re.I)


@dataclass
class Passage:
    doc_id: str
    doc_title: str
    chapter_path: str
    paragraph_index: int
    text: str
    score: float = 0.0
    evidence_id: str = ""
    matched_codes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        d = self.__dict__.copy()
        d["evidence_id"] = self.evidence_id or \
            EvidenceLocator.build_evidence_id(self.doc_id, self.paragraph_index)
        return d


class HybridRetriever:
    """向量召回 + 精确编码匹配 + Rerank 精排。"""

    def __init__(self, embed_fn=None, vector_index=None, rerank_fn=None,
                 locator: Optional[EvidenceLocator] = None):
        self.embed_fn = embed_fn
        self.vector_index = vector_index
        self.rerank_fn = rerank_fn
        self.locator = locator or EvidenceLocator()

        self.standard = {}
        for item in getattr(vector_index, "meta", ()):
            if item.get("layer") != "standard":
                continue
            fields = [s.strip() for s in item["text"].split("|")]
            if len(fields) < 7 or not re.fullmatch(r"HP:\d{7}", fields[1]):
                continue
            title = item.get("doc_title","")
            names = tuple(self._norm(s) for s in re.split(r"[（）()]", title) if len(s.strip()) >= 2)
            ids = re.findall(r"(?:ORPHA|OMIM|DECIPHER):\d+", item["text"])
            aliases = names + tuple(self._norm(s) for s in ids)
            terms = tuple(self._norm(s) for s in fields[1:4] if len(s.strip()) >= 2)
            self.standard.setdefault(aliases, []).append((terms, item))

    @staticmethod
    def _norm(s):
        return "".join(unicodedata.normalize("NFKC",s).casefold().split())

    @staticmethod
    def _passage(item):
        return Passage(doc_id=item["doc_id"], doc_title=item.get("doc_title",""),
                       chapter_path=item.get("chapter_path",""),
                       paragraph_index=item["paragraph_index"], text=item.get("text",""),
                       score=float(item.get("score",0)))

    def _anchored(self, query):
        q = self._norm(query)
        hits = []
        for aliases, rows in self.standard.items():
            names = [name for name in aliases if name and name in q and
                     (not name[-1].isdigit() or re.search(re.escape(name)+r"(?!\d)",q))]
            if not names:
                continue
            name = max(names,key=len)
            rest = q.replace(name, " ")
            for terms,item in rows:
                matches = [t for t in terms if t in rest]
                if matches:
                    p = self._passage(item)
                    p.matched_codes = [terms[0].upper()]
                    hits.append((len(name), max(map(len,matches)),p))
        hits.sort(key=lambda x:(-x[0],-x[1],x[2].doc_id,x[2].paragraph_index))
        return [p for _,_,p in hits]

    def retrieve(self, query: str, doc_types: Optional[Sequence[str]] = None,
                 top_k: int = 5, require_locator: bool = True) -> List[Passage]:
        """Fuse catalog row matches and dense results, retaining original coordinates."""
        if top_k <= 0 or not query.strip():
            return []
        layers = {"catalog":"standard","paper":"literature","case":"business"}
        allowed = {layers.get(s,s) for s in doc_types or ()}
        anchors = self._anchored(query) if not allowed or "standard" in allowed else []
        pool = []
        seen = {(p.doc_id,p.paragraph_index) for p in anchors}
        if self.embed_fn and self.vector_index is not None and len(anchors)<top_k:
            vec = self.embed_fn(query)
            for item in self.vector_index.search(vec, top_k*(25 if allowed else 5)):
                if allowed and item.get("layer") not in allowed:
                    continue
                key = (item["doc_id"],item.get("paragraph_index"))
                if key in seen or key[1] is None:
                    continue
                seen.add(key)
                pool.append(self._passage(item))
                if len(pool) >= top_k*5:
                    break
        if self.rerank_fn and pool:
            pool = self.rerank_fn(query,pool)
        codes = {a.upper()+":"+b.upper() for a,b in CODE_RE.findall(query)}
        for p in pool:
            p.matched_codes = sorted(c for c in codes if c in p.text.upper())
        pool.sort(key=lambda p:(-len(p.matched_codes),-p.score))
        # Rank score is not a probability. Exact two-field matches precede semantic hits.
        ceiling = max([p.score for p in pool]+[0.0])
        for i,p in enumerate(anchors):
            p.score = ceiling + 1.0/(i+1)
        return [p for p in anchors+pool if not require_locator or self._has_locator(p)][:top_k]

    def _has_locator(self, p: Passage) -> bool:
        if p.doc_id and p.paragraph_index is not None:
            return True
        return self.locator.resolve(
            EvidenceLocator.build_evidence_id(p.doc_id, p.paragraph_index)) is not None
