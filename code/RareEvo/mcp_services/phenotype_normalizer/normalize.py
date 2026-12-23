# -*- coding: utf-8 -*-
"""表型归一化：三路信号融合（词典 / 向量 / LLM 闭集判别）。

与阶段一 schema_builder 同源，但服务运行时场景：输入是业务层自由文本，
输出是带极性与命中方式的 HPO 标准概念候选。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .negation import split_negation_and_degree
from .synonyms import SynonymIndex

W_DICT, W_VECTOR, W_LLM = 0.55, 0.25, 0.20


@dataclass
class Candidate:
    hpo_id: str
    label: str = ""
    span: str = ""
    polarity: str = "positive"
    degree: str = ""
    hit_method: str = "none"          # dict / vector / llm
    dict_hit: float = 0.0
    vector_sim: float = 0.0
    llm_conf: float = 0.0
    confidence: float = 0.0
    source_type: str = ""


@dataclass
class NormalizeResult:
    candidates: List[Candidate] = field(default_factory=list)
    negations: List[str] = field(default_factory=list)
    unmapped: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "candidates": [c.__dict__ for c in self.candidates],
            "negations": self.negations,
            "unmapped": self.unmapped,
        }


def fuse(c_dict: float, c_vec: float, c_llm: float) -> float:
    parts = [(W_DICT, c_dict), (W_VECTOR, c_vec), (W_LLM, c_llm)]
    tw = sum(w for w, v in parts if v > 0)
    return 0.0 if tw <= 0 else sum(w * v for w, v in parts if v > 0) / tw


def dict_match(seg: str, synonyms: SynonymIndex) -> List[Candidate]:
    """第一路：同义词词典精确匹配，命中即为强证据。"""
    out: Dict[str, Candidate] = {}
    for surface, entries in synonyms.index.items():
        if surface and surface in seg:
            for hpo_id, label, ctype in entries:
                c = out.get(hpo_id)
                if c is None:
                    c = Candidate(hpo_id=hpo_id, label=label, span=surface,
                                  hit_method="dict", dict_hit=1.0)
                    out[hpo_id] = c
                c.dict_hit = 1.0
    return list(out.values())


def vector_search(seg: str, embed_fn, index, top_k: int) -> List[Candidate]:
    """第二路：向量检索召回（HPO 概念向量库）。"""
    if embed_fn is None or index is None:
        return []
    vec = embed_fn(seg)
    out = []
    for hpo_id, sim in index.search(vec, top_k):
        out.append(Candidate(hpo_id=hpo_id, vector_sim=float(sim), hit_method="vector"))
    return out


def merge_candidates(*groups: Sequence[Candidate]) -> List[Candidate]:
    merged: Dict[str, Candidate] = {}
    for g in groups:
        for c in g:
            t = merged.get(c.hpo_id)
            if t is None:
                merged[c.hpo_id] = Candidate(**c.__dict__)
            else:
                t.dict_hit = max(t.dict_hit, c.dict_hit)
                t.vector_sim = max(t.vector_sim, c.vector_sim)
                if c.span and not t.span:
                    t.span = c.span
                if not t.label:
                    t.label = c.label
    return list(merged.values())


def normalize(text: str, source_type: str, top_k: int = 10,
              synonyms: Optional[SynonymIndex] = None,
              embed_fn=None, vector_index=None,
              llm_select: Optional[Callable[[str, List[str]], Dict[str, float]]] = None,
              ) -> NormalizeResult:
    """把自由文本映射到 HPO 标准概念空间。

    1) 先切分否定与程度修饰，避免「无发热」被抽成阳性
    2) 每段做三路信号召回 + LLM 闭集判别
    3) 融合置信度并保留极性
    """
    synonyms = synonyms or SynonymIndex()
    # 1) 否定与程度切分
    segments, negations = split_negation_and_degree(text)

    results: List[Candidate] = []
    unmapped: List[str] = []
    for seg in segments:
        if not seg.text.strip():
            continue
        # 2) 召回 + 判别
        cands = merge_candidates(
            dict_match(seg.text, synonyms),
            vector_search(seg.text, embed_fn, vector_index, top_k),
        )[:top_k]
        if not cands:
            unmapped.append(seg.text.strip()[:40])
            continue
        chosen = llm_select(seg.text, [c.hpo_id for c in cands]) if llm_select else {}
        for c in cands:
            c.llm_conf = float(chosen.get(c.hpo_id, 0.0))
            if c.llm_conf <= 0 and c.dict_hit <= 0:
                continue
            c.polarity = seg.polarity
            c.degree = seg.degree
            c.source_type = source_type
            c.confidence = fuse(c.dict_hit, c.vector_sim, c.llm_conf)
            results.append(c)

    results.sort(key=lambda x: -x.confidence)
    return NormalizeResult(candidates=results, negations=negations, unmapped=unmapped)
