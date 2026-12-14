# 码道（CodeArts Doer）真实使用记录

本目录归档重为队在**华为云码道 CodeArts Doer（Web 工作台，华北-北京四）**账号 `hid_9ssj6qbf6i4xzkj` 下完成的两项完整任务及其源码、过程截图与独立复验日志：

| 维度 | 任务一：统一数据协议与校验模块 | 任务二：华为云云开通与部署 Skills 工程包 |
| --- | --- | --- |
| 执行日期 | 2026-11-13 | 2026-12-14 |
| 会话 ID | `93a4206a-63d2-4b1b-ac5b-0643fd0184d7` | `4bdf66b0-3ea0-442f-be09-56b15b3dfc57` |
| 运行模式 / 能力 | Web 工作台默认智能体（`DeepSeek-V4.1-Flash-1017`）+ 终端执行 | 智速模式 + **华为云插件** + 终端执行 |
| 耗时与积分消耗 | 约 2 分钟；消耗 **7.34 / 4,000** 体验版积分 | `3m39s`；消耗 **8.69 / 50** 每日签到积分 |
| 核心产出 | JSON Schema 2020-12、307 行 `protocol.py`、14 项边界测试 | 两份工作区 `SKILL.md`、RDS/DCS Redis 开通模板与脚本、Flexus L 部署脚本、存储适配器及 23 项专项测试 |
| 独立复验结果 | 本地 `pytest`：**14 passed**（见 [`pytest-task1.txt`](pytest-task1.txt)） | CodeArts Linux 沙箱 **23 passed**；本机 WSL2 Linux **23 passed**（见 [`pytest-task2-wsl-linux.txt`](task2_cloud_skills/pytest-task2-wsl-linux.txt)）；Windows NTFS **22 passed, 1 failed**（详见下文权限机制说明） |

---

## 一、任务一：统一数据协议 v0.1 与校验模块

- **入口**：`https://devcloud.cn-north-4.huaweicloud.com/chat/`（华北-北京四）
- **模型与账号**：`DeepSeek-V4.1-Flash-1017`，体验版免费积分，账号 `hid_9ssj6qbf6i4xzkj`
- **执行时间**：2026-11-13 19:17 发起 → 19:26 完成（任务执行耗时约 2 分钟）

### 1.1 任务目标与执行过程

为 FollowMe 里程碑二定义统一数据契约并提供纯标准库校验模块：JSON Schema 2020-12 规范 `dataset.schema.json`、限定列类型为 `string/number/integer/boolean/date/any`、时间统一 ISO 8601 UTC、纯标准库实现 `validate_dataset(dataset: dict) -> list[str]` 且错误定位精确到路径（如 `dataset.tables[0].rows[0][1]`），附合法/非法样例及 `pytest` 边界测试。

智能体在工作台沙箱终端中自主完成目录创建、`pip install pytest` 与测试运行。

### 1.2 任务一产出与证据清单

| 文件 / 目录 | 说明 |
| --- | --- |
| [`task1/schema/dataset.schema.json`](task1/schema/dataset.schema.json) | JSON Schema 2020-12 数据契约 |
| [`task1/followme/protocol.py`](task1/followme/protocol.py) | 307 行纯标准库校验模块（含 `COLUMN_TYPES` 与 `validate_dataset()`） |
| [`task1/followme/__init__.py`](task1/followme/__init__.py) | 包导出 |
| [`task1/examples/valid.json`](task1/examples/valid.json) / [`invalid.json`](task1/examples/invalid.json) | 合法/非法对照样例 |
| [`task1/tests/test_protocol.py`](task1/tests/test_protocol.py) | 12 个测试函数 + 2 个参数化用例 = **14 项测试** |
| [`task1/conftest.py`](task1/conftest.py)、[`task1/pyproject.toml`](task1/pyproject.toml) | `followme-protocol 0.1.0` 工程配置 |
| [`session-transcript.md`](session-transcript.md) | 任务一完整会话转录（UTF-8） |
| [`pytest-task1.txt`](pytest-task1.txt) | 本地独立复验日志（`14 passed, 1 warning in 0.11s`） |
| [`screenshots/`](screenshots/) | 控制台开通、工作台会话、过程记录与用量扣分共 14 张截图（含 `doer-task1-full.png`、`doer-usage-after.png` 等） |

---

## 二、任务二：华为云插件与 RDS/Redis 开通及 Flexus 部署 Skills 工程包

- **会话链接**：`https://devcloud.cn-north-4.huaweicloud.com/chat/home?sessionId=4bdf66b0-3ea0-442f-be09-56b15b3dfc57`
- **模式与能力**：码道 CodeArts Beta「智速模式」+ 启用「华为云插件」，账号 `hid_9ssj6qbf6i4xzkj`
- **执行结果**：耗时 `3m39s`，消耗 **8.69 / 50** 每日签到积分；沙箱内执行 `bash -n` 与 `python3 -m pytest tests/test_cloud_infra.py -v` 返回 `23 passed, 1 warning in 0.21s`，全程未创建任何付费云资源。

### 2.1 任务二产出与证据清单

#### 工作区 Skills 规范
- [`task2_cloud_skills/.codeartsdoer/skills/huawei-cloud-rds-redis/SKILL.md`](task2_cloud_skills/.codeartsdoer/skills/huawei-cloud-rds-redis/SKILL.md)：华为云西南-贵阳一 RDS（PostgreSQL/MySQL）与分布式缓存 DCS Redis 快速开通规范（含触发条件、输入参数、VPC/安全组最小权限与零明文落库约束、执行步骤）。
- [`task2_cloud_skills/.codeartsdoer/skills/followme-cloud-deploy/SKILL.md`](task2_cloud_skills/.codeartsdoer/skills/followme-cloud-deploy/SKILL.md)：FollowMe 云端控制面（`apps/server`，80/8080 端口）在华为云 Flexus L/ECS 上的幂等部署、`600` 权限检查与 `/healthz` + 脱敏回归验收规范。

#### 基础设施模板、部署脚本与存储适配器
- [`task2_cloud_skills/infra/huaweicloud/provision_rds_redis.tf`](task2_cloud_skills/infra/huaweicloud/provision_rds_redis.tf)：华为云 Terraform 资源模板（VPC、子网、`app`/`data` 安全组基于 `remote_group_id` 仅放行 5432/6379、RDS、DCS Redis，所有密码均经 `sensitive = true` 变量注入，无 `0.0.0.0/0` 及硬编码密钥）。
- [`task2_cloud_skills/infra/huaweicloud/provision_rds_redis.sh`](task2_cloud_skills/infra/huaweicloud/provision_rds_redis.sh)：基于 `hcloud` 的开通脚本，默认 `--dry-run` 安全演练模式，含参数校验与凭据脱敏打印。
- [`task2_cloud_skills/infra/huaweicloud/deploy_followme.sh`](task2_cloud_skills/infra/huaweicloud/deploy_followme.sh)：幂等部署脚本，强制校验 `/etc/followme/env` 权限必须为 `600`（`644` 立即中止），支持 `--dry-run` 输出 `followme.service`、`followme-port80.service` 及 `/healthz` + 脱敏探活计划。
- [`task2_cloud_skills/infra/huaweicloud/store_rds_redis_adapter.py`](task2_cloud_skills/infra/huaweicloud/store_rds_redis_adapter.py)：纯 Python 标准库 RDS + Redis 双层存储适配层与本地 Mock 后端，内建 `PrivacyGuard` 拒绝手机号/身份证/邮箱/银行卡明文落库，仅允许 `[PRIVACY:*]` 占位符。

#### 专项测试、日志与过程截图
- [`task2_cloud_skills/tests/test_cloud_infra.py`](task2_cloud_skills/tests/test_cloud_infra.py)：23 项专项 `pytest` 用例（覆盖 Skill frontmatter 与章节检查、Terraform 资源/无硬编码检查、`bash -n` 语法检查、`--dry-run` 与非法参数/644 权限阻断、适配器 CRUD/缓存及 4 类 PII 零明文拦截）。
- [`task2_cloud_skills/codearts_task2_report.txt`](task2_cloud_skills/codearts_task2_report.txt)：码道任务二提示词与完整执行汇总。
- [`task2_cloud_skills/pytest-task2-wsl-linux.txt`](task2_cloud_skills/pytest-task2-wsl-linux.txt)：**本机 WSL2 Linux（ext4 原生 POSIX 环境）完整 23 项复验原始日志（`23 passed in 0.62s`）**。
- [`task2_cloud_skills/pytest-task2.txt`](task2_cloud_skills/pytest-task2.txt)：**原始 Windows NTFS 环境验证日志（`22 passed, 1 failed`）与早期 WSL 权限演练记录（完整保留未删改）**。
- [`task2_cloud_skills/screenshots/task2_complete.png`](task2_cloud_skills/screenshots/task2_complete.png)：码道任务二完成与沙箱 `23 passed` 截图。
- [`task2_cloud_skills/screenshots/task2_artifacts.png`](task2_cloud_skills/screenshots/task2_artifacts.png)：码道工作区 13 个产物列表截图。
- [`task2_cloud_skills/screenshots/task2_skill_preview.png`](task2_cloud_skills/screenshots/task2_skill_preview.png)：工作区 `huawei-cloud-rds-redis/SKILL.md` 内容预览截图。
- [`task2_cloud_skills/screenshots/usage_after_task2.png`](task2_cloud_skills/screenshots/usage_after_task2.png)：码道「套餐与用量」页面截图（同时可见任务一 `7.34 / 4,000` 与任务二 `8.69 / 50` 签到积分消耗）。

### 2.2 跨环境测试结果对比与 Windows NTFS / Linux 权限差异说明

| 验证环境 | 结果 | 说明与原始日志 |
| --- | --- | --- |
| CodeArts Linux 沙箱 | **23 passed**（0.21s） | 原生 Linux 文件系统，含 `bash -n` 与 23 项 `pytest` 全通过（见 [`task2_complete.png`](task2_cloud_skills/screenshots/task2_complete.png)） |
| 本机 WSL2 Linux（Ubuntu / ext4） | **23 passed**（0.62s） | 在原生 POSIX 临时目录 `/tmp` 下独立复跑仓库原测试文件，`test_deploy_rejects_insecure_env` 与 `test_deploy_dry_run_ok` 均通过（见 [`pytest-task2-wsl-linux.txt`](task2_cloud_skills/pytest-task2-wsl-linux.txt)） |
| 本机 Windows（Git Bash / NTFS） | **22 passed, 1 failed**（0.68s） | 仅 `test_deploy_dry_run_ok` 失败：Windows NTFS 不支持 POSIX `0o600` 权限位，Python `chmod(0o600)` 后 `stat -c '%a'` 仍返回 `644`，因此 `deploy_followme.sh` 按安全策略拒绝部署；原始日志原样保留在 [`pytest-task2.txt`](task2_cloud_skills/pytest-task2.txt) |

---

## 三、全仓自动化测试汇总口径

| 测试模块 | 通过数 | 对应路径 / 日志 |
| --- | ---: | --- |
| 桌面端 | 975 | `apps/desktop/tests/` |
| 核心库 | 404 | `tests/` |
| 服务端 | 46 | `apps/server/tests/` |
| 码道任务一 | 14 | [`docs/evidence/codearts/pytest-task1.txt`](pytest-task1.txt) |
| 码道任务二 | 23 | [`docs/evidence/codearts/task2_cloud_skills/pytest-task2-wsl-linux.txt`](task2_cloud_skills/pytest-task2-wsl-linux.txt) |
| **合计** | **1,462** | 全模块均可通过仓库内原始测试命令独立复现 |

> 演示视频录制时已完成 1,439 项自动化测试，后续新增 23 项华为云 Skills 专项测试，累计 1,462 项。

---

## 四、事实边界与分阶段落地说明

1. **任务一与任务二能力范围区分**：第一次任务（2026-11-13）仅使用码道内建智能体与沙箱终端，当时尚未使用自定义 Skill 或自定义 Agent；第二次任务（2026-12-14）在码道工作台启用「华为云插件」，产出两份工作区 `SKILL.md` 及配套云开通/部署工程包。
2. **已真实上线的华为云服务**：西南-贵阳一 Flexus L 公网控制面（`http://1.95.4.99/` 与 `:8080`）与 ModelArts Studio（MaaS，`deepseek-v4.1-flash-1017`）已于 2026-12-08 按 [`apps/server/DEPLOY.md`](../../../apps/server/DEPLOY.md) §9 的系统 Python + `systemd` 路线部署上线并持续稳定运行。
3. **Skills、部署脚本与流水线模板的当前状态**：
   - 两份 `SKILL.md` 目前已完成文件生成与 23 项结构/脚本/适配器自动化验证，尚未在真实付费云账号上直接由智能体触发创建云资源。
   - `deploy_followme.sh` 是将已上线 Flexus L 的 `600` 权限与双 `systemd` 运维规范沉淀为可复用幂等脚本，并已在 Linux 沙箱及 WSL2 完成 `--dry-run` 与 `600`/`644` 权限拦截验证；当前线上实例未重新执行 `--apply`，以保持公网演示环境稳定。
   - [`apps/server/codearts/pipeline.yaml`](../../../apps/server/codearts/pipeline.yaml) 为三段式（代码检查 → 构建推送 SWR → 主机部署）流水线参考模板，初赛阶段未在流水线控制台实际触发 Docker/SWR 构建运行。
4. **RDS 与 DCS Redis 开通状态**：初赛阶段按零额外付费原则，线上采用 Flexus L 本机脱敏 SQLite 持久化（实测明文 PII 为 0）；RDS 与 DCS Redis 开通流程已完成 Terraform 模板校验、`provision_rds_redis.sh --dry-run` 演练与 `store_rds_redis_adapter.py` 本地 Mock 验证，托管数据库接入列为后续阶段计划。
5. **码道接入方式**：码道 Web 版仅通过 Web 工作台开展开发与验证，本地开发机未安装独立码道客户端，亦未配置 GitHub 仓库直连授权。
