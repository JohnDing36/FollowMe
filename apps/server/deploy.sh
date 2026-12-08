#!/usr/bin/env bash
# FollowMe 云端服务的一键部署脚本（在华为云 Flexus 实例或任意装有 Docker 的机器上运行）。
# 用法：./deploy.sh up|status|logs|down|verify
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

info() { printf '\033[1;34m[followme]\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31m[followme]\033[0m %s\n' "$*" >&2; exit 1; }

detect_compose() {
  if docker compose version >/dev/null 2>&1; then
    echo "docker compose"
  elif command -v docker-compose >/dev/null 2>&1; then
    echo "docker-compose"
  else
    fail "未找到 Docker Compose：请先安装 docker-ce 与 compose 插件。"
  fi
}

ensure_env() {
  if [[ ! -f .env ]]; then
    cp .env.example .env
    chmod 600 .env
    fail "已生成 .env，请填写 MAAS_API_KEY 与 MAAS_MODEL 后重新执行 ./deploy.sh up"
  fi
  # shellcheck disable=SC1091
  set -a; source .env; set +a
  [[ -n "${MAAS_BASE_URL:-}" ]] || fail ".env 中 MAAS_BASE_URL 为空"
  [[ -n "${MAAS_API_KEY:-}" ]] || fail ".env 中 MAAS_API_KEY 为空（不要提交到仓库）"
  [[ -n "${MAAS_MODEL:-}" ]] || fail ".env 中 MAAS_MODEL 为空"
}

wait_healthy() {
  local port="${FOLLOWME_PORT:-8080}"
  local i
  for i in $(seq 1 30); do
    if command -v curl >/dev/null 2>&1; then
      curl -fsS "http://127.0.0.1:${port}/healthz" >/dev/null 2>&1 && { info "健康检查通过：http://127.0.0.1:${port}/healthz"; return 0; }
    elif command -v python3 >/dev/null 2>&1; then
      python3 - "$port" <<'PY' 2>/dev/null && { info "健康检查通过：http://127.0.0.1:${port}/healthz"; return 0; }
import sys, urllib.request
port = sys.argv[1]
with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=3) as response:
    sys.exit(0 if response.status == 200 else 1)
PY
    else
      info "未找到 curl 或 python3，改用容器健康状态判断"
      if $compose ps --format '{{.Name}} {{.Status}}' 2>/dev/null | grep -q 'healthy'; then
        info "健康检查通过（容器状态 healthy）"
        return 0
      fi
    fi
    sleep 2
  done
  fail "健康检查超时：docker compose logs --tail 100 followme"
}

main() {
  local action="${1:-up}"
  command -v docker >/dev/null 2>&1 || fail "未安装 Docker：curl -fsSL https://get.docker.com | sh"
  local compose
  compose="$(detect_compose)"

  case "$action" in
    up)
      ensure_env
      info "构建镜像并启动"
      $compose up -d --build
      wait_healthy
      info "部署完成，访问 http://<实例公网IP>:${FOLLOWME_PORT:-8080}/"
      ;;
    status)
      $compose ps
      ;;
    logs)
      $compose logs --tail 100 -f followme
      ;;
    down)
      $compose down
      ;;
    verify)
      ensure_env
      local port="${FOLLOWME_PORT:-8080}"
      info "GET /healthz"
      curl -fsS "http://127.0.0.1:${port}/healthz"; echo
      info "GET /api/overview"
      curl -fsS "http://127.0.0.1:${port}/api/overview"; echo
      ;;
    *)
      fail "未知子命令：$action（可选 up|status|logs|down|verify）"
      ;;
  esac
}

main "$@"
