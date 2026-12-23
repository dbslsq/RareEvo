# -*- coding: utf-8 -*-
"""阶段一：本体先验引导的闭集抽取（Schema-guided Closed-set Extraction）。

核心思想：把 LLM 的任务从「自由生成实体」改为「在闭集内选择并归一化」。
输出天然可校验——每个实体都有唯一标准 ID 与原文 span，不存在同义混淆。

外部依赖（向量检索 / LLM 判别）通过参数注入，便于离线单测与线上替换：
    * vector_search  : EmbeddingIndex.search(text, top_k) -> [(concept_id, sim)]
    * llm_select     : ClosedSetSelector.select(text, candidates) -> {concept_id: (span, conf)}
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Protocol, Sequence, Tuple

# 三路信号融合权重：词典精确命中最强，向量次之，LLM 置信度用于消歧
W_DICT, W_VECTOR, W_LLM = 0.55, 0.25, 0.20


class VectorIndex(Protocol):
    def search(self, text: str, top_k: int) -> List[Tuple[str, float]]:
        ...


class ClosedSetSelector(Protocol):
    def select(self, text: str, candidates: Sequence[str]) -> Dict[str, Tuple[str, float]]:
        """返回 concept_id -> (原文 span, 置信度)。闭集外概念不可出现。"""


@dataclass
class SynonymEntry:
    concept_id: str
    surface: str          # 表层词
    concept_type: str     # Disease / Phenotype / ...
    aliases: List[str] = field(default_factory=list)


@dataclass
class EntityCandidate:
    concept_id: str
    concept_type: str
    span: str = ""
    start: int = -1
    end: int = -1
    dict_hit: float = 0.0     # 词典精确匹配信号
    vector_sim: float = 0.0   # 向量余弦相似度信号
    llm_conf: float = 0.0     # LLM 闭集判别信号
    confidence: float = 0.0   # 融合后的最终置信度
    polarity: str = "positive"  # positive / negative


@dataclass
class OntologySchema:
    """可热加载的本体 Schema：七类实体 + 同义词词典。"""
    concept_types: List[str]
    synonyms: Dict[str, List[SynonymEntry]]      # surface -> entries
    id2type: Dict[str, str]
    id2label: Dict[str, str]

    @classmethod
    def from_yaml(cls, path: str) -> "OntologySchema":
        import yaml
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f)
        syn: Dict[str, List[SynonymEntry]] = {}
        id2type, id2label = {}, {}
        for c in raw.get("concepts", []):
            cid, ctype = c["id"], c["type"]
            id2type[cid], id2label[cid] = ctype, c.get("label", cid)
            for surface in [c["label"]] + list(c.get("aliases", [])):
                syn.setdefault(surface, []).append(
                    SynonymEntry(cid, surface, ctype, list(c.get("aliases", []))))
        return cls(raw.get("concept_types", []), syn, id2type, id2label)


def fuse_scores(dict_hit: float, vector_sim: float, llm_conf: float) -> float:
    """三路信号加权融合。任一路缺失时按剩余权重归一化，避免系统性低估。"""
    parts = [(W_DICT, dict_hit), (W_VECTOR, vector_sim), (W_LLM, llm_conf)]
    total_w = sum(w for w, v in parts if v > 0)
    if total_w <= 0:
        return 0.0
    return sum(w * v for w, v in parts if v > 0) / total_w


def dict_match(text: str, schema: OntologySchema) -> List[EntityCandidate]:
    """第一路：HPO / ORDO 同义词词典精确匹配。命中即为强证据。"""
    hits: Dict[str, EntityCandidate] = {}
    for surface, entries in schema.synonyms.items():
        for m in re.finditer(re.escape(surface), text):
            for e in entries:
                cand = hits.get(e.concept_id)
                if cand is None:
                    cand = EntityCandidate(e.concept_id, e.concept_type,
                                           span=m.group(0), start=m.start(), end=m.end())
                    hits[e.concept_id] = cand
                # 同一概念多处命中取最长匹配
                if len(m.group(0)) > len(cand.span):
                    cand.span, cand.start, cand.end = m.group(0), m.start(), m.end()
                cand.dict_hit = 1.0
    return list(hits.values())


def vector_search(text: str, index: VectorIndex, top_k: int) -> List[EntityCandidate]:
    """第二路：向量检索召回候选概念（追求召回率）。"""
    out = []
    for cid, sim in index.search(text, top_k):
        out.append(EntityCandidate(cid, "", dict_hit=0.0, vector_sim=float(sim)))
    return out


def merge_candidates(*groups: Sequence[EntityCandidate]) -> List[EntityCandidate]:
    """按 concept_id 合并多路候选，保留各自信号强度。"""
    merged: Dict[str, EntityCandidate] = {}
    for group in groups:
        for c in group:
            tgt = merged.get(c.concept_id)
            if tgt is None:
                merged[c.concept_id] = EntityCandidate(**{**c.__dict__})
            else:
                tgt.dict_hit = max(tgt.dict_hit, c.dict_hit)
                tgt.vector_sim = max(tgt.vector_sim, c.vector_sim)
                if c.span and len(c.span) > len(tgt.span):
                    tgt.span, tgt.start, tgt.end = c.span, c.start, c.end
                tgt.concept_type = tgt.concept_type or c.concept_type
    return list(merged.values())


def extract_entities(text: str, schema: OntologySchema,
                     vector_index: VectorIndex | None = None,
                     selector: ClosedSetSelector | None = None,
                     top_k: int = 20) -> List[EntityCandidate]:
    """从自由文本中抽取本体实体，输出标准 ID + 原文 span + 三路置信度。

    1) 召回：同义词词典精确匹配 + 向量检索，两路合并去重
    2) 判别：把闭集候选 + 原文片段交给 LLM，只允许在闭集内选择
    3) 融合：词典命中权重最高，向量次之，LLM 置信度用于消歧
    """
    cands = merge_candidates(
        dict_match(text, schema),
        vector_search(text, vector_index, top_k) if vector_index else [],
    )
    cands = cands[:top_k]
    if not cands:
        return []

    verdicts: Dict[str, Tuple[str, float]] = {}
    if selector is not None:
        verdicts = selector.select(text, [c.concept_id for c in cands])

    out: List[EntityCandidate] = []
    for c in cands:
        span, conf = verdicts.get(c.concept_id, ("", 0.0))
        # 闭集判别为负时，仅当词典精确命中才保留（强证据兜底）
        if conf <= 0 and c.dict_hit <= 0:
            continue
        c.llm_conf = conf
        if span:
            c.span = span
        c.concept_type = c.concept_type or schema.id2type.get(c.concept_id, "")
        c.confidence = fuse_scores(c.dict_hit, c.vector_sim, c.llm_conf)
        out.append(c)
    out.sort(key=lambda x: -x.confidence)
    return out


class OpenAICompatibleSelector:
    """LLM 闭集判别器：约束输出 JSON，禁止输出闭集外概念。"""

    INSTRUCTION = ("从候选列表中选择文中确实被提及的实体，返回其 ID 与原文 span。"
                  "候选列表之外的概念一律不可输出。")

    def __init__(self, client, model: str = "DeepSeek-Chat", temperature: float = 0.0):
        self.client, self.model, self.temperature = client, model, temperature

    def select(self, text: str, candidates: Sequence[str]) -> Dict[str, Tuple[str, float]]:
        import json
        prompt = (f"{self.INSTRUCTION}\n"
                  f"候选列表: {json.dumps(list(candidates), ensure_ascii=False)}\n"
                  f"原文: {text}\n"
                  f'仅输出 JSON: {{"items":[{{"id":"...","span":"...","confidence":0.0}}]}}')
        raw = self.client.chat(
            model=self.model, temperature=self.temperature,
            messages=[{"role": "user", "content": prompt}])
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        allowed = set(candidates)
        out: Dict[str, Tuple[str, float]] = {}
        for it in data.get("items", []):
            cid = it.get("id")
            if cid in allowed:                       # 闭集约束：丢弃越界输出
                out[cid] = (it.get("span", ""), float(it.get("confidence", 0.0)))
        return out
