# 部署手册：把 FollowMe 云端服务放到华为云上

本手册按"一台最小实例 + 码道流水线"的路径写，目标是**一条命令起服务、一套命令验证、
一份证据可交材料**。全程不需要购买托管数据库。

## 0. 你需要什么

| 项目 | 最低要求 | 说明 |
| --- | --- | --- |
| 云服务器 | Flexus 应用服务器 L，2C2G（免费试用即可） | 4C8G 只影响并发体验，不影响功能 |
| 系统 | Ubuntu 22.04 / 24.04 或 Huawei Cloud EulerOS | 自带 Docker 的镜像更省事 |
| 网络 | 安全组放行入方向 8080/TCP | 也可用 80 + 反向代理，演示用 8080 足够 |
| 模型 | MaaS 已开通 `deepseek-v4.1-flash` 并创建 API Key | 贵阳一可用；服务名带版本号（实测 `deepseek-v4.1-flash-1017`），以控制台「调用说明」为准 |
| 码道 | 已开通体验版（当前仅北京四可开） | 跨区部署的说明见 §5 |

> 内存不是瓶颈：服务端只用标准库 + 一个 SQLite 文件，实测常驻内存约 30 MB。

## 1. 在实例上准备环境

```bash
sudo apt-get update && sudo apt-get install -y git curl
curl -fsSL https://get.docker.com | sudo sh
sudo systemctl enable --now docker
docker --version && docker compose version
```

华为云市场里"Docker 应用镜像"开的实例可跳过这一步。

## 2. 取代码并填写配置

```bash
git clone https://github.com/JohnDing36/FollowMe.git
cd FollowMe/apps/server
cp .env.example .env
chmod 600 .env          # 里面会写 API Key
vim .env                # 至少填 MAAS_API_KEY；MAAS_BASE_URL / MAAS_MODEL 已给默认值
```

`.env` 已在 `.gitignore` 与 `.dockerignore` 中，不会被提交，也不会进镜像。

## 3. 一条命令部署

```bash
./deploy.sh up
```

脚本会依次做：检查 Docker 与 Compose → 校验 `.env` 三项必填 → `docker compose up -d --build`
→ 每 2 秒轮询 `/healthz`，最多 60 秒 → 打印访问地址。健康检查失败会直接给出看日志的命令。

> 想在宿主机上直接看数据库文件，把 compose 里的命名卷换成 `- ./data:/data` 时，
> 记得先 `sudo mkdir -p data && sudo chown 10001:10001 data`
> ——镜像内以 UID 10001 的非 root 用户运行，目录归属不对会报 `unable to open database file`。

其他子命令：

```bash
./deploy.sh status    # 容器状态
./deploy.sh logs      # 跟踪日志
./deploy.sh verify    # 打印 /healthz 与 /api/overview 的 JSON
./deploy.sh down      # 停止并移除容器（数据卷保留）
```

## 4. 验证（这一步的输出就是证据）

在实例上：

```bash
curl -fsS http://127.0.0.1:8080/healthz
# {"status":"ok","service":"followme-cloud","version":"1.0.0","database":"ok","model":"ready","uptime_s":12}

curl -fsS http://127.0.0.1:8080/api/overview
# {"version":"1.0.0","model":"deepseek-v4.1-flash-1017","model_ready":true,...}

curl -fsS -X POST http://127.0.0.1:8080/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"用三句话说明这张月度销售表应该先核对哪几列"}'
# {"reply":"...","model":"deepseek-v4.1-flash-1017","usage":{...},"latency_ms":1234,"session_id":"..."}

curl -fsS -X POST http://127.0.0.1:8080/api/tasks \
  -H 'Content-Type: application/json' -d '{"title":"核对三月运费差异"}'
```

在自己的电脑上把 `127.0.0.1` 换成实例公网 IP，浏览器打开 `http://<公网IP>:8080/`，
应当看到控制台页面：服务在线、模型就绪、可以直接对话、右侧能建任务。
**这一屏就是"应用已在华为云上跑起来"最直观的证据。**

也可以用调用方一侧的客户端再验一次（`client.py` 就是桌面端将来持有的那一端）：

```powershell
$env:PYTHONPATH="apps\server\src"
python -c "from followme_server.client import CloudSession; s=CloudSession('http://<公网IP>:8080', token='<FOLLOWME_API_TOKEN>'); print(s.health()); print(s.chat('这张月度销售表该怎么核对'))"
```

## 5. 用码道流水线串起来

码道（CodeArts 代码智能体）当前只有**北京四**可以开通，云资源在**贵阳一**，
跨区是平台现状，写材料时主动说明即可：码道在北京四完成构建并把镜像推到贵阳一的 SWR，
再由主机部署阶段把镜像拉到实例上运行。

控制台操作（照抄 `codearts/pipeline.yaml` 里的命令即可）：

1. 码道 / CodeArts → 流水线 → 新建流水线，代码源选 GitHub 仓库 `JohnDing36/FollowMe`。
2. 阶段一「代码检查」：shell 步骤跑 `python -m pytest apps/server -q`（46 个用例，约 1 秒）。
3. 阶段二「构建与推送」：两条 shell 步骤，`docker build -f apps/server/Dockerfile -t followme-cloud:${IMAGE_TAG} .`
   与 `docker tag/push` 到 `swr.cn-southwest-2.myhuaweicloud.com/<组织>/followme-cloud`。
4. 阶段三「部署」：把 `pipeline.yaml` 里的 `docker run` 那几条贴进主机部署步骤，
   环境变量用流水线的**私密参数**传 `MAAS_API_KEY`，不要写进仓库。
5. 参数里加 `SWR_USERNAME / SWR_PASSWORD / MAAS_BASE_URL / MAAS_MODEL / IMAGE_TAG`。
6. 点击执行，三个阶段全绿 → 在"执行历史"里截图。

## 6. 证据清单（交材料时按这个收）

| 证据 | 怎么拿 | 证明什么 |
| --- | --- | --- |
| 实例规格与公网 IP 截图 | 控制台 → Flexus 实例详情 | 确实买了/开了华为云资源 |
| 安全组 8080 放行截图 | 控制台 → 安全组规则 | 端口是按规范开的 |
| `./deploy.sh up` 成功输出 | 终端截图 | 部署是脚本化的、可复现 |
| `/healthz` 与 `/api/overview` 的 JSON | 终端截图（含公网 IP） | 服务真的活着，模型真的就绪 |
| 浏览器打开 `http://<公网IP>:8080/` 并成功对话一次 | 浏览器截图 | 端到端打通（这是最关键的一张） |
| 码道流水线三个阶段全绿 + 执行历史 | 控制台截图 | 构建/部署确有流水线，不是手工上传 |
| SWR 镜像仓库里的 `followme-cloud:1.0.0` | 控制台截图 | 镜像来源可追溯 |
| 账单/资源用量（试用期可为 0 元） | 费用中心截图 | 成本可交代 |

演示视频 30 秒足够：码道工作台 → 流水线执行中 → 实例上的容器状态 → 浏览器里对话成功一次。
一镜到底，不要剪辑拼接，评委会更信。

## 7. 常见故障

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `未找到 Docker Compose` | 只装了 docker 没装 compose 插件 | `sudo apt-get install -y docker-compose-plugin` |
| `健康检查超时` | 容器起来了但模型配置错，或端口占用 | `./deploy.sh logs`；先看 `/healthz` 里 `model` 字段 |
| `/api/chat` 返回 `MODEL_NOT_CONFIGURED` | `.env` 里 `MAAS_API_KEY` 为空 | 填好 Key 后 `./deploy.sh up` 重建 |
| `/api/chat` 返回 `MODEL_UNAUTHORIZED` | Key 失效或与该区域不匹配 | MaaS 控制台重新创建 Key |
| `/api/chat` 返回 `MODEL_RATE_LIMITED` | 触发 MaaS 侧限流 | 降低并发，或加 `FOLLOWME_RATE_LIMIT` 收紧 |
| 外网打不开、实例内 curl 正常 | 安全组没放行 8080 | 添加 8080/TCP 入方向规则 |
| 页面能开但对话很慢 | 1M 带宽 + 冷启动 | 演示前预热一次请求 |
| 容器重启后任务丢了 | 数据卷没挂上 | 确认 `-v followme-data:/data` 且 `FOLLOWME_DB_PATH=/data/followme.db` |

## 8. 成本与后续

- 试用期实例 0 元；到期后 Flexus L 2C4G 约 52 元/月，4C8G 约 113 元/月。
- **不建议为初赛买托管 RDS/Redis**：演示库与本机同容器即可，生产切换只需替换
  `apps/server/src/followme_server/store.py` 这一层（接口 `ensure_session / append_message /
  messages / create_task / list_tasks / complete_task / stats` 不变）。
- 仓库已开源（https://github.com/JohnDing36/FollowMe），完整包含云端服务、可逆隐私脱敏网关、三组可复核证据与 1,462 项自动化测试（演示视频录制时已完成 1,439 项自动化测试，后续新增 23 项华为云 Skills 专项测试，见 `docs/evidence/codearts/task2_cloud_skills/`）。
- 说明：`apps/server/codearts/pipeline.yaml` 为三段式流水线参考模板，初赛实际公网部署采用 §9 的轻量系统 Python + `systemd` 路线，未在流水线控制台实际触发 Docker/SWR 构建；RDS 与 DCS Redis 开通脚本与存储适配器（`docs/evidence/codearts/task2_cloud_skills/`）目前仅完成 `--dry-run` 模拟演练与本地 Mock 校验，托管数据库接入列为后续计划。
- 代金券到位后可直接把实例换成 4C8G，无需改代码：镜像与配置完全一致。

## 9. 实战记录：已在一台真实实例上跑通（2026-12-08）

上面 §1–§2 写的是 Docker 路线；实际落地时我们用了**更轻的系统 Python 路线**（实例上不装 Docker、不 pip 任何包），
因为 `apps/server` 是纯标准库实现，这样少一层依赖，演示当天更不容易出岔子。两种路线二选一，服务代码完全一致。

| 项目 | 实际值 |
| --- | --- |
| 实例 | `Ubuntu-cn-southwest-2-33S7`（`hcss-ecs-d851`），Flexus L 2C2G / 40G，Ubuntu 24.04.4 LTS |
| 地域 | 西南-贵阳一 `cn-southwest-2` |
| 公网 | 主用 `http://1.95.4.99/`（80→8080 iptables 转发，`followme-port80.service` 持久化）；备用 `http://1.95.4.99:8080/` |
| 托管 | `systemd` 单元 `followme.service`（`Restart=always`），`ExecStart=/usr/bin/python3 -m followme_server` |
| 配置 | `/etc/followme/env`（`600`）放 `MAAS_BASE_URL` / `MAAS_API_KEY` / `MAAS_MODEL=deepseek-v4.1-flash-1017` / `MAAS_REASONING_EFFORT=none` / `FOLLOWME_PORT=8080` |
| 代码位置 | `/opt/followme/apps/server/src`，`PYTHONPATH` 指向它，数据落 `/var/lib/followme/followme.db` |
| 实测 | `/healthz` → `{"status":"ok","model":"ready"}`；`/api/chat` 一次真实对话 1857 ms、103 tokens；浏览器对话 5031 ms |

从零复现（把 IP 与密钥换成自己的）：

```bash
# 1) 放行端口：安全组入方向加 TCP 8080（源 0.0.0.0/0 仅演示期）
# 2) 落代码与配置
sudo mkdir -p /opt/followme /etc/followme /var/lib/followme
#   把仓库 apps/server/src 同步到 /opt/followme/apps/server/src
sudo tee /etc/followme/env >/dev/null <<'EOF'
MAAS_BASE_URL=https://api.modelarts-maas.com/openai/v1
MAAS_API_KEY=填你自己的
MAAS_MODEL=deepseek-v4.1-flash-1017
MAAS_REASONING_EFFORT=none
FOLLOWME_HOST=0.0.0.0
FOLLOWME_PORT=8080
FOLLOWME_DB_PATH=/var/lib/followme/followme.db
EOF
sudo chmod 600 /etc/followme/env
# 3) systemd 单元
sudo tee /etc/systemd/system/followme.service >/dev/null <<'EOF'
[Unit]
Description=FollowMe cloud service
After=network-online.target
[Service]
Type=simple
EnvironmentFile=/etc/followme/env
Environment=PYTHONPATH=/opt/followme/apps/server/src
ExecStart=/usr/bin/python3 -m followme_server
Restart=always
RestartSec=3
[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload && sudo systemctl enable --now followme
# 4) 验证
curl -s http://127.0.0.1:8080/healthz
curl -s -X POST http://127.0.0.1:8080/api/chat -H 'Content-Type: application/json' -d '{"message":"你好"}'
```

截图与 JSON 响应留在 `docs/evidence/deploy/`（`web-console.png`、`web-chat.png`、`live-endpoint.json`）。

> 演示期的安全组把 22 也从 `0.0.0.0/0` 放开了，答辩结束后建议把 22 的来源收敛到自己的出口 IP，只保留 8080 对公网。
