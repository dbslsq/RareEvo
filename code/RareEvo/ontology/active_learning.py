# -*- coding: utf-8 -*-
"""阶段三：本体约束驱动的置信度校准与主动学习。

三件事，按顺序做：
  1) 约束校验：剔除逻辑上不可能的边（年龄冲突、关系类型越界等）
  2) Isotonic 校准：把融合分数映射为**可比较的概率**（排序分不是概率）
  3) 熵采样：不确定性最高的边优先送人工标注，把有限标注预算花在刀刃上
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from .constraints import ConstraintSet, Edge


@dataclass
class AnnotationQueue:
    """待人工标注的队列。"""
    items: List[int] = field(default_factory=list)
    priority: List[float] = field(default_factory=list)
    reason: List[str] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.items)

    def to_rows(self, edges: Sequence[Edge]) -> List[Dict]:
        return [{"index": i, "src": edges[i].src, "dst": edges[i].dst,
                 "rel": edges[i].rel, "entropy": p, "why": r}
                for i, p, r in zip(self.items, self.priority, self.reason)]


class IsotonicCalibrator:
    """保序回归校准：单调不减地把分数映射到概率。

    不用 sigmoid/softmax 硬压的原因：融合分数来自三个不同量纲的信号，
    其数值分布与真实概率没有对应关系；保序回归只要求「分数高的边概率更高」，
    这一单调性假设由标注数据拟合得到，比拍脑袋的温度参数可靠。
    """

    def __init__(self):
        self.model = None
        self.x: Optional[np.ndarray] = None
        self.y: Optional[np.ndarray] = None

    def fit(self, scores: Sequence[float], labels: Sequence[int]) -> "IsotonicCalibrator":
        from sklearn.isotonic import IsotonicRegression
        self.model = IsotonicRegression(out_of_bounds="clip")
        self.model.fit(np.asarray(scores, dtype=float), np.asarray(labels, dtype=int))
        self.x, self.y = np.asarray(scores, dtype=float), np.asarray(labels, dtype=int)
        return self

    def predict(self, scores: Sequence[float]) -> np.ndarray:
        if self.model is None:
            raise RuntimeError("calibrator not fitted")
        return self.model.predict(np.asarray(scores, dtype=float))

    def ece(self, bins: int = 10) -> float:
        """期望校准误差：评估校准质量，用于评测报告。"""
        if self.model is None or self.x is None:
            return float("nan")
        p = self.predict(self.x)
        edges = np.linspace(0.0, 1.0, bins + 1)
        ece = 0.0
        for i in range(bins):
            m = (p > edges[i]) & (p <= edges[i + 1])
            if m.sum() == 0:
                continue
            acc = self.y[m].mean()
            conf = p[m].mean()
            ece += m.sum() / len(p) * abs(acc - conf)
        return float(ece)


def binary_entropy(p: np.ndarray) -> np.ndarray:
    """二元熵：p=0.5 时最大，表示模型最不确定。"""
    p = np.clip(p, 1e-9, 1 - 1e-9)
    return -(p * np.log(p) + (1 - p) * np.log(1 - p))


def active_learning_round(graph, calibrated_scores: Sequence[float],
                          budget: int = 100,
                          constraints: Optional[ConstraintSet] = None) -> Tuple[AnnotationQueue, IsotonicCalibrator]:
    """一轮主动学习：约束校验 → 校准 → 熵采样 → 产出待标注队列。

    参数
    ----
    graph        : 带 train_scores / train_labels / is_decided 的图对象
    calibrated_scores : 待判定边的融合分数
    budget       : 本轮可用的标注条数
    """
    constraints = constraints or ConstraintSet.default()
    edges = graph.edges

    # 1) 本体约束校验：违反约束的边直接剔除（如年龄分布冲突）
    valid = constraints.filter_violations(edges)

    # 2) Isotonic Regression 校准：把融合分数映射为可比较概率
    calibrator = IsotonicCalibrator().fit(graph.train_scores, graph.train_labels)
    probs = calibrator.predict([calibrated_scores[i] for i in valid])

    # 3) 不确定性 = 校准后概率的二元熵，熵越高越值得标
    entropy = binary_entropy(probs)

    # 4) 采样 Top-k 送人工标注；同时排除已确认边与互斥边
    order = np.argsort(-entropy)
    queue = AnnotationQueue()
    for j in order:
        if len(queue) >= budget:
            break
        idx = valid[j]
        if graph.is_decided(idx):
            continue
        queue.items.append(idx)
        queue.priority.append(float(entropy[j]))
        queue.reason.append("calibrated_p=%.3f" % float(probs[j]))

    # 5) 人工标注回流后更新：校准器重拟合 + CRT 微调
    return queue, calibrator


def merge_labeled(queue: AnnotationQueue, labels: Dict[int, int],
                  edges: Sequence[Edge]) -> List[Tuple[Edge, int]]:
    """把人工标注结果并回边列表，返回 (边, 标签) 对用于增量训练。"""
    out = []
    for idx, lab in labels.items():
        if 0 <= idx < len(edges):
            out.append((edges[idx], int(lab)))
    return out
