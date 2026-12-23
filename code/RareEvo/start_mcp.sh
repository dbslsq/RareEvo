#!/usr/bin/env bash
# 启动 RareEvo 三个自研 MCP 服务（由 systemd 调用）
set -e
cd /root/RareEvo
# 载入 DeepSeek 等密钥配置（.env 为 export 风格，需用 source）
if [ -f /root/RareEvo/.env ]; then
  set -a
  . /root/RareEvo/.env
  set +a
fi
export RAREEVO_ROOT=/root/RareEvo
export PYTHONPATH=/root/RareEvo:/root/RareEvo/mcp_services
exec /opt/embed-venv/bin/python -u -m mcp_services.run_all
