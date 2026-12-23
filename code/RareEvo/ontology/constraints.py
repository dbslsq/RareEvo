# -*- coding: utf-8 -*-
"""本体约束规则集：关系合法性、年龄分布冲突、互斥关系等。

约束是「可解释的硬规则」，与学习式打分互补：
学习模型给出候选排序，约束层负责剔除**逻辑上不可能**的边。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

# 六类关系及其合法起点/终点类型
RELATION_DOMAIN: Dict[str, Tuple[str, str]] = {
    "presents": ("Disease", "Phenotype"),
    "suggests": ("Phenotype", "Disease"),
    "diagnosed_by": ("Disease", "LabTest"),
    "treated_by": ("Disease", "Drug"),
    "managed_in": ("Disease", "Department"),
    "supported_by": ("Disease", "Phenotype"),
}


@dataclass
class Edge:
    src: str
    dst: str
    rel: str
    confidence: float = 1.0
    src_type: str = ""
    dst_type: str = ""
    evidence_ids: List[str] = None
    decided: bool = False


def check_type_constraint(e: Edge) -> bool:
    """关系两端类型必须落在本体定义的域/陪域内。"""
    dom = RELATION_DOMAIN.get(e.rel)
    if dom is None:
        return True
    return (not e.src_type or e.src_type == dom[0]) and \
           (not e.dst_type or e.dst_type == dom[1])


def check_age_conflict(e: Edge, age: Optional[float],
                       phenotype_age_range: Dict[str, Tuple[float, float]]) -> bool:
    """表型的典型发病年龄区间与患者年龄冲突时，关系不可信。

    例：「婴儿型 Pompe 病」不应出现在 40 岁患者的表型集合中。
    """
    if age is None or e.rel != "presents":
        return True
    rng = phenotype_age_range.get(e.dst)
    if rng is None:
        return True
    lo, hi = rng
    return lo - 5 <= age <= hi + 5


def check_mutual_exclusion(e: Edge, exclusive_pairs: Set[Tuple[str, str]],
                           phenotype_type: Dict[str, str]) -> bool:
    """互斥表型：同一疾病下不应同时出现（如「有肌力下降」与「肌力正常」）。"""
    if e.rel != "presents":
        return True
    for other in exclusive_pairs:
        if {e.src, e.dst} == {other[0], other[1]}:
            return False
    return True


DEFAULT_EXCLUSIVE_PAIRS: Set[Tuple[str, str]] = set()


class ConstraintSet:
    """约束集合：注册规则后统一过滤。"""

    def __init__(self, rules: Optional[List[Callable[[Edge], bool]]] = None):
        self.rules: List[Callable[[Edge], bool]] = rules or []

    @classmethod
    def default(cls) -> "ConstraintSet":
        return cls([check_type_constraint, check_mutual_exclusion])

    def add(self, rule: Callable[[Edge], bool]) -> None:
        self.rules.append(rule)

    def is_valid(self, e: Edge) -> bool:
        return all(rule(e) for rule in self.rules)

    def filter_violations(self, edges: Sequence[Edge]) -> List[int]:
        """返回未被违反约束的边在原列表中的下标。"""
        return [i for i, e in enumerate(edges) if self.is_valid(e)]
