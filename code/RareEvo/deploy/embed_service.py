# -*- coding: utf-8 -*-
"""本地 Embedding 服务（OpenAI 兼容 /v1/embeddings）+ /v1/rerank 反向代理。

- POST /v1/embeddings  本进程内 bge-small-zh-v1.5（唯一的常驻模型）
- POST /v1/rerank      反向代理到 127.0.0.1:8602 的独立 rerank 进程
- GET  /health         健康检查

全部模型自托管，不依赖任何外部厂商 API Key，保证「可独立复现」。
"""
import json
import os
import time
import urllib.request

from fastapi import FastAPI
from pydantic import BaseModel

EMBED_MODEL_PATH = os.environ.get("EMBED_MODEL_PATH", "/opt/embed-models/bge-small-zh-v1.5")
EMBED_MODEL_NAME = os.environ.get("EMBED_MODEL_NAME", "BAAI/bge-small-zh-v1.5")
RERANK_MODEL_NAME = os.environ.get("RERANK_MODEL_NAME", "BAAI/bge-reranker-base")
RERANK_UPSTREAM = os.environ.get("RERANK_UPSTREAM", "http://127.0.0.1:8602/v1/rerank")

try:
    import torch
    torch.set_num_threads(int(os.environ.get("TORCH_NUM_THREADS", "2")))
except Exception:  # pragma: no cover
    pass

app = FastAPI(title="RareEvo Local Embedding Service")
_embed = None
_load_stat = {}


def _get_embed():
    global _embed
    if _embed is None:
        t = time.time()
        from sentence_transformers import SentenceTransformer
        _embed = SentenceTransformer(EMBED_MODEL_PATH, device="cpu")
        _load_stat["embed_seconds"] = round(time.time() - t, 1)
        print(f"[embed] model loaded in {_load_stat['embed_seconds']}s", flush=True)
    return _embed


class EmbedReq(BaseModel):
    model: str = EMBED_MODEL_NAME
    input: object
    encoding_format: str = "float"


@app.get("/health")
def health():
    return {
        "status": "ok",
        "embed_model": EMBED_MODEL_NAME,
        "rerank_model": RERANK_MODEL_NAME,
        "embed_loaded": _embed is not None,
        "rerank_upstream": RERANK_UPSTREAM,
        "load": _load_stat,
    }


@app.post("/v1/embeddings")
def embeddings(req: EmbedReq):
    m = _get_embed()
    texts = req.input
    if isinstance(texts, str):
        texts = [texts]
    elif isinstance(texts, list) and texts and isinstance(texts[0], (int, list)):
        return {"data": [], "error": "token-id input not supported"}
    vecs = m.encode(texts, normalize_embeddings=True, batch_size=16, show_progress_bar=False)
    return {
        "object": "list",
        "data": [{"object": "embedding", "index": i, "embedding": [float(x) for x in v]}
                 for i, v in enumerate(vecs)],
        "model": req.model,
        "usage": {"prompt_tokens": 0, "total_tokens": 0},
    }


@app.post("/v1/rerank")
def rerank(req: dict):
    """透明转发到独立的重排进程（8602），保持调用方只认一个 BaseURL。"""
    body = json.dumps(req).encode("utf-8")
    r = urllib.request.Request(
        RERANK_UPSTREAM, data=body, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(r, timeout=120) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # pragma: no cover
        return {"results": [], "error": "rerank upstream unavailable: %s" % exc}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0",
                port=int(os.environ.get("EMBED_PORT", "8601")),
                log_level="warning")
