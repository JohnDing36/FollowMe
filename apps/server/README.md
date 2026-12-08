# FollowMe 云端服务（apps/server）

桌面端负责在用户机器上读表、给步骤；**云端服务负责三件桌面端不该做的事**：

1. 持有模型访问凭据。桌面端里没有任何 API Key，模型调用统一出口在这里，
   密钥只存在服务器进程的环境变量里。
2. 保存跨设备的会话与跟进任务。会话和任务落在 SQLite 一个文件里，
   换机器打开同一个会话仍然接得上。
3. 提供一个可被浏览器、CodeArts 流水线和巡检脚本共同验证的健康面：
   `/healthz`、`/api/overview`、`/api/metrics`。

这也是"为什么这个项目需要一台华为云服务器"的答案：不是把桌面端搬到云上，
而是把**凭据、状态、可观测性**这三样东西集中托管。

## 目录

```
apps/server/
├── src/followme_server/
│   ├── api.py        路由与业务（与传输层无关，可脱离 socket 测试）
│   ├── config.py     环境变量解析与校验，密钥不进日志、不进响应
│   ├── maas.py       MaaS 兼容接口客户端：单次请求、多轮历史、reasoning_effort 控制、不重定向
│   ├── privacy.py    出域可逆隐私脱敏网关（零明文出域、零明文落库、本地还原）
│   ├── store.py      SQLite 会话/消息/任务存储（换成托管 RDS 只改这一层）
│   ├── server.py     标准库 HTTP 传输与进程入口
│   ├── client.py     调用方一侧的连接对象（桌面端将来持有的那一端）
│   └── web.py        单页控制台（无 CDN、无构建步骤、支持 Markdown 与脱敏实况面板）
├── tests/            全部离线运行（覆盖接口、隐私脱敏、多轮历史与配置校验）
├── codearts/pipeline.yaml  码道流水线参考模板
├── Dockerfile / docker-compose.yml / deploy.sh
└── .env.example
```

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 单页控制台：对话、任务、状态 |
| GET | `/healthz` | 健康检查；数据库不可用时返回 503 |
| GET | `/api/overview` | 配置公开视图 + 计数 + 统计（不含密钥） |
| GET | `/api/metrics` | 请求/模型调用/错误/限流计数 |
| POST | `/api/chat` | `{message, session_id?}` → 模型回复，落库两条消息 |
| GET | `/api/sessions/{id}/messages` | 会话历史（默认 50 条，上限 100） |
| POST | `/api/tasks` | `{title, detail?, due?}` 新建跟进任务 |
| GET | `/api/tasks?status=open\|done` | 任务列表 |
| POST | `/api/tasks/{id}/done` | 完成任务 |

设置 `FOLLOWME_API_TOKEN` 后，所有写接口与会话历史查询要求请求头 `X-FollowMe-Token: <token>` 或 `Authorization: Bearer <token>` 与之一致；
`/api/chat` 受 `FOLLOWME_RATE_LIMIT`（默认 60 次/分钟/IP）保护，并默认开启可逆隐私脱敏网关（零明文出域、零明文落库）。

## 桌面端如何接入

`followme_server.client.CloudSession` 是调用方一侧的全部知识：

```python
from followme_server.client import CloudSession

session = CloudSession("https://your-host", token="...")
session.health()                       # 部署后第一时间验证
session.chat("这张月度销售表该怎么核对")   # → {"reply", "model", "usage", "session_id"}
session.create_task("核对三月运费差异")
```

把它放在服务端目录而不是 `followme_ui` 里是刻意的：桌面端的架构门禁是
「UI 包不出现网络调用」，云端连接以**本地端口**的形式注入，与其它适配器一致，
所以接进来不需要给 UI 开任何网络例外。

## 本地运行

```bash
cd apps/server
python -m pip install -e .          # 可选，装完可以直接 python -m followme_server
export MAAS_BASE_URL=https://api.modelarts-maas.com/openai/v1
export MAAS_API_KEY=...             # 只放环境变量，不要写进任何文件
export MAAS_MODEL=deepseek-v4.1-flash-1017
PYTHONPATH=src python -m followme_server
curl -s http://127.0.0.1:8080/healthz
```

不安装包时只要给出源码路径即可运行（上例中的 `PYTHONPATH=src`）。

Windows PowerShell：

```powershell
$env:PYTHONPATH="src"; $env:MAAS_BASE_URL="..."; $env:MAAS_API_KEY="..."; $env:MAAS_MODEL="deepseek-v4.1-flash-1017"
python -m followme_server
```

## 测试

```bash
cd apps/server
python -m pytest -q
```

用例覆盖：健康检查与降级、密钥不外泄、令牌校验、限流、请求体上限、
模型错误分类（401/429/空回复/坏 JSON）、会话持久化、任务状态机、配置校验。
全部用注入的假传输与临时数据库，不联网、不碰真实凭据。

## 容器

```bash
docker build -f Dockerfile -t followme-cloud:1.0.0 ../..
docker run --rm -p 8080:8080 --env-file .env -v followme-data:/data followme-cloud:1.0.0
```

镜像基于 `python:3.11-slim`，**不安装任何第三方依赖**（服务端只用标准库），
因此构建步骤没有 pip 失败点，2 核 2G 的实例也能几分钟内构建完成。

部署到华为云实例的完整步骤见 [DEPLOY.md](DEPLOY.md)。
