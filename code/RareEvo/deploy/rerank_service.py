# -*- coding: utf-8 -*-
"""本地 Rerank 服务（OpenAI 兼容 /v1/rerank），独立进程运行。

为什么要独立进程
    本机 8G 内存要同时跑 12 个 Nexent 容器 + Elasticsearch + 向量库。
    bge-reranker-base(fp32 约 1.1GB) 与 bge-small-zh-v1.5 同进程驻留会被 OOM killer 杀掉，
    因此把「向量」和「重排」拆成两个 systemd 服务：
        embed.service  -> 0.0.0.0:8601  只驻留 bge-small-zh-v1.5
        rerank.service -> 0.0.0.0:8602  只驻留 bge-reranker-base
    8601 上的 /v1/rerank 会反向代理到 8602，对上层调用方完全透明。
"""
import os
import time

from fastapi import FastAPI
from pydantic import BaseModel

RERANK_MODEL_PATH = os.environ.get("RERANK_MODEL_PATH", "/opt/embed-models/bge-reranker-base")
RERANK_MODEL_NAME = os.environ.get("RERANK_MODEL_NAME", "BAAI/bge-reranker-base")

# 限制线程数：torch 每个线程都会分配一块 arena，4 线程在 8G 机器上是纯浪费
try:
    import torch
    torch.set_num_threads(int(os.environ.get("TORCH_NUM_THREADS", "2")))
except Exception:  # pragma: no cover - torch 缺失时忽略
    pass

app = FastAPI(title="RareEvo Local Rerank Service")
_rerank = None
_load_stat = {}


def _get_rerank():
    global _rerank
    if _rerank is None:
        t = time.time()
        from sentence_transformers import CrossEncoder
        _rerank = CrossEncoder(RERANK_MODEL_PATH, device="cpu")
        _load_stat["rerank_seconds"] = round(time.time() - t, 1)
        print(f"[rerank] model loaded in {_load_stat['rerank_seconds']}s", flush=True)
    return _rerank


class RerankReq(BaseModel):
    model: str = RERANK_MODEL_NAME
    query: str = ""
    documents: object = []
    top_n: int = 0


@app.get("/health")
def health():
    return {
        "status": "ok",
        "rerank_model": RERANK_MODEL_NAME,
        "rerank_loaded": _rerank is not None,
        "load": _load_stat,
    }


@app.post("/v1/rerank")
def rerank(req: RerankReq):
    query = req.query or ""
    docs = req.documents or []
    if isinstance(docs, str):
        docs = [docs]
    if not query or not docs:
        return {"results": [], "error": "query and documents required"}
    m = _get_rerank()
    scores = m.predict([(query, d) for d in docs], batch_size=8)
    order = sorted(range(len(scores)), key=lambda i: -float(scores[i]))
    top_n = int(req.top_n or len(docs))
    return {
        "object": "list",
        "model": req.model,
        "results": [
            {"index": i, "relevance_score": float(scores[i]), "document": docs[i]}
            for i in order[:top_n]
        ],
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0",
                port=int(os.environ.get("RERANK_PORT", "8602")),
                log_level="warning")
