#!/usr/bin/env bash
# 一键部署：Nexent 平台 + 三个自研 MCP 服务
set -euo pipefail

NEXENT_DIR="${NEXENT_DIR:-../nexent-develop}"
MODE="${1:-docker}"

echo "[1/3] 部署 Nexent 平台（国内镜像源）..."
bash "${NEXENT_DIR}/deploy/deploy.sh" --defaults docker \
  --components infrastructure,application,data-process \
  --port-policy development --image-source mainland

echo "[2/3] 构建并启动三个自研 MCP 服务..."
docker compose -f "$(dirname "$0")/docker-compose.yml" up -d --build

echo "[3/3] 健康检查..."
for p in 8001 8002 8003; do
  for i in $(seq 1 30); do
    if curl -sf "http://127.0.0.1:${p}/health" >/dev/null 2>&1; then
      echo "  :${p} up"; break
    fi
    sleep 2
  done
done

echo "完成。Nexent: http://localhost:3000"
echo "请在 Nexent「工具/MCP」页面按 mcp/README.md 的 registration_snippet 注册三个服务。"
