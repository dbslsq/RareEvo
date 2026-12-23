# -*- coding: utf-8 -*-
"""RareEvo AIDP 兼容知识服务。

背景
    华为 Nexent 的「知识库」功能由 AIDP（AI Data Platform）承载，平台通过
    ``AIDP_SERVER_URL`` 以 HTTP 方式调用 AIDP 的知识库管理面与检索面。
    本服务即 RareEvo 自建的知识服务，对外**严格实现 AIDP wire contract**，
    内部则是完全自研的三层异构知识库（标准层 / 文献层 / 业务层）。

设计
    * 管理面（建库、传文档、文档列表、处理历史、删除、预览、下载）沿用
      Nexent 官方测试仓提供的 AIDP 参考实现 ``aidp_mgmt_mock_server.py``
      （MIT License, Copyright (c) 2025 Huawei Technologies Co., Ltd.），
      以保证与 Nexent 客户端的 wire 级兼容。
    * 检索面（Retrieval/FusionSearch）由 RareEvo **完全替换**：官方参考实现
      返回的是静态种子数据，RareEvo 改为对真实上传的语料做
      「真实分块 -> bge-small-zh-v1.5 向量化 -> 余弦召回 -> bge-reranker 重排」。
    * 语料与 RareEvo 自研 MCP 服务（guideline_retriever）共用同一份
      向量资产 artifacts/cache/kb_vec.npz，因此「平台知识库」与「MCP 检索」
      两路召回结果一致，证据锚点也一致。

用法
    python aidp_rareEvo.py --port 30081
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from fastapi import File, Header, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

# 官方 AIDP 参考实现（MIT）
import aidp_mgmt_mock_server as mock  # noqa: E402

RAREEVO_ROOT = os.environ.get("RAREEVO_ROOT", "/root/RareEvo")
EMBED_BASE = os.environ.get("EMBED_BASE_URL", "http://127.0.0.1:8601/v1")
RERANK_BASE = os.environ.get("RERANK_BASE_URL", "http://127.0.0.1:8602/v1")
MANIFEST_PATH = os.path.join(RAREEVO_ROOT, "data", "processed", "kb", "manifest.json")
CACHE_DIR = os.path.join(RAREEVO_ROOT, "artifacts", "cache")
KB_VEC_PATH = os.path.join(CACHE_DIR, "kb_vec.npz")

app = mock.app

# RareEvo 纯模式：清掉官方参考实现自带的 25 个演示知识库与静态检索种子，
# 让平台上的知识库列表只呈现 RareEvo 真实建立的三层知识库。
#
# 注意：只在**首次启动**（状态文件不存在）时清理。若每次启动都清，
# 服务重启后 knowledge_bases 会被清空，已上传的文档元数据 (_DOCUMENTS_BY_KB)
# 也会丢——KB 还在但语料没了，检索必然返回空。
_STATE_EXISTS = os.path.exists(str(mock._STATE_FILE))
if os.environ.get("AIDP_RAREEVO_PURE", "1") == "1" and not _STATE_EXISTS:
    mock._KNOWLEDGE_BASES.clear()
    mock._DOCUMENTS_BY_KB.clear()
    mock._CHUNKS_BY_KB.clear()
    try:
        mock._save_state()
    except Exception:
        pass
    print("[aidp] pure mode: seed knowledge bases cleared (first boot)", flush=True)
else:
    # 已有真实状态：保留知识库与文档元数据，只清掉**内存里的分块缓存**
    # （分块不持久化，服务重启后由 _ingest_kb 按 manifest 重新切块）。
    mock._CHUNKS_BY_KB.clear()
    print("[aidp] resumed %d KBs / %d docs from state (chunks will re-ingest)" % (
        len(mock._KNOWLEDGE_BASES),
        sum(len(v) for v in mock._DOCUMENTS_BY_KB.values()),
    ), flush=True)


# =============================================================================
# 向量资产
# =============================================================================

class RareEvoVectorStore:
    """加载 RareEvo 预建段落向量库，提供 (doc_id, paragraph_index) -> 向量。"""

    def __init__(self) -> None:
        self.matrix: Optional[np.ndarray] = None
        self.row_of: Dict[Tuple[str, int], int] = {}
        self.manifest: Dict[str, dict] = {}
        self._cache: Dict[str, np.ndarray] = {}
        self.catalog = None

    # ------------------------------------------------------------------ load
    def load(self) -> None:
        if os.path.exists(MANIFEST_PATH):
            with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
                self.manifest = json.load(f)
        if os.path.exists(KB_VEC_PATH):
            z = np.load(KB_VEC_PATH)
            self.matrix = z["matrix"]
            meta_path = KB_VEC_PATH + ".meta.json"
            if os.path.exists(meta_path):
                with open(meta_path, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                from types import SimpleNamespace
                if RAREEVO_ROOT not in sys.path:
                    sys.path.insert(0, RAREEVO_ROOT)
                from mcp_services.guideline_retriever.retriever import HybridRetriever
                self.catalog = HybridRetriever(vector_index=SimpleNamespace(meta=meta))
                for i, item in enumerate(meta):
                    key = (str(item.get("doc_id", "")), int(item.get("paragraph_index", -1)))
                    self.row_of[key] = i
        print("[aidp] vector store loaded: matrix=%s rows=%d docs=%d" % (
            "None" if self.matrix is None else self.matrix.shape,
            len(self.row_of), len(self.manifest)), flush=True)

    # ---------------------------------------------------------------- lookup
    def resolve_doc_id(self, filename: str) -> Optional[str]:
        stem = Path(filename).stem
        if stem in self.manifest:
            return stem
        for key in self.manifest:
            if key.startswith(stem) or stem.startswith(key):
                return key
        return None

    def vector_for(self, doc_id: str, paragraph_index: int) -> Optional[np.ndarray]:
        if self.matrix is None:
            return None
        row = self.row_of.get((doc_id, paragraph_index))
        if row is None or row >= len(self.matrix):
            return None
        return self.matrix[row]

    def embed(self, texts: List[str]) -> Optional[np.ndarray]:
        """按需向量化（语料不在预建库里的段落走这里）。"""
        import urllib.request
        todo = [t for t in texts if t not in self._cache]
        if todo:
            body = json.dumps({
                "model": os.environ.get("EMBED_MODEL_NAME", "BAAI/bge-small-zh-v1.5"),
                "input": todo,
            }).encode("utf-8")
            req = urllib.request.Request(EMBED_BASE + "/embeddings", data=body,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=180) as r:
                payload = json.loads(r.read().decode("utf-8"))
            for item in payload.get("data", []):
                self._cache[todo[item["index"]]] = np.asarray(item["embedding"], dtype="float32")
        if not texts:
            return np.zeros((0, 512), dtype="float32")
        return np.vstack([self._cache[t] for t in texts])

    def embed_one(self, text: str) -> np.ndarray:
        v = self.embed([text])
        vec = v[0]
        norm = max(float(np.linalg.norm(vec)), 1e-9)
        return (vec / norm).astype("float32")


STORE = RareEvoVectorStore()


# =============================================================================
# 真实分块与入库
# =============================================================================

def _chunk_document(kds_id: str, filename: str, content: bytes) -> List[Dict[str, Any]]:
    """把上传的 Markdown 切成可检索片段。

    优先复用 RareEvo 预建语料（data/processed/kb/manifest.json）——同一批文档
    在 MCP 服务侧已经切好并向量化过，这里直接对齐段落序号，保证平台知识库与
    MCP 检索返回同一段落、同一锚点。
    """
    doc_id = STORE.resolve_doc_id(filename)
    if doc_id is None:
        return []
    entry = STORE.manifest.get(doc_id, {})
    paragraphs = list(entry.get("paragraphs") or [])
    if not paragraphs:
        text = content.decode("utf-8", errors="ignore")
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    title = entry.get("doc_title") or doc_id
    layer = entry.get("layer") or ""

    chunks: List[Dict[str, Any]] = []
    missing: List[int] = []
    vectors: Dict[int, np.ndarray] = {}
    for i, para in enumerate(paragraphs):
        vec = STORE.vector_for(doc_id, i)
        if vec is None:
            missing.append(i)
        else:
            vectors[i] = vec
    if missing:
        try:
            fresh = STORE.embed([paragraphs[i] for i in missing])
            for j, i in enumerate(missing):
                vectors[i] = fresh[j]
        except Exception as exc:  # pragma: no cover
            print("[aidp] embed fallback failed: %s" % exc, flush=True)
            for i in missing:
                vectors[i] = np.zeros(512, dtype="float32")

    for i, para in enumerate(paragraphs):
        chunks.append({
            "id": "%s#p%d" % (doc_id, i),
            "score": 0.0,
            "title": title,
            "text": para,
            "metadata": {
                "knowledge_base_id": kds_id,
                "doc_id": doc_id,
                "doc_title": title,
                "paragraph_index": i,
                "layer": layer,
                "source": filename,
                "section": "段落 %d" % (i + 1),
            },
            "chunk_type": "text",
            "file_url": "",
            "pages": [i + 1],
            "retrieval_sources": ["vector_search", "full_text_search"],
            "_vec": vectors.get(i),
        })
    return chunks


def _ingest_kb(kds_id: str) -> int:
    """把该知识库里已上传但尚未切块的文档补齐。"""
    chunks = mock._CHUNKS_BY_KB.setdefault(kds_id, [])
    known = {c.get("metadata", {}).get("doc_id") for c in chunks}
    added = 0
    for doc in mock._DOCUMENTS_BY_KB.get(kds_id, []):
        doc_id = STORE.resolve_doc_id(doc.get("file_name", ""))
        if doc_id is None or doc_id in known:
            continue
        payload = mock._DOCUMENT_PAYLOADS.get(doc.get("file_uuid", ""), b"")
        new_chunks = _chunk_document(kds_id, doc.get("file_name", ""), payload)
        if new_chunks:
            chunks.extend(new_chunks)
            known.add(doc_id)
            added += len(new_chunks)
    if added:
        print("[aidp] ingested %d chunks into %s" % (added, kds_id), flush=True)
    return added


# =============================================================================
# 路由替换：真实上传 + 真实检索
# =============================================================================

_orig_upload = mock.upload_documents


def _drop_route(path_suffix: str) -> None:
    for route in list(app.router.routes):
        if str(getattr(route, "path", "")).endswith(path_suffix):
            app.router.routes.remove(route)


_drop_route("/KnowledgeFiles/Upload")
_drop_route("/Retrieval/FusionSearch")


class LooseFusionSearchRequest(BaseModel):
    """AIDP FusionSearch 请求模型（宽松版）。

    官方参考实现的 ``mock.FusionSearchRequest`` 带一条**跨通道配额校验**：
    只要 ``search_method`` 命中 vector/full-text 通道，就强制要求同时携带
    ``hybrid_search_config``；命中 graph 通道又强制要求 ``graph_search_config``。

    但 Nexent 官方客户端 ``ext_components/aidp/services/aidp_service.py``
    的 ``fusion_search_impl()`` 默认发 ``search_method="hybrid_search"`` 且
    **不带任何 config**——直接对接官方 AIDP 会稳定拿到 HTTP 422。

    这里改成宽松模型：字段全部可选、缺失时由服务端按合理默认值补齐，
    既兼容 Nexent 的默认载荷，也兼容显式带 config 的调用方。
    """

    query: str = Field(default="", min_length=1)
    kds_list: List[str] = Field(default_factory=list)
    search_method: str = "hybrid_search"
    reranking_enable: bool = False
    reranking_mode: Optional[str] = None
    rewrite_enable: bool = False
    query_expansion_enable: bool = False
    related_search_enable: bool = False
    score_threshold: float = 0.0
    topk: int = 10
    multi_modal_enable: bool = False
    hybrid_search_config: Optional[dict] = None
    graph_search_config: Optional[dict] = None
    metadata_condition: Optional[dict] = None

    # Nexent 官方客户端发的是**旧字段名** `top_k` / `multi_modal`，
    # 这里同时接受新旧两套，避免 top_k 被静默忽略（默认 10）。
    top_k: Optional[int] = None
    multi_modal: Optional[bool] = None

    def resolved_top_k(self) -> int:
        raw = self.top_k if self.top_k is not None else self.topk
        return max(1, min(int(raw or 10), 100))

    def resolved_multi_modal(self) -> bool:
        if self.multi_modal is not None:
            return bool(self.multi_modal)
        return bool(self.multi_modal_enable)

    def resolved_metadata_condition(self):
        """把宽松模型里的 dict 还原成官方 MetadataCondition 对象。

        官方 ``_match_metadata(chunk, condition)`` 要求 ``MetadataCondition``
        实例（要读 ``condition.conditions``）；这里做一次兼容转换，
        转换失败时返回 None —— 官方实现对 None 直接放行全部命中。
        """
        raw = self.metadata_condition
        if not raw:
            return None
        if hasattr(raw, "conditions"):
            return raw
        try:
            return mock.MetadataCondition(**raw)
        except Exception:
            return None

    def resolved_channels(self) -> set:
        """把 search_method 归一成实际启用的检索通道集合。"""
        raw = (self.search_method or "").strip()
        if not raw or raw == "hybrid_search":
            # 官方语义：hybrid = vector + full_text（graph 需显式 config）
            channels = {"vector_search", "full_text_search"}
            if self.graph_search_config:
                channels.add("graph_search")
            return channels
        return {c.strip() for c in raw.split("|") if c.strip()}


@app.post(f"{mock._KB_PREFIX}/{{kds_id}}/KnowledgeFiles/Upload")
async def upload_documents(
    kds_id: str,
    files: List[UploadFile] = File(...),
    authorization: Optional[str] = Header(default=None),
) -> JSONResponse:
    """上传文档，并立即做真实分块（复用 RareEvo 预建向量资产）。"""
    response = await _orig_upload(kds_id, files, authorization)
    try:
        _ingest_kb(kds_id)
    except Exception as exc:  # pragma: no cover
        print("[aidp] ingest failed: %s" % exc, flush=True)
    return response


@app.post(f"/KnowledgeBase/Tenants/{mock.TENANT}/Retrieval/FusionSearch")
def fusion_search(
    request: LooseFusionSearchRequest,
    authorization: Optional[str] = Header(default=None),
) -> JSONResponse:
    """真实检索：对已上传语料做向量召回（+ 可选重排），返回 AIDP 标准结构。"""
    mock._check_auth(authorization)

    if not request.kds_list:
        return JSONResponse(content={"result": [], "total_return_count": 0})

    for kb_id in request.kds_list:
        try:
            _ingest_kb(kb_id)
        except Exception:
            pass

    channels = request.resolved_channels()
    top_k = request.resolved_top_k()
    hybrid = request.hybrid_search_config or {}
    graph = request.graph_search_config or {}

    query_vec = STORE.embed_one(request.query)
    hits: List[Dict[str, Any]] = []
    # Promote only matches that also pass KB scope, metadata and channel filters.
    anchors = STORE.catalog._anchored(request.query) if STORE.catalog else []
    ranks = {f"{p.doc_id}#p{p.paragraph_index}": len(anchors)-i for i,p in enumerate(anchors)}
    def rank(hit):
        return (ranks.get(hit["chunk"]["id"],0), hit["score"])

    for kb_id in request.kds_list:
        kb = mock._KNOWLEDGE_BASES.get(kb_id, {})
        graph_available = bool(kb.get("is_exist_graph"))
        for chunk in mock._CHUNKS_BY_KB.get(kb_id, []):
            if not mock._match_metadata(chunk, request.resolved_metadata_condition()):
                continue
            if not request.resolved_multi_modal() and chunk.get("chunk_type") == "image":
                continue
            vec = chunk.get("_vec")
            if vec is None:
                continue
            score = float(np.dot(query_vec, vec))
            reachable = [s for s in chunk.get("retrieval_sources", ["vector_search"])
                         if s in channels and (s != "graph_search" or graph_available)]
            if not reachable:
                continue
            per_source: List[Tuple[str, float]] = []
            for source in reachable:
                if source == "vector_search":
                    threshold = float(hybrid.get("vector_score_threshold", 0.0) or 0.0)
                elif source == "full_text_search":
                    threshold = float(hybrid.get("full_text_score_threshold", 0.0) or 0.0)
                else:
                    threshold = float(graph.get("graph_score_threshold", 0.0) or 0.0)
                if score >= threshold:
                    per_source.append((source, score))
            if not per_source:
                continue
            if score < request.score_threshold:
                continue
            hits.append({
                "chunk": chunk,
                "score": round(score, 6),
                "sources": sorted({s for s, _ in per_source}),
            })

    # 通道候选上限：各通道先各自截断，再合并去重。
    # 注意：这里**不能**用官方实现里的 `effective_h = topk - effective_g`，
    # 因为 graph 通道在本部署里不可用（KB 未建图），那样算会把 hybrid 命中全部裁掉。
    capped: List[Dict[str, Any]] = []
    for source in mock._RETRIEVAL_CHANNELS:
        limit = None
        if source == "vector_search":
            limit = hybrid.get("vector_candidates")
        elif source == "full_text_search":
            limit = hybrid.get("full_text_candidates")
        elif source == "graph_search":
            limit = graph.get("graph_top_k")
        if limit is None:
            limit = top_k
        limit = max(1, min(int(limit), 500))
        selected = [h for h in hits if source in h["sources"]]
        selected.sort(key=rank, reverse=True)
        capped.extend(selected[:limit])

    merged: Dict[Any, Dict[str, Any]] = {}
    for hit in capped:
        key = hit["chunk"]["id"]
        if key in merged:
            merged[key]["sources"] = sorted(set(merged[key]["sources"]) | set(hit["sources"]))
            if hit["score"] > merged[key]["score"]:
                merged[key]["score"] = hit["score"]
        else:
            merged[key] = dict(hit)
    results = sorted(merged.values(), key=rank, reverse=True)

    final = results[:top_k]

    # 可选：bge-reranker-base 重排
    if request.reranking_enable and final:
        try:
            reranked = _rerank(request.query, final)
            if len(reranked)==len(final):
                final = sorted(reranked,key=rank,reverse=True)
        except Exception as exc:
            print("[aidp] rerank skipped: %s" % exc, flush=True)

    payload = []
    for hit in final:
        chunk = hit["chunk"]
        item = {
            "id": chunk["id"],
            "score": hit["score"],
            "title": chunk["title"],
            "text": chunk["text"],
            "metadata": {
                **chunk.get("metadata", {}),
                "_search_config": {
                    "search_method": request.search_method,
                    "reranking_enable": request.reranking_enable,
                    "reranking_mode": request.reranking_mode if request.reranking_enable else None,
                },
            },
            "retrieval_source": {"methods": hit["sources"]},
        }
        if request.resolved_multi_modal():
            item["chunk_type"] = chunk.get("chunk_type", "text")
            item["file_url"] = chunk.get("file_url", "")
            item["pages"] = chunk.get("pages", [])
        payload.append(item)

    print("[aidp] SEARCH query=%r kds=%r method=%s returned=%d" % (
        request.query, request.kds_list, request.search_method, len(payload)), flush=True)
    return JSONResponse(content={"result": payload, "total_return_count": len(payload)})


def _rerank(query: str, hits: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    import urllib.request
    docs = [h["chunk"]["text"] for h in hits]
    body = json.dumps({
        "model": os.environ.get("RERANK_MODEL_NAME", "BAAI/bge-reranker-base"),
        "query": query,
        "documents": docs,
    }).encode("utf-8")
    req = urllib.request.Request(RERANK_BASE + "/rerank", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        payload = json.loads(r.read().decode("utf-8"))
    out: List[Dict[str, Any]] = []
    for item in payload.get("results", []):
        idx = int(item["index"])
        if 0 <= idx < len(hits):
            hit = hits[idx]
            hit["score"] = round(float(item.get("relevance_score", hit["score"])), 6)
            out.append(hit)
    return out


# =============================================================================
# 启动
# =============================================================================

def main() -> None:
    parser = argparse.ArgumentParser(description="RareEvo AIDP-compatible knowledge service")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=30081)
    args = parser.parse_args()

    STORE.load()

    import uvicorn
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
