#!/usr/bin/env bash
###############################################################################
# FollowMe v2 - 华为云 RDS + DCS Redis 快速开通脚本 (基于华为云 CLI hcloud)
#
# 默认 --dry-run 安全演练，绝不创建任何付费资源；
# 真实开通需显式使用 --apply，并通过环境变量注入 DB_PASSWORD / REDIS_PASSWORD。
###############################################################################
set -euo pipefail

REGION="cn-southwest-2"
PROJECT="followme"
VPC_CIDR="10.0.32.0/20"
SUBNET_CIDR="10.0.32.0/24"
RDS_ENGINE="postgresql"
RDS_FLAVOR="rds.pg.n1.large.2"
REDIS_CAPACITY="2"
DRY_RUN="true"

log()  { printf '[provision] %s\n' "$*"; }
warn() { printf '[provision][WARN] %s\n' "$*" >&2; }
die()  { printf '[provision][ERROR] %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
用法: provision_rds_redis.sh [选项]
  --region REGION        华为云区域 (默认 cn-southwest-2 西南-贵阳一)
  --project NAME         资源名前缀 (默认 followme)
  --vpc-cidr CIDR        VPC 网段 (默认 10.0.32.0/20)
  --subnet-cidr CIDR     子网网段 (默认 10.0.32.0/24)
  --rds-engine ENGINE    postgresql|mysql (默认 postgresql)
  --rds-flavor FLAVOR    RDS 规格 (默认 rds.pg.n1.large.2)
  --redis-capacity GB    Redis 容量 (默认 2)
  --dry-run              仅打印开通计划，不创建任何资源 (默认行为)
  --apply                真实开通 (需先注入 DB_PASSWORD / REDIS_PASSWORD)
  -h, --help             显示帮助
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --region)          REGION="${2:?缺少参数值}"; shift 2 ;;
    --project)         PROJECT="${2:?缺少参数值}"; shift 2 ;;
    --vpc-cidr)        VPC_CIDR="${2:?缺少参数值}"; shift 2 ;;
    --subnet-cidr)     SUBNET_CIDR="${2:?缺少参数值}"; shift 2 ;;
    --rds-engine)      RDS_ENGINE="${2:?缺少参数值}"; shift 2 ;;
    --rds-flavor)      RDS_FLAVOR="${2:?缺少参数值}"; shift 2 ;;
    --redis-capacity)  REDIS_CAPACITY="${2:?缺少参数值}"; shift 2 ;;
    --dry-run)         DRY_RUN="true"; shift ;;
    --apply)           DRY_RUN="false"; shift ;;
    -h|--help)         usage; exit 0 ;;
    *)                 die "未知参数: $1" ;;
  esac
done

# ------------------------- 参数校验 -------------------------
[[ -n "$REGION" ]]  || die "region 不能为空"
[[ -n "$PROJECT" ]] || die "project 不能为空"
case "$RDS_ENGINE" in
  postgresql|mysql) ;;
  *) die "rds-engine 仅支持 postgresql / mysql，当前: $RDS_ENGINE" ;;
esac
[[ "$VPC_CIDR"    =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ ]] || die "vpc-cidr 非法: $VPC_CIDR"
[[ "$SUBNET_CIDR" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ ]] || die "subnet-cidr 非法: $SUBNET_CIDR"
[[ "$REDIS_CAPACITY" =~ ^[0-9]+$ ]] || die "redis-capacity 必须为正整数: $REDIS_CAPACITY"

# ------------------------- 执行封装 -------------------------
run() {
  if [[ "$DRY_RUN" == "true" ]]; then
    log "[DRY-RUN] $*"
  else
    log "[EXEC] $*"
    "$@"
  fi
}

RDS_PORT=5432
if [[ "$RDS_ENGINE" == "mysql" ]]; then
  RDS_PORT=3306
fi

log "区域=$REGION 项目=$PROJECT VPC=$VPC_CIDR 子网=$SUBNET_CIDR 引擎=$RDS_ENGINE"
if [[ "$DRY_RUN" == "true" ]]; then
  log "模式: DRY-RUN (安全演练)"
else
  log "模式: APPLY (真实开通)"
fi

# 真实开通必须通过环境变量注入凭据，禁止明文写盘
if [[ "$DRY_RUN" == "false" ]]; then
  [[ -n "${DB_PASSWORD:-}"    ]] || die "真实开通需注入 DB_PASSWORD 环境变量 (禁止明文写盘)"
  [[ -n "${REDIS_PASSWORD:-}" ]] || die "真实开通需注入 REDIS_PASSWORD 环境变量"
else
  warn "DRY-RUN 模式：不会创建任何付费云资源"
fi

# 1. VPC + 子网
run hcloud vpc create --cli-region="$REGION" \
    --vpc.name="${PROJECT}-vpc" --vpc.cidr="$VPC_CIDR"
run hcloud vpc subnet create --cli-region="$REGION" \
    --subnet.name="${PROJECT}-subnet" --subnet.cidr="$SUBNET_CIDR"

# 2. 安全组: 最小放行，仅允许 app 安全组访问数据端口，禁止 0.0.0.0/0
run hcloud security-group create --cli-region="$REGION" \
    --security_group.name="${PROJECT}-data-sg"
run hcloud security-group-rule create --cli-region="$REGION" \
    --security_group_rule.direction=ingress \
    --security_group_rule.protocol=tcp \
    --security_group_rule.port_range_min="$RDS_PORT" \
    --security_group_rule.port_range_max="$RDS_PORT" \
    --security_group_rule.remote_group_id="${PROJECT}-app-sg"
run hcloud security-group-rule create --cli-region="$REGION" \
    --security_group_rule.direction=ingress \
    --security_group_rule.protocol=tcp \
    --security_group_rule.port_range_min=6379 \
    --security_group_rule.port_range_max=6379 \
    --security_group_rule.remote_group_id="${PROJECT}-app-sg"

# 3. RDS 实例 (密码经环境变量注入, dry-run 时脱敏显示)
if [[ "$DRY_RUN" == "true" ]]; then
  run hcloud rds create --cli-region="$REGION" --name="${PROJECT}-rds" \
      --datastore.type="$RDS_ENGINE" --flavor="$RDS_FLAVOR" --password='***REDACTED***'
else
  run hcloud rds create --cli-region="$REGION" --name="${PROJECT}-rds" \
      --datastore.type="$RDS_ENGINE" --flavor="$RDS_FLAVOR" --password="$DB_PASSWORD"
fi

# 4. DCS Redis 实例
if [[ "$DRY_RUN" == "true" ]]; then
  run hcloud dcs create --cli-region="$REGION" --name="${PROJECT}-redis" \
      --engine=Redis --capacity="$REDIS_CAPACITY" --password='***REDACTED***'
else
  run hcloud dcs create --cli-region="$REGION" --name="${PROJECT}-redis" \
      --engine=Redis --capacity="$REDIS_CAPACITY" --password="$REDIS_PASSWORD"
fi

if [[ "$DRY_RUN" == "true" ]]; then
  log "完成：已输出开通计划 (未创建任何资源)"
else
  log "完成：RDS 与 DCS Redis 资源已开通"
fi
