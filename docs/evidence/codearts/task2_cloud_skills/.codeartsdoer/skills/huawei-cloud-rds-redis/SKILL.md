---
name: huawei-cloud-rds-redis
description: 为 FollowMe v2 在华为云西南-贵阳一快速开通 RDS(PostgreSQL/MySQL) 与 DCS Redis、完成 VPC/安全组最小权限配置，并强制执行零明文落库隐私约束。当用户需要开通云数据库/缓存、配置安全组，或校验敏感数据落库合规时使用。
---


# 华为云 RDS + DCS Redis 快速开通技能

面向 FollowMe v2（Windows 全桌面只读 AI 办公伴侣，华为云西南-贵阳一 Flexus L + ModelArts MaaS 架构）的数据层快速开通能力。本技能负责在华为云开通 RDS（PostgreSQL/MySQL）关系型数据库与 DCS Redis 分布式缓存，配置 VPC / 安全组最小权限，并落实「零明文落库」隐私约束。

## 1. 触发条件

命中以下任一场景时启用本技能：


用户要求为 FollowMe v2 开通华为云 RDS（PostgreSQL 或 MySQL）实例；

用户要求开通华为云 DCS Redis 分布式缓存实例；

用户要求规划 / 配置 FollowMe 控制面与数据层之间的 VPC、子网、安全组最小权限放行；

用户要求校验或落实「零明文落库」隐私合规（手机号、身份证、邮箱、银行卡不得明文入库）；

部署前需要产出可人工审阅的 Terraform / hcloud 开通计划。


## 2. 输入参数




参数
必填
默认值
说明




region
是
cn-southwest-2
华为云区域（西南-贵阳一）


project_name
否
followme
资源名前缀，用于 VPC/子网/安全组/实例命名


vpc_cidr
否
10.0.32.0/20
VPC 网段


subnet_cidr
否
10.0.32.0/24
子网网段


rds_engine
否
postgresql
数据库引擎，可选 postgresql / mysql


rds_flavor
否
rds.pg.n1.large.2
RDS 实例规格


redis_capacity
否
2
DCS Redis 容量（GB）


db_password
是（敏感）
无
RDS 管理员密码，仅通过 TF_VAR_db_password / 环境变量注入


redis_password
是（敏感）
无
DCS Redis 访问密码，仅通过 TF_VAR_redis_password / 环境变量注入


dry_run
否
true
演练模式，仅打印开通计划，不创建任何付费资源



## 3. 安全约束


禁止硬编码凭据：严禁在 SKILL、.tf、.sh 或任何仓库文件中硬编码数据库/缓存密码、AK/SK；凭据只能通过敏感变量（TF_VAR_db_password、TF_VAR_redis_password）或进程环境变量注入。

安全组最小放行：数据层安全组仅允许 FollowMe 控制面安全组访问 RDS 的 5432/3306 与 Redis 的 6379 端口，严禁对 0.0.0.0/0 放行。

零明文落库：所有写入 RDS/Redis 的业务数据必须经 store_rds_redis_adapter.py 的隐私守卫，仅允许 [PRIVACY:*] 占位符，拒绝未脱敏的手机号、身份证、邮箱、银行卡。

默认演练：默认启用 --dry-run；任何真实开通必须先由人工审阅输出计划并二次确认。

不创建付费资源用于测试：自动化测试一律通过 dry-run 与本地 Mock 后端完成，绝不在测试中创建真实云资源。


## 4. 执行步骤


校验输入参数与凭据注入情况（region、project_name 非空；真实开通时 DB_PASSWORD / REDIS_PASSWORD 已通过环境变量注入）。

运行 bash infra/huaweicloud/provision_rds_redis.sh --dry-run --region cn-southwest-2 审阅开通计划（VPC、子网、安全组、RDS、DCS 的将要执行命令）。

（可选）运行 terraform -chdir=infra/huaweicloud plan 审阅 Terraform 计划的资源变更。

人工确认计划无误后，去掉 --dry-run（改用 --apply）执行真实开通，或 terraform apply。

记录 RDS / DCS 的内网地址与端口，写入 FollowMe 环境变量文件 /etc/followme/env（权限必须为 600）。

运行 python3 -m pytest tests/test_cloud_infra.py -v 验证适配器 CRUD 与零明文 PII 阻断拦截。

输出开通结果清单与安全组最小权限核对表，供交付验收。
