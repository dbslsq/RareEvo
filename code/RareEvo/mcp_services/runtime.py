# -*- coding: utf-8 -*-
"""RareEvo 运行时：为三个自研 MCP 服务接上真实数据与真实模型。

职责
  1. EmbeddingClient —— 对接 OpenAI 兼容的 /v1/embeddings 与 /v1/rerank
     （默认指向本机自托管的 bge-small-zh-v1.5 + bge-reranker-base 服务）。
  2. VectorIndex —— 轻量 numpy 向量库，支持 search(vec, top_k) 两种返回形态：
       - 段落库返回 dict（含 doc_id / doc_title / chapter_path / paragraph_index）
       - 概念库返回 (id, similarity) 元组
  3. make_llm_select —— DeepSeek 闭集判别（本体先验引导的 LLM 抽取第三路信号）。
  4. build_runtime —— 装配上述部件，供 run_all.py 调用各 server.configure()。

设计原则：MCP 工具层只声明契约，本模块负责把「真实数据 + 真实模型」接进去，
换模型/换数据源时不需要改工具代码。
"""
from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.request
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

EMBED_BASE = os.environ.get("EMBED_BASE_URL", "http://127.0.0.1:8601/v1")
EMBED_MODEL = os.environ.get("EMBED_MODEL_NAME", "BAAI/bge-small-zh-v1.5")
RERANK_MODEL = os.environ.get("RERANK_MODEL_NAME", "BAAI/bge-reranker-base")
DEEPSEEK_BASE = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
DEEPSEEK_KEY = os.environ.get("DEEPSEEK_API_KEY", "")


# ------------------------------------------------------------- Embedding

class EmbeddingClient:
    """OpenAI 兼容的 embedding / rerank 客户端。"""

    def __init__(self, base: str = EMBED_BASE, timeout: int = 120):
        self.base = base.rstrip("/")
        self.timeout = timeout
        self._cache: Dict[str, List[float]] = {}

    def _post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        texts = list(texts)
        todo = [t for t in texts if t not in self._cache]
        if todo:
            for i in range(0, len(todo), 16):
                chunk = todo[i:i + 16]
                out = self._post("/embeddings", {"model": EMBED_MODEL, "input": chunk})
                # 服务端按 index 保序，逐条写入缓存
                for j, item in enumerate(sorted(out["data"], key=lambda d: d["index"])):
                    self._cache[chunk[j]] = [float(x) for x in item["embedding"]]
        return np.array([self._cache[t] for t in texts], dtype="float32")

    def embed_one(self, text: str) -> List[float]:
        return self.embed([text])[0].tolist()

    def rerank(self, query: str, documents: Sequence[str],
               top_n: Optional[int] = None) -> List[Tuple[int, float]]:
        if not documents:
            return []
        out = self._post("/rerank", {"query": query,
                                     "documents": list(documents),
                                     "model": RERANK_MODEL,
                                     "top_n": top_n or len(documents)})
        return [(int(r["index"]), float(r["relevance_score"]))
                for r in out.get("results", [])]


# -------------------------------------------------------------- 向量库

class VectorIndex:
    """段落级向量库：search 返回 dict 列表（含 doc_id / paragraph_index）。"""

    def __init__(self, dim: int = 512):
        self.dim = dim
        self.matrix: Optional[np.ndarray] = None
        self.meta: List[dict] = []

    def build(self, texts: Sequence[str], metas: Sequence[dict],
              embed_fn: Callable[[Sequence[str]], np.ndarray]) -> "VectorIndex":
        vecs = embed_fn(texts)
        if vecs.size == 0:
            return self
        n = min(len(texts), len(metas))
        self.matrix = np.asarray(vecs[:n], dtype="float32")
        norms = np.linalg.norm(self.matrix, axis=1, keepdims=True)
        self.matrix = self.matrix / np.clip(norms, 1e-9, None)
        self.meta = list(metas[:n])
        return self

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        np.savez_compressed(path, matrix=self.matrix)
        with open(path + ".meta.json", "w", encoding="utf-8") as f:
            json.dump(self.meta, f, ensure_ascii=False)

    @classmethod
    def load(cls, path: str) -> "VectorIndex":
        idx = cls()
        if not os.path.exists(path):
            return idx
        z = np.load(path)
        idx.matrix = z["matrix"]
        with open(path + ".meta.json", encoding="utf-8") as f:
            idx.meta = json.load(f)
        return idx

    def search(self, vec, top_k: int = 10) -> List[dict]:
        if self.matrix is None or len(self.meta) == 0:
            return []
        q = np.asarray(vec, dtype="float32").reshape(-1)
        q = q / max(float(np.linalg.norm(q)), 1e-9)
        sims = self.matrix @ q
        k = min(top_k, len(sims))
        idxs = np.argpartition(-sims, k - 1)[:k]
        idxs = idxs[np.argsort(-sims[idxs])]
        out = []
        for i in idxs:
            m = dict(self.meta[int(i)])
            m["score"] = float(sims[int(i)])
            out.append(m)
        return out


class ConceptIndex:
    """概念级向量库：search 返回 (id, similarity) 元组，用于 HPO 概念召回。"""

    def __init__(self):
        self.matrix: Optional[np.ndarray] = None
        self.ids: List[str] = []

    def build(self, ids: Sequence[str], texts: Sequence[str],
              embed_fn) -> "ConceptIndex":
        vecs = embed_fn(texts)
        if vecs.size == 0:
            return self
        self.matrix = np.asarray(vecs, dtype="float32")
        self.matrix /= np.clip(np.linalg.norm(self.matrix, axis=1, keepdims=True),
                               1e-9, None)
        self.ids = list(ids)
        return self

    def search(self, vec, top_k: int = 10) -> List[Tuple[str, float]]:
        if self.matrix is None:
            return []
        q = np.asarray(vec, dtype="float32").reshape(-1)
        q = q / max(float(np.linalg.norm(q)), 1e-9)
        sims = self.matrix @ q
        k = min(top_k, len(sims))
        idxs = np.argpartition(-sims, k - 1)[:k]
        idxs = idxs[np.argsort(-sims[idxs])]
        return [(self.ids[int(i)], float(sims[int(i)])) for i in idxs]


# ------------------------------------------------------ LLM 闭集判别

LLM_PROMPT = """你是罕见病表型抽取器。给定一段中文临床文本和一组 HPO 候选概念，
判断每个候选是否确实在文本中被提及（注意否定词，如"无发热"不算发热）。

候选（JSON 数组，元素形如 {"id":"HP:0001945","label":"发热"}）：
"""


def make_llm_select(timeout: int = 60) -> Callable[[str, List[str]], Dict[str, float]]:
    """返回 LLM 闭集判别函数： (text, candidate_ids) -> {hpo_id: confidence}"""

    def llm_select(text: str, candidate_ids: List[str]) -> Dict[str, float]:
        if not candidate_ids or not DEEPSEEK_KEY:
            return {}
        payload = {
            "model": DEEPSEEK_MODEL,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "你是一个只输出 JSON 的医学实体判别器。"},
                {"role": "user", "content": LLM_PROMPT + json.dumps(
                    candidate_ids, ensure_ascii=False)},
            ],
        }
        try:
            req = urllib.request.Request(
                DEEPSEEK_BASE.rstrip("/") + "/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {DEEPSEEK_KEY}"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                out = json.loads(r.read().decode("utf-8"))
            content = out["choices"][0]["message"]["content"]
            content = re.sub(r"^```(?:json)?|```$", "", content.strip(), flags=re.M)
            m = re.search(r"\{.*\}", content, re.S)
            d = json.loads(m.group(0) if m else content)
            res = d.get("selected") or d.get("result") or d
            if isinstance(res, list):
                out2 = {}
                for it in res:
                    if isinstance(it, dict) and it.get("id"):
                        out2[it["id"]] = float(it.get("confidence", 0.9))
                return out2
            if isinstance(res, dict):
                return {k: float(v) for k, v in res.items()
                        if isinstance(v, (int, float))}
        except Exception:
            return {}
        return {}

    return llm_select


# ------------------------------------------------------------ 装配

def build_kb_index(client: EmbeddingClient, manifest_path: str,
                   cache_path: str, rebuild: bool = False) -> Tuple[VectorIndex, dict]:
    """构建（或从缓存加载）段落级向量库。"""
    manifest = json.load(open(manifest_path, encoding="utf-8"))
    if os.path.exists(cache_path) and not rebuild:
        idx = VectorIndex.load(cache_path)
        if idx.matrix is not None and len(idx.meta) > 0:
            print(f"[runtime] 段落向量库命中缓存：{len(idx.meta)} 段", flush=True)
            return idx, manifest

    texts, metas = [], []
    for doc_id, doc in manifest.items():
        for i, para in enumerate(doc["paragraphs"]):
            t = para.strip()
            if len(t) < 8:
                continue
            texts.append(t)
            metas.append({
                "doc_id": doc_id,
                "doc_title": doc.get("doc_title", ""),
                "chapter_path": doc.get("chapter_path", ""),
                "paragraph_index": i,
                "text": t,
                "layer": doc.get("layer", ""),
            })
    print(f"[runtime] 段落向量库：{len(texts)} 段", flush=True)
    idx = VectorIndex()
    idx.build(texts, metas, client.embed)
    idx.save(cache_path)
    return idx, manifest


def build_concept_index(client: EmbeddingClient, syn_path: str,
                        cache_path: str, rebuild: bool = False,
                        top_n: int = 6000) -> ConceptIndex:
    """构建 HPO 概念向量库（中文名 + 英文名 + 同义词拼接后向量化）。"""
    if os.path.exists(cache_path) and not rebuild:
        ci = ConceptIndex()
        if os.path.exists(cache_path + ".ids.json"):
            z = np.load(cache_path)
            ci.matrix = z["matrix"]
            ci.ids = json.load(open(cache_path + ".ids.json", encoding="utf-8"))
            return ci
    syn = json.load(open(syn_path, encoding="utf-8"))
    ids, texts = [], []
    for s in syn[:top_n]:
        surf = "、".join([s.get("label", "")] + list(s.get("synonyms", []))[:3])
        if not surf:
            continue
        ids.append(s["id"])
        texts.append(surf)
    print(f"[runtime] HPO 概念向量库：{len(ids)} 个概念", flush=True)
    ci = ConceptIndex()
    ci.build(ids, texts, client.embed)
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    np.savez_compressed(cache_path, matrix=ci.matrix)
    with open(cache_path + ".ids.json", "w", encoding="utf-8") as f:
        json.dump(ci.ids, f, ensure_ascii=False)
    return ci


def make_rerank_fn(client: EmbeddingClient) -> Callable:
    """返回 rerank 函数： (query, passages) -> 排序后的 passages。"""
    from mcp_services.guideline_retriever.retriever import Passage

    def rerank(query: str, passages):
        if not passages:
            return passages
        docs = [p.text for p in passages]
        try:
            scored = client.rerank(query, docs)
        except Exception:
            return passages
        if not scored:
            return passages
        out = []
        for idx, score in scored:
            p = passages[idx]
            p.score = float(p.score) * 0.3 + float(score)
            out.append(p)
        return out

    return rerank


def build_runtime(root: str = ".", rebuild: bool = False):
    """装配全部运行时部件，返回可直接喂给 server.configure() 的字典。"""
    root = os.path.abspath(root)
    proc = os.path.join(root, "data", "processed")
    cache = os.path.join(root, "artifacts", "cache")
    os.makedirs(cache, exist_ok=True)

    client = EmbeddingClient()
    kb_index, manifest = build_kb_index(
        client,
        os.path.join(proc, "kb", "manifest.json"),
        os.path.join(cache, "kb_vec.npz"),
        rebuild=rebuild,
    )
    concept_index = build_concept_index(
        client,
        os.path.join(proc, "synonyms_hpo.json"),
        os.path.join(cache, "hpo_vec.npz"),
        rebuild=rebuild,
    )

    metadata = {
        doc_id: {
            "doc_title": doc.get("doc_title", ""),
            "chapter_path": doc.get("chapter_path", ""),
            "paragraphs": doc["paragraphs"],
        }
        for doc_id, doc in manifest.items()
    }
    return {
        "client": client,
        "kb_index": kb_index,
        "concept_index": concept_index,
        "metadata": metadata,
        "embed_fn": lambda t: client.embed_one(t),
        "rerank_fn": make_rerank_fn(client),
        "llm_select": make_llm_select(),
    }
