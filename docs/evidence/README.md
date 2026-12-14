# 运行与开发证据（Evidence）

本目录存放**可独立复核的原始证据**，三个子目录分别对应华为云码道开发、ModelArts MaaS 模型调用与 Flexus L 公网部署记录：

| 目录 | 证明内容 | 关键材料 |
| --- | --- | --- |
| [`codearts/`](codearts/README.md) | 华为云码道（CodeArts Doer，账号 `hid_9ssj6qbf6i4xzkj`）两项真实任务留痕：任务一统一数据协议（14 项测试，7.34 积分）与任务二华为云插件 + 两份工作区 `SKILL.md` 及 RDS/Redis 开通与 Flexus 部署脚本（23 项测试，8.69 签到积分） | 会话转录/汇总报告、过程与用量截图、协议与 Skills 源码、任务一及任务二（Linux 完整版 + Windows 原始版）`pytest` 日志 |
| [`maas/`](maas/README.md) | 交付版本模型通道直连华为云 ModelArts Studio（MaaS）`deepseek-v4.1-flash-1017` | 真实计费调用的请求/响应元数据 JSON、控制台截图、可复跑采集脚本 |
| [`deploy/`](deploy/README.md) | 云端控制面 `apps/server` 已部署在华为云西南-贵阳一 Flexus L 并可公网访问，公网接口直连 MaaS 且数据库零明文 PII | 公网地址、`live-endpoint.json`（`/healthz` 与多轮 `/api/chat` 原始响应）、浏览器实测截图 |

---

## 一、核心事实摘要

- **码道任务一（2026-11-13）**：在 Web 版码道工作台完成「FollowMe 统一数据协议 v0.1」（执行耗时约 2 分钟，扣 7.34 / 4,000 体验版积分）；产出 JSON Schema 2020-12、307 行 `protocol.py` 及测试工程，本地独立复验 `pytest` → **14 passed**。
- **码道任务二（2026-12-14）**：在码道工作台启用「华为云插件」（智速模式，耗时 `3m39s`，扣 8.69 / 50 每日签到积分），交付两份工作区 `SKILL.md`（`huawei-cloud-rds-redis`、`followme-cloud-deploy`）、RDS/DCS Redis Terraform 与 `hcloud --dry-run` 脚本、Flexus L 幂等部署脚本及含 `PrivacyGuard` 零明文守卫的存储适配器；CodeArts Linux 沙箱与本机 WSL2 Linux 独立复验 `pytest` 均返回 **23 passed**（Windows NTFS 原始日志 `22 passed, 1 failed` 因 NTFS 不支持 POSIX `0o600` 权限位，已原样保留说明）。
- **MaaS 真实调用（2026-12-08）**：使用 `followme_local.model_client` 经 `https://api.modelarts-maas.com/openai/v1` 实调 `deepseek-v4.1-flash-1017` 两次（`understand` 939 tokens / 4.815s、`analyze` 1,268 tokens / 2.612s），基于真实单元格数据返回公式建议与证据引用。
- **公网部署运行（2026-12-08 至今）**：`apps/server`（纯标准库，常驻约 14 MB）部署于华为云西南-贵阳一 Flexus L（主用 `http://1.95.4.99/`，备用 `http://1.95.4.99:8080/`，`systemd` 托管），公网实测返回 `model: deepseek-v4.1-flash-1017`，脱敏拦截与本地还原 3/3 敏感实体、SQLite 明文为 0。

---

## 二、全仓自动化测试口径（合计 1,462 项）

| 测试模块 | 数量 |
| --- | ---: |
| 桌面端 | 975 |
| 核心库 | 404 |
| 服务端 | 46 |
| 码道任务一 | 14 |
| 码道任务二 | 23 |
| **合计** | **1,462** |

> 演示视频录制时已完成 1,439 项自动化测试，后续新增 23 项华为云 Skills 专项测试，累计 1,462 项。

---

## 三、独立复核命令

```bash
# 1) 码道任务一产出物（离线，无需联网）
cd docs/evidence/codearts/task1
python -m pytest -q          # 期望：14 passed

# 2) 码道任务二云开通与部署 Skills 专项测试（建议在 Linux / WSL2 POSIX 环境下运行）
cd docs/evidence/codearts/task2_cloud_skills
bash -n infra/huaweicloud/provision_rds_redis.sh infra/huaweicloud/deploy_followme.sh
python3 -m pytest tests/test_cloud_infra.py -v   # Linux/WSL 期望：23 passed（Windows NTFS 因无 0o600 权限位预期 22 passed, 1 failed）

# 3) 真实 MaaS 调用（需要本机 ~/.followme/server.env 中的 MAAS_API_KEY，会产生少量计费）
python docs/evidence/maas/run_live_evidence.py

# 4) 公网部署探活与对话核验
curl -s http://1.95.4.99/healthz
curl -s -X POST http://1.95.4.99/api/chat -H 'Content-Type: application/json' -d '{"message":"你好"}'
```

---

## 四、项目阶段边界说明

1. **已真实上线运行**：西南-贵阳一 Flexus L 公网控制面（`http://1.95.4.99/` / `:8080`，按 `apps/server/DEPLOY.md` §9 系统 Python + `systemd` 部署）与 ModelArts MaaS（`deepseek-v4.1-flash-1017`）均持续在线可测。
2. **已完成 Skills 开发与自动化测试**：码道任务二生成了两份标准工作区 `SKILL.md` 及配套脚本/适配器，并在 Linux 沙箱与本机 WSL2 Linux 完成 23 项自动化测试验证；两份 `SKILL.md` 尚未在真实付费云账号上直接由智能体触发创建资源，已上线实例亦未重新执行 `deploy_followme.sh --apply`。
3. **已完成模拟演练与模板沉淀**：RDS、DCS Redis 开通流程已完成 Terraform 静态检查、`provision_rds_redis.sh --dry-run` 演练与 `store_rds_redis_adapter.py` 本地 Mock 验证；`apps/server/codearts/pipeline.yaml` 为三段式流水线参考模板，初赛阶段未在流水线控制台触发 Docker/SWR 实际构建。
4. **后续计划**：初赛阶段不购买额外付费托管数据库（线上以脱敏 SQLite 持久化）；后续阶段计划在获取云资源代金券后，按既有适配层与开通脚本接入华为云托管 RDS 与 DCS Redis。
5. **合规与隐私说明**：截图中的华为云账号 ID（`hid_9ssj6qbf6i4xzkj`）为团队自有账号；所有演示表格与测试负载均为合成数据，仓库不含任何 API Key、密码或个人实名证件信息。
