#!/usr/bin/env bash
# RareEvo 平台隧道保活脚本
#
# 用途：建立并维持到华为云 ECS 的 SSH 隧道，供本地浏览器访问 Nexent 平台。
#       **公网 IP 走不通（502），截图等所有本地操作都依赖这条隧道。**
#
# 用法：
#   ./tunnel.sh start    # 启动隧道（后台常驻）
#   ./tunnel.sh check    # 检查隧道是否活着
#   ./tunnel.sh restart  # 重启隧道
#   ./tunnel.sh stop     # 停止隧道
#
# 依赖：ssh 客户端、密钥 ${SSH_KEY:-$HOME/.ssh/id_rsa}

SSH_HOST="${SSH_HOST:?Set SSH_HOST first}"
SSH_KEY="${SSH_KEY:-$HOME/.ssh/id_rsa}"
PID_FILE="/tmp/rareevo_tunnel.pid"
LOG_FILE="/tmp/rareevo_tunnel.log"
CHECK_URL="http://localhost:3000/zh"

# 平台前端(3000) / 管理API(5010) / MCP管理(5011) / MCP服务(5015)
FORWARDS=(-L 3000:localhost:3000 -L 5010:localhost:5010 \
          -L 5011:localhost:5011 -L 5015:localhost:5015)

alive() {
  local code
  code=$(curl -s -o /dev/null -w '%{http_code}' -m 10 "$CHECK_URL" 2>/dev/null)
  case "$code" in
    200|301|302|307|308) return 0 ;;
    *) return 1 ;;
  esac
}

start() {
  if alive; then
    echo "[ok] 隧道已在运行：$CHECK_URL"
    return 0
  fi
  echo "[..] 启动隧道 -> $SSH_HOST ..."
  nohup ssh -N "${FORWARDS[@]}" \
    -o StrictHostKeyChecking=accept-new \
    -o ServerAliveInterval=30 -o ServerAliveCountMax=6 \
    -o ExitOnForwardFailure=yes \
    -i "$SSH_KEY" "$SSH_HOST" >"$LOG_FILE" 2>&1 &
  echo $! > "$PID_FILE"
  sleep 4
  if alive; then
    echo "[ok] 隧道已建立：$CHECK_URL"
  else
    echo "[!!] 隧道建立失败，日志：$LOG_FILE"
    tail -5 "$LOG_FILE"
    return 1
  fi
}

stop() {
  if [ -f "$PID_FILE" ]; then
    kill "$(cat "$PID_FILE")" 2>/dev/null && echo "[ok] 已停止 (pid $(cat "$PID_FILE"))"
    rm -f "$PID_FILE"
  else
    echo "[..] 没有 PID 文件，可能未由本脚本启动"
    pkill -f 'ssh -N -L 3000:localhost:3000' 2>/dev/null && echo "[ok] 已清理残留 ssh 进程"
  fi
}

case "${1:-check}" in
  start)   start ;;
  stop)    stop ;;
  restart) stop; sleep 2; start ;;
  check)
    if alive; then
      echo "[ok] 隧道正常：$CHECK_URL"
    else
      echo "[!!] 隧道不通，平台无法访问"
      echo "     修复：$(dirname "$0")/tunnel.sh restart"
      exit 1
    fi
    ;;
  *) echo "用法: $0 {start|stop|restart|check}"; exit 1 ;;
esac
