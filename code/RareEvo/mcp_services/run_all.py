# -*- coding: utf-8 -*-
"""一键启动三个自研 MCP 服务。

    python mcp_services/run_all.py --config config/model_providers.yaml

父进程会先构建（或从缓存加载）段落向量库与 HPO 概念向量库，
子进程直接命中缓存启动，避免三个进程重复做同一份嵌入计算。
"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("RAREEVO_ROOT", ROOT)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

SERVICES = [
    # 以「包」为启动单元（而非 .server 模块），否则 `python -m ...server` 会把
    # server 加载成 __main__ 与包内模块两份，bootstrap 配置到的不是工具在用的那份。
    ("rare_disease_kg", "mcp_services.rare_disease_kg", 8001),
    ("phenotype_normalizer", "mcp_services.phenotype_normalizer", 8002),
    ("guideline_retriever", "mcp_services.guideline_retriever", 8003),
]


def run(name: str, module: str, port: int) -> None:
    env = dict(os.environ, MCP_PORT=str(port), RAREEVO_ROOT=ROOT)
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    print("[%s] starting on :%d" % (name, port), flush=True)
    subprocess.run([sys.executable, "-m", module], env=env, cwd=ROOT, check=False)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config/model_providers.yaml")
    ap.add_argument("--rebuild", action="store_true", help="强制重建向量库缓存")
    ap.add_argument("--prebuild-only", action="store_true",
                    help="只构建向量库后退出（用于预热缓存）")
    args = ap.parse_args()

    # 预热：父进程构建向量库并落盘缓存，子进程启动时直接命中
    from mcp_services.bootstrap import get_runtime
    print("[run_all] 预热向量库 ...", flush=True)
    get_runtime(rebuild=args.rebuild)
    print("[run_all] 向量库就绪", flush=True)
    if args.prebuild_only:
        return

    procs = []
    for name, module, port in SERVICES:
        p = mp.Process(target=run, args=(name, module, port), daemon=False)
        p.start()
        procs.append(p)
    try:
        for p in procs:
            p.join()
    except KeyboardInterrupt:
        for p in procs:
            p.terminate()


if __name__ == "__main__":
    main()
