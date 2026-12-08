# 交接文档（HANDOVER）

> 面向接手人。读完这一份，你能在一台陌生 Windows 上把项目跑起来、把云端服务维护住、把比赛材料解释清楚。
> 最后更新：2026-12-08。作者：王锦洋（原维护者）。

---

## 1. 一分钟认知

**FollowMe** 是一个**只读**的 Excel/WPS 桌面助手：它不替用户点鼠标、不改文件，而是采集当前表格的上下文 →
经隐私脱敏 → 走华为云 ModelArts Studio（MaaS）做理解 → 用桌面端的高亮/光环引导人自己完成操作。

三条主线，缺一条比赛材料就不完整：

| 线 | 是什么 | 在哪 |
| --- | --- | --- |
| 桌面端 + 核心库 | Python 3.11+ / PySide6，只读采集 Excel（COM） | `apps/desktop/`、`src/followme/` |
| 云端服务 | 纯标准库 HTTP 服务，代理 MaaS 并持久化会话/任务 | `apps/server/` |
| 华为云落地 | 真在码道（CodeArts Doer）上开发过 + 真打 MaaS + 真部署在 ECS | `docs/evidence/` 三组证据 |

赛题要求的对应关系（**部署到华为云是硬条件，不是加分项**）：码道开发 → `docs/evidence/codearts/`；模型必须华为云 MaaS → `docs/evidence/maas/`；部署 → `docs/evidence/deploy/`。

---

## 2. 账号与凭证（**都不在仓库里**，别写进仓库）

| 东西 | 位置 / 归属 | 交接方式 |
| --- | --- | --- |
| GitHub 仓库 | `github.com/JohnDing36/FollowMe`，**当前是私有库**，main 分支 | 接手人需要被加为 Collaborator（仓库 Settings → Collaborators），或直接把组织所有权转过去 |
| 华为云账号 | 已实名 + 学生认证，账号 id `hid_9ssj6qbf6i4xzkj` | 由原维护者当场移交登录 |
| 云服务器 | `1.95.4.99`，root 密码**不在本文档**，去找原维护者要 | 建议接手后立刻改成自己的密码 |
| MaaS API Key | 运行中的副本在实例 `/etc/followme/env`（600）；开发机副本在 `D:\ds\followme-backup\server.env.*.bak` | 交接时单独取；**任何情况下不进 Git** |
| 码道（CodeArts Doer） | Web 工作台 `https://devcloud.cn-north-4.huaweicloud.com/chat/`，体验版 | 同一个华为云账号，无需单独授权 |
| 学生/身份认证材料 | 只在本机，**没有**进仓库 | 按需口头交接 |

> 仓库里能公开的只有：证据截图、脱敏后的响应 JSON、配置模板（`*.example`）。审计时用下面这条命令确认没漏：
> `git grep -nE "MAAS_API_KEY=[A-Za-z0-9_-]{20,}"`（应当无输出）。

---

## 3. 代码地图

```
FollowMe/
├─ Start-FollowMe.cmd            # 统一入口：检测到 %USERPROFILE%\.followme\server.env 就走 AI 模式，否则本地模式
├─ Install-FollowMe.cmd          # 一键装依赖（建 .venv）
├─ run_followme.py               # 核心只读采集器（老入口，仍是可测的独立模块）
├─ src/followme/                 # 核心库：只读采集 + UDC 安全协调
├─ apps/desktop/                 # PySide6 桌面端（GUI、感知、脱敏、路由、测试）
│  ├─ Setup-Clean-Env.cmd        # 按锁定清单建 .venv 并校验导入边界
│  ├─ Start-AI-Task.cmd / Start-Local-Task.cmd
│  ├─ Configure-AI-Backend.cmd   # 写 %USERPROFILE%\.followme\server.env（MaaS 配置）
│  ├─ NEW-MACHINE.md             # 新电脑离线安装（wheelhouse）——换机先看这个
│  └─ tests/                     # 桌面端测试（975 个）
├─ apps/server/                  # 云端服务（纯标准库，无第三方依赖）
│  ├─ src/followme_server/       # api / maas / store / web / config
│  ├─ DEPLOY.md                  # 部署手册（含第 9 节：真实实例上的落地记录与复现命令）
│  └─ tests/                     # 服务端测试（39 个，全离线）
├─ tests/                        # 核心库测试（404 个）
├─ docs/
│  ├─ architecture/              # 数据契约等设计文档
│  ├─ competition/               # 答辩脚本、A/B 用户研究方案
│  └─ evidence/                  # codearts / maas / deploy 三组可复核证据
└─ .codeartsdoer/specs/          # 码道 Agent 产出的任务规格（工程留痕）
```

---

## 4. 在一台新 Windows 上跑起来

前提：Windows 10/11 + 已装 Excel/WPS（桌面端依赖 COM 读当前工作簿）。Python **3.11 或 3.12**（不要 3.13，PySide6 轮子未必齐）。

```bat
:: 1) 装依赖（会在 apps\desktop\.venv 建独立环境，不动系统 Python）
Install-FollowMe.cmd

:: 2) 跑测试，确认环境干净
cd apps\desktop && .\.venv\Scripts\python.exe -m pytest tests -q --tb=short
cd ..\.. && .\apps\desktop\.venv\Scripts\python.exe -m pytest .\tests -q --tb=short
cd apps\server && python -m pytest -q

:: 3) 配置 MaaS（可选；不配就是本地/离线模式）
apps\desktop\Configure-AI-Backend.cmd
::   写入 %USERPROFILE%\.followme\server.env：MAAS_BASE_URL / MAAS_MODEL / MAAS_API_KEY

:: 4) 启动
Start-FollowMe.cmd
```

当前基线（2026-12-08，v2 交付版，0 failed）：

| 套件 | 结果 | 命令 |
| --- | --- | --- |
| 桌面端 | `975 passed` | `apps\desktop\.venv\Scripts\python.exe -m pytest apps\desktop\tests -q` |
| 核心库 | `404 passed, 2 subtests passed` | 同上，指向 `tests` |
| 云端服务 | `39 passed`（纯离线） | `cd apps\server; python -m pytest -q` |

两份配置模板：`apps/desktop/.env.example`（桌面端）、`apps/server/.env.example`（服务端）。真实值永远只落本机。

---

## 5. 云端服务怎么维护

线上这一份不是 Docker，是**系统 Python + systemd**（服务端纯标准库，实例上一个 pip 包都没装）。

| 项目 | 值 |
| --- | --- |
| 地址 | <http://1.95.4.99:8080/>（控制台页）+ `/healthz` + `/api/*` |
| 实例 | `Ubuntu-cn-southwest-2-33S7`（`hcss-ecs-d851`），Flexus L 2C2G / 40G，Ubuntu 24.04.4，西南-贵阳一 |
| 代码 | `/opt/followme/apps/server/src` |
| 配置 | `/etc/followme/env`（`600`）：`MAAS_BASE_URL`、`MAAS_API_KEY`、`MAAS_MODEL=deepseek-v4.1-flash-1017`、`FOLLOWME_PORT=8080` |
| 数据 | SQLite：`/var/lib/followme/followme.db` |
| 进程 | `systemctl status followme` / `journalctl -u followme -n 50 --no-pager` / `systemctl restart followme` |
| 安全 | 安全组 `sg-default-smb` 放行 22/80/8080；`fail2ban` 已装（sshd：5 次失败封 1h） |

日常动作：

```bash
# 看健康与真实模型调用
curl -s http://127.0.0.1:8080/healthz
curl -s -X POST http://127.0.0.1:8080/api/chat -H 'Content-Type: application/json' -d '{"message":"你好"}'

# 换 MaaS Key（改完必须重启）
vi /etc/followme/env && systemctl restart followme

# 更新代码：把本仓库 apps/server/src 同步到 /opt/followme/apps/server/src 后重启
```

从零重建、Docker 路线、码道流水线模板：见 `apps/server/DEPLOY.md`（第 9 节是这套实际部署的完整命令）。

**费用**：实例包年 36.64 元（2C2G，1M 带宽/200G 流量包；租期到 2027-01-09）。MaaS 按量：`deepseek-v4.1-flash-1017` 输入 2 元/百万 tokens、输出 8 元/百万 tokens。演示级的调用量可以忽略不计。

---

## 6. 三组证据怎么复核

```bash
# 码道：Agent 产出的协议代码能在本地独立跑通（离线，14 passed）
cd docs/evidence/codearts/task1 && python -m pytest -q

# MaaS：真实调用（会真实计费，需要 server.env 里有 Key）
python docs/evidence/maas/run_live_evidence.py     # 结果写 docs/evidence/maas/maas-live-call.json

# 部署：只要网络通就能验，不消耗积分
curl -s http://1.95.4.99:8080/healthz
```

| 目录 | 一句话结论 |
| --- | --- |
| `docs/evidence/codearts/` | 2026-11-13 在码道 Web 工作台跑完一个完整任务（FollowMe 统一数据协议 v0.1），扣 7.34 积分，产出 8 个文件本地 `14 passed` |
| `docs/evidence/maas/` | 2026-12-08 用产品自己的 `model_client.py` 实调 `deepseek-v4.1-flash-1017` 两次（939 / 1268 tokens） |
| `docs/evidence/deploy/` | 云端服务真跑在华为云 ECS 上，公网 `/api/chat` 回显 `model: deepseek-v4.1-flash-1017` |

---

## 7. 已知坑（踩过，别再踩）

1. **别从 `D:\ds` 里跑需要写用户目录的程序**：该目录带 Low Mandatory Level 标签，启动的进程会被降为低完整性，写 `%APPDATA%`/HKCU 一律 `WinError 5`。装软件放 C 盘。
2. 本机 `pwsh` 工具实际是 **Windows PowerShell 5.1**：没有 heredoc（`<<EOF`），`<` 不做重定向，长脚本先落盘再 `-File` 执行。
3. `.gitignore` 里有 `*.png`（第 88 行）：放证据截图必须 `git add -f`，否则静默丢失。
4. 提交时 CRLF 警告属正常（`.gitattributes` 会在入库时转 LF），不要为此改文件。
5. 开发机的系统代理是 `127.0.0.1:12450`（Clash 系）。直连 GitHub 会失败时先确认代理在跑。
6. PySide6 桌面端**必须用 `apps/desktop/.venv`**，不要用全局 Python；`Setup-Clean-Env.cmd` 会校验导入边界（GUI 核心不得被服务端反向依赖）。
7. 云端服务改代码后**必须 `systemctl restart followme`**；只拷文件不重启等于没改。

---

## 8. 决策记录（为什么是现在这样）

- **码道只用了 Web 版，没装客户端**：体验版仅北京四可开，我们只用它跑了协议设计任务并留下完整转录。材料里如实写"码道通道可跑、接口同源、模型同款"，不伪造"全部代码都在码道上写的"。
- **云端服务不引第三方依赖**：2C2G 实例上 pip 与 Docker 都是新的失败点；纯标准库 → 拷贝 + systemd 就是全部部署动作。
- **初赛不演示，只交材料**：所以公网地址的用途是自查与晋级后演示，材料里的 JSON/截图才是证据本体。
- **8080 不加网关**：服务端自带 60 次/分钟限流 + 单会话配额，够挡住扫站；加 token 会让评委/接手人无法直接 curl 复核。
- **仓库保持私有**：赛题要求晋级后才开源；现在公开等于提前把材料给对手。

---

## 9. 交接检查单

- [ ] GitHub 仓库已把接手人加为 Collaborator（或转移所有权）
- [ ] 华为云账号已移交（含实名/学生认证信息）
- [ ] 云服务器 root 密码已改，`fail2ban` 仍是 `active`
- [ ] `/etc/followme/env` 里的 MaaS Key 已换成接手人的（或确认沿用）
- [ ] 本机 `D:\ds\followme-backup\server.env.*.bak` 等历史副本已按需清理
- [ ] 三组证据都能按第 6 节复跑一遍
- [ ] `apps/server/DEPLOY.md` 第 9 节的复现命令在新人手里跑通过一次
- [ ] 初赛提交材料清单已核对（作品文档 / 源码包 / 证据目录 / 报名信息）

有不清楚的，先读 `apps/desktop/README.md`（桌面端细节）、`apps/server/DEPLOY.md`（部署细节）、`docs/evidence/README.md`（材料口径），这三份能覆盖 90% 的问题。
