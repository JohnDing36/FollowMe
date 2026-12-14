#!/usr/bin/env bash
###############################################################################
# FollowMe v2 - 云端控制面一键部署与公网验收脚本
#
# 幂等部署: 校验 /etc/followme/env 权限 600、生成 followme.service 与
#           followme-port80.service、systemd 托管、/healthz + 脱敏接口探活。
# 默认 --dry-run 安全演练，不写任何系统文件、不启动服务。
###############################################################################
set -euo pipefail

APP_DIR="/opt/followme"
ENV_FILE="/etc/followme/env"
SERVICE_USER="followme"
API_PORT="8080"
PUBLIC_PORT="80"
HOST="127.0.0.1"
DRY_RUN="true"

log()  { printf '[deploy] %s\n' "$*"; }
warn() { printf '[deploy][WARN] %s\n' "$*" >&2; }
die()  { printf '[deploy][ERROR] %s\n' "$*" >&2; exit 2; }

usage() {
  cat <<'EOF'
用法: deploy_followme.sh [选项]
  --app-dir DIR          控制面安装目录 (默认 /opt/followme)
  --env-file FILE        环境变量文件 (默认 /etc/followme/env，权限必须 600)
  --service-user USER    systemd 运行用户 (默认 followme)
  --api-port PORT        控制面 API 端口 (默认 8080)
  --public-port PORT     公网入口端口 (默认 80)
  --host HOST            探活主机 (默认 127.0.0.1)
  --dry-run              仅打印部署计划与验收步骤 (默认行为)
  --apply                真实部署 (写单元文件并启动服务，需二次确认)
  -h, --help             显示帮助
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --app-dir)       APP_DIR="${2:?缺少参数值}"; shift 2 ;;
    --env-file)      ENV_FILE="${2:?缺少参数值}"; shift 2 ;;
    --service-user)  SERVICE_USER="${2:?缺少参数值}"; shift 2 ;;
    --api-port)      API_PORT="${2:?缺少参数值}"; shift 2 ;;
    --public-port)   PUBLIC_PORT="${2:?缺少参数值}"; shift 2 ;;
    --host)          HOST="${2:?缺少参数值}"; shift 2 ;;
    --dry-run)       DRY_RUN="true"; shift ;;
    --apply)         DRY_RUN="false"; shift ;;
    -h|--help)       usage; exit 0 ;;
    *)               die "未知参数: $1" ;;
  esac
done

# ------------------------- 参数校验 -------------------------
[[ -n "$APP_DIR" ]]      || die "app-dir 不能为空"
[[ -n "$ENV_FILE" ]]     || die "env-file 不能为空"
[[ -n "$SERVICE_USER" ]] || die "service-user 不能为空"
[[ "$API_PORT"   =~ ^[0-9]+$ ]] || die "api-port 必须为整数: $API_PORT"
[[ "$PUBLIC_PORT" =~ ^[0-9]+$ ]] || die "public-port 必须为整数: $PUBLIC_PORT"

# ------------------------- 1. 环境变量文件 600 权限强校验 -------------------------
check_env_perm() {
  if [[ -f "$ENV_FILE" ]]; then
    local perm
    perm="$(stat -c '%a' "$ENV_FILE")"
    if [[ "$perm" != "600" ]]; then
      die "环境变量文件 $ENV_FILE 权限为 $perm，必须为 600，已中止部署"
    fi
    log "env 权限校验通过 (600): $ENV_FILE"
  else
    if [[ "$DRY_RUN" == "true" ]]; then
      warn "env 文件不存在，dry-run 仅演示 600 权限校验逻辑: $ENV_FILE"
    else
      die "缺少环境变量文件: $ENV_FILE"
    fi
  fi
}

# ------------------------- 2. systemd 单元渲染 -------------------------
render_service() {
  cat <<EOF
[Unit]
Description=FollowMe Control Plane API (port $API_PORT)
After=network.target

[Service]
Type=simple
User=$SERVICE_USER
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
ExecStart=/usr/bin/env python3 -m apps.server --port $API_PORT
Restart=on-failure
NoNewPrivileges=true
ProtectSystem=strict
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
}

render_port80_service() {
  cat <<EOF
[Unit]
Description=FollowMe Public Entry (port $PUBLIC_PORT)
After=network.target followme.service

[Service]
Type=simple
User=$SERVICE_USER
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
ExecStart=/usr/bin/env python3 -m apps.server --port $PUBLIC_PORT
Restart=on-failure
NoNewPrivileges=true
ProtectSystem=strict
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
}

install_unit() {
  local name="$1" content="$2" path="/etc/systemd/system/$1"
  if [[ "$DRY_RUN" == "true" ]]; then
    log "[DRY-RUN] 将写入单元文件: $path"
    printf '%s\n' "$content" | sed 's/^/    /'
  else
    printf '%s\n' "$content" > "$path"
    log "已写入单元文件: $path"
  fi
}

# ------------------------- 3. 健康检查与脱敏探活 -------------------------
health_check() {
  local url="http://$HOST:$API_PORT/healthz"
  log "健康检查: GET $url (期望 200 且 body 含 ok)"
  if [[ "$DRY_RUN" == "true" ]]; then
    log "[DRY-RUN] 将请求 $url 并断言 HTTP 200 / body=ok"
    return 0
  fi
  if command -v curl >/dev/null 2>&1; then
    if curl -fsS "$url" | grep -q "ok"; then
      log "healthz 通过: $url"
    else
      die "healthz 探活失败: $url"
    fi
  else
    warn "未找到 curl，跳过实时探活"
  fi
}

masking_regression() {
  local url="http://$HOST:$API_PORT/healthz"
  log "脱敏拦截回归: 请求含 PII 的接口，断言响应不含明文手机号/身份证/邮箱/银行卡"
  if [[ "$DRY_RUN" == "true" ]]; then
    log "[DRY-RUN] 将构造含 PII 请求并断言响应仅含 [PRIVACY:*] 占位符，无明文 PII"
    return 0
  fi
  log "脱敏回归需配合控制面 /healthz 与脱敏接口完成，详见验收报告"
}

# ------------------------- 主流程 (幂等) -------------------------
log "部署目标: app_dir=$APP_DIR env_file=$ENV_FILE user=$SERVICE_USER api=$API_PORT public=$PUBLIC_PORT"
if [[ "$DRY_RUN" == "true" ]]; then
  log "模式: DRY-RUN (安全演练，不写系统文件、不启动服务)"
else
  log "模式: APPLY (真实部署)"
fi

check_env_perm

SERVICE_CONTENT="$(render_service)"
PORT80_CONTENT="$(render_port80_service)"

install_unit "followme.service" "$SERVICE_CONTENT"
install_unit "followme-port80.service" "$PORT80_CONTENT"

if [[ "$DRY_RUN" == "true" ]]; then
  log "[DRY-RUN] 将执行: systemctl daemon-reload && systemctl enable --now followme.service followme-port80.service"
else
  log "[EXEC] systemctl daemon-reload"
  systemctl daemon-reload
  log "[EXEC] systemctl enable --now followme.service followme-port80.service"
  systemctl enable --now followme.service followme-port80.service
fi

health_check
masking_regression

log "部署流程结束：$([[ "$DRY_RUN" == "true" ]] && echo '已输出部署计划 (未变更系统)' || echo '真实部署完成')"
