###############################################################################
# FollowMe v2 - 华为云 RDS + DCS Redis 快速开通模板
# 区域: 西南-贵阳一 (cn-southwest-2)
#
# 安全说明:
#   * 所有凭据(access_key/secret_key/db_password/redis_password)均通过敏感变量注入，
#     仓库内绝不硬编码任何密码 / AK / SK。
#   * 数据层安全组遵循最小放行，仅允许控制面 app 安全组访问 5432/3306/6379。
###############################################################################

terraform {
  required_providers {
    huaweicloud = {
      source  = "huaweicloud/huaweicloud"
      version = ">= 1.60.0"
    }
  }
}

provider "huaweicloud" {
  region     = var.region
  access_key = var.access_key
  secret_key = var.secret_key
}

# -----------------------------------------------------------------------------
# 变量定义（敏感信息一律 sensitive = true，无明文默认值）
# -----------------------------------------------------------------------------
variable "region" {
  description = "华为云区域，默认西南-贵阳一"
  type        = string
  default     = "cn-southwest-2"
}

variable "project_name" {
  description = "资源名前缀"
  type        = string
  default     = "followme"
}

variable "vpc_cidr" {
  description = "VPC 网段"
  type        = string
  default     = "10.0.32.0/20"
}

variable "subnet_cidr" {
  description = "子网网段"
  type        = string
  default     = "10.0.32.0/24"
}

variable "rds_engine" {
  description = "RDS 引擎: postgresql 或 mysql"
  type        = string
  default     = "postgresql"
}

variable "rds_flavor" {
  description = "RDS 实例规格"
  type        = string
  default     = "rds.pg.n1.large.2"
}

variable "redis_capacity" {
  description = "DCS Redis 容量(GB)"
  type        = number
  default     = 2
}

variable "access_key" {
  description = "华为云 AK，仅经 TF_VAR_access_key 注入"
  type        = string
  sensitive   = true
}

variable "secret_key" {
  description = "华为云 SK，仅经 TF_VAR_secret_key 注入"
  type        = string
  sensitive   = true
}

variable "db_password" {
  description = "RDS 管理员密码，仅经 TF_VAR_db_password 注入，禁止明文写盘"
  type        = string
  sensitive   = true
}

variable "redis_password" {
  description = "DCS Redis 访问密码，仅经 TF_VAR_redis_password 注入"
  type        = string
  sensitive   = true
}

# -----------------------------------------------------------------------------
# VPC + 子网
# -----------------------------------------------------------------------------
resource "huaweicloud_vpc" "followme" {
  name = "${var.project_name}-vpc"
  cidr = var.vpc_cidr
}

resource "huaweicloud_vpc_subnet" "followme" {
  name       = "${var.project_name}-subnet"
  vpc_id     = huaweicloud_vpc.followme.id
  cidr       = var.subnet_cidr
  gateway_ip = cidrhost(var.subnet_cidr, 1)
}

# -----------------------------------------------------------------------------
# 安全组: app（控制面）与 data（数据层），最小放行
# -----------------------------------------------------------------------------
resource "huaweicloud_networking_secgroup" "app" {
  name        = "${var.project_name}-app-sg"
  description = "FollowMe 控制面安全组"
}

resource "huaweicloud_networking_secgroup" "data" {
  name        = "${var.project_name}-data-sg"
  description = "FollowMe 数据层安全组，仅允许 app 安全组访问"
}

# 仅放行来自 app 安全组的 RDS 端口（postgresql:5432 / mysql:3306）
resource "huaweicloud_networking_secgroup_rule" "rds_pg" {
  count             = var.rds_engine == "postgresql" ? 1 : 0
  security_group_id = huaweicloud_networking_secgroup.data.id
  direction         = "ingress"
  ethertype         = "IPv4"
  protocol          = "tcp"
  port_range_min    = 5432
  port_range_max    = 5432
  remote_group_id   = huaweicloud_networking_secgroup.app.id
}

resource "huaweicloud_networking_secgroup_rule" "rds_mysql" {
  count             = var.rds_engine == "mysql" ? 1 : 0
  security_group_id = huaweicloud_networking_secgroup.data.id
  direction         = "ingress"
  ethertype         = "IPv4"
  protocol          = "tcp"
  port_range_min    = 3306
  port_range_max    = 3306
  remote_group_id   = huaweicloud_networking_secgroup.app.id
}

# 仅放行来自 app 安全组的 Redis 6379
resource "huaweicloud_networking_secgroup_rule" "redis" {
  security_group_id = huaweicloud_networking_secgroup.data.id
  direction         = "ingress"
  ethertype         = "IPv4"
  protocol          = "tcp"
  port_range_min    = 6379
  port_range_max    = 6379
  remote_group_id   = huaweicloud_networking_secgroup.app.id
}

# -----------------------------------------------------------------------------
# RDS 实例（凭据经敏感变量注入）
# -----------------------------------------------------------------------------
resource "huaweicloud_rds_instance" "followme" {
  name              = "${var.project_name}-rds"
  flavor            = var.rds_flavor
  vpc_id            = huaweicloud_vpc.followme.id
  subnet_id         = huaweicloud_vpc_subnet.followme.id
  security_group_id = huaweicloud_networking_secgroup.data.id
  availability_zone = ["${var.region}a"]

  db {
    type     = var.rds_engine
    version  = var.rds_engine == "postgresql" ? "14" : "8.0"
    password = var.db_password
  }

  volume {
    type = "CLOUDSSD"
    size = 40
  }
}

# -----------------------------------------------------------------------------
# DCS Redis 实例（凭据经敏感变量注入）
# -----------------------------------------------------------------------------
resource "huaweicloud_dcs_instance" "followme" {
  name               = "${var.project_name}-redis"
  engine             = "Redis"
  engine_version     = "5.0"
  capacity           = var.redis_capacity
  vpc_id             = huaweicloud_vpc.followme.id
  subnet_id          = huaweicloud_vpc_subnet.followme.id
  security_group_id  = huaweicloud_networking_secgroup.data.id
  availability_zones = ["${var.region}a"]
  password           = var.redis_password
}

# -----------------------------------------------------------------------------
# 输出（内网地址敏感，供写入 /etc/followme/env 使用）
# -----------------------------------------------------------------------------
output "rds_private_ips" {
  description = "RDS 内网地址"
  value       = huaweicloud_rds_instance.followme.private_ips
  sensitive   = true
}

output "redis_private_ip" {
  description = "DCS Redis 内网地址"
  value       = huaweicloud_dcs_instance.followme.private_ip
  sensitive   = true
}
