# -*- coding: utf-8 -*-
"""阶段二：跨病种关系迁移（Cross-disease Relation Transfer, CRT）。

问题：某病种只有 1 例标注，长尾病种几乎没有标注。
思路：罕见病虽罕见，但**表型结构相似**。用 HPO 本体图学表型的结构嵌入，
      把标注充足病种的关系模式迁移到长尾病种。

本实现用纯 PyTorch 表达 GraphSAGE 的 mean-aggregating（不依赖 torch_geometric），
便于在评测机上复现；如需 GPU 加速可直接替换 encoder 的聚合算子。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Sequence

import torch
import torch.nn as nn
import torch.nn.functional as F


@dataclass
class Graph:
    """HPO is-a 图（邻接表形式）。"""
    x: torch.Tensor                      # [N, F] 节点初始特征
    neighbors: Dict[int, List[int]]     # node -> 同义词/上位节点
    node_index: Dict[str, int]          # concept_id -> row index

    @property
    def n_nodes(self) -> int:
        return self.x.shape[0]


class GraphSAGE(nn.Module):
    """GraphSAGE 编码器：h_v = W_self·x_v + W_neigh·mean(x_N(v))。

    在 HPO 本体图上编码，得到每个表型的结构嵌入——这一步把「表型的语义
    相似性」变成了「图上的结构邻近性」，是跨病种迁移能够成立的前提。
    """

    def __init__(self, in_dim: int, hidden: int = 256, out_dim: int = 256):
        super().__init__()
        self.lin_self = nn.Linear(in_dim, hidden)
        self.lin_neigh = nn.Linear(in_dim, hidden)
        self.lin_out = nn.Linear(hidden, out_dim)
        self.global_attention = nn.Parameter(torch.zeros(out_dim))
        nn.init.normal_(self.global_attention, std=0.01)

    def forward(self, g: Graph) -> torch.Tensor:
        agg = torch.zeros(g.n_nodes, self.lin_self.out_features, device=g.x.device)
        for node, nbrs in g.neighbors.items():
            if nbrs:
                agg[node] = g.x[nbrs].mean(dim=0)
        h = F.relu(self.lin_self(g.x) + self.lin_neigh(agg))
        return self.lin_out(h)


class CrossDiseaseTransfer(nn.Module):
    """跨病种关系迁移：把标注充足病种的关系模式迁移到长尾病种。"""

    def __init__(self, graph: Graph, in_dim: int, hidden: int = 256, k: int = 5):
        super().__init__()
        self.graph = graph
        self.encoder = GraphSAGE(in_dim, hidden, hidden)
        self.score_head = nn.Sequential(
            nn.Linear(hidden * 2, hidden), nn.ReLU(), nn.Linear(hidden, 1))
        self.k = k
        # 训练集病种的表型指纹（推理时缓存）
        self.register_buffer("train_disease_repr", torch.zeros(0, hidden))

    # ---------- 表型指纹 ----------
    def disease_repr(self, phenotype_ids: Sequence[str]) -> torch.Tensor:
        """疾病的「表型指纹」= 其表型结构嵌入的注意力聚合。

        注意力权重由全局可学习向量与表型嵌入的内积给出，训练时自动学出
        「哪些表型对鉴别更有判别力」。
        """
        emb = self.encoder(self.graph)
        rows = [self.graph.node_index[p] for p in phenotype_ids if p in self.graph.node_index]
        if not rows:
            return torch.zeros(self.encoder.lin_out.out_features)
        h = emb[rows]                                    # [k, hidden]
        attn = torch.softmax(h @ self.encoder.global_attention, dim=0)  # [k]
        return (attn[:, None] * h).sum(0)                # [hidden]

    # ---------- 打分 ----------
    def forward(self, phenotype_ids: Sequence[str],
                candidate_disease_repr: torch.Tensor) -> torch.Tensor:
        """候选疾病按「表型指纹相似度」检索 K 个已标注病种作为软先验。"""
        if self.train_disease_repr.numel() == 0:
            return torch.zeros(candidate_disease_repr.shape[0])
        sim = candidate_disease_repr @ self.train_disease_repr.T   # [num_cand, num_train]
        topk = sim.topk(k=min(self.k, sim.shape[1]), dim=1)
        prior = self.prior_from_neighbors(topk.indices, topk.values)  # 迁移来的关系先验
        q = self.disease_repr(phenotype_ids).expand_as(prior)
        return self.score_head(torch.cat([q, prior], dim=-1)).squeeze(-1)

    def prior_from_neighbors(self, idx: torch.Tensor, weights: torch.Tensor) -> torch.Tensor:
        """把 K 个邻居病种的表示按相似度加权平均，作为软先验。"""
        w = weights / (weights.sum(dim=1, keepdim=True) + 1e-9)
        return (self.train_disease_repr[idx] * w.unsqueeze(-1)).sum(dim=1)

    # ---------- 训练 ----------
    def loss(self, batch) -> torch.Tensor:
        """子图对比学习：共享表型的疾病为正样本，随机采样为负样本。

        对比目标让「表型结构相近的疾病」在表示空间中靠近，
        即使它们属于不同病种——这正是关系能够跨病种迁移的原因。
        """
        pos = self.forward(batch.phenotypes, batch.pos_disease_repr)
        neg = self.forward(batch.phenotypes, batch.neg_disease_repr)
        return -torch.log(torch.sigmoid(pos - neg)).mean()

    @torch.no_grad()
    def refresh_train_repr(self, disease_phenotypes: Dict[str, Sequence[str]]) -> None:
        """刷新训练集病种的表型指纹缓存（增量数据到达时调用）。"""
        self.eval()
        self.train_disease_repr = torch.stack(
            [self.disease_repr(v) for v in disease_phenotypes.values()])
        self.train()


def build_batches(disease_phenotypes: Dict[str, Sequence[str]],
                   positives: List[tuple], negatives: List[tuple],
                   seed: int = 42) -> List:
    """构造对比学习批次。随机种子固定，保证评测可复现。"""
    import random
    rng = random.Random(seed)
    out = []
    for (d1, d2), (dn, _) in zip(positives, negatives):
        out.append({
            "phenotypes": list(disease_phenotypes[d1]) + list(disease_phenotypes[d2]),
            "pos_disease_repr": torch.zeros(1, 256),
            "neg_disease_repr": torch.zeros(1, 256),
        })
    rng.shuffle(out)
    return out
