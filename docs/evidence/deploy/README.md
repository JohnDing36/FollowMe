# 公网部署证据（deploy）

这一组材料证明：`apps/server` 的云端服务**真的跑在华为云的一台 ECS 上**，并且它对外提供的模型通道**真的是华为云 MaaS 的 `deepseek-v4.1-flash-1017`**，不是本地模拟、也不是别家的接口。

## 实例

| 项目 | 值 |
| --- | --- |
| 实例名 | `Ubuntu-cn-southwest-2-33S7`（主机名 `hcss-ecs-d851`） |
| 规格 | Flexus 应用服务器 L，2 核 2 GiB，系统盘 40 GiB |
| 镜像 | Ubuntu 24.04.4 LTS |
| 地域 | 西南-贵阳一（`cn-southwest-2`） |
| 公网地址 | 主用 `http://1.95.4.99/`（80→8080 转发，`followme-port80.service`）；备用 `http://1.95.4.99:8080/` |
| 部署内容 | `apps/server/src`（纯标准库，无第三方依赖）|
| 进程 | `systemd` 单元 `followme.service`，监听 `0.0.0.0:8080`，常驻内存约 14 MB |
| 安全组 | `sg-default-smb`：入方向放行 TCP 22 / 80 / 8080，源地址 `0.0.0.0/0` |

## 复核方式（评委/任何人都能自己验）

```bash
curl -s http://1.95.4.99:8080/healthz
# {"status": "ok", "service": "followme-cloud", "version": "1.0.0", "database": "ok", "model": "ready", "uptime_s": 12}

curl -s -X POST http://1.95.4.99:8080/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"用一句话说明你自己是谁"}'
# {"reply":"我是 FollowMe 的云端助手……","model":"deepseek-v4.1-flash-1017",
#  "usage":{"prompt_tokens":73,"completion_tokens":30,"total_tokens":103},"latency_ms":1857,...}
```

浏览器直接打开 <http://1.95.4.99:8080/> 就是云端控制台（对话、会话、跟进任务三块），见下方截图。

## 材料清单

| 文件 | 内容 |
| --- | --- |
| `web-console.png` | 浏览器打开 `http://1.95.4.99/` 的新版控制台首屏（Ribbon-F 品牌视觉、右上角「服务在线 · 模型就绪」、四项能力条与一键演示场景） |
| `web-chat.png` | 在该页点击「隐私脱敏 + SUM 漏算纠错」实测华为云 `deepseek-v4.1-flash-1017`，展示出域脱敏拦截 3 处敏感信息（`[PRIVACY:NAME_1]`/`[PRIVACY:PHONE_1]`/`[PRIVACY:AMT_1]`）及 Markdown 排版与本地无损还原效果 |
| `live-endpoint.json` | `/healthz`、`/api/overview` 与两轮 `/api/chat`（含隐私脱敏、多轮上下文及零明文落库核验）实测响应摘要（已剔除密钥） |

## 口径与安全说明

1. 服务端是**纯标准库**实现，实例上没有 `pip install` 任何东西，也没有 Docker；因此“能不能跑”不依赖网络与第三方源。
2. `MAAS_API_KEY` 只写在实例的 `/etc/followme/env`（权限 `600`，属主 root），**没有**进入仓库、没有进入截图、没有进入本目录的 JSON。
3. 入方向对 `0.0.0.0/0` 放行了 22 / 80 / 8080。22 保持开放是方便随时运维，为此装了 `fail2ban`（sshd jail：5 次失败封 1 小时，`fail2ban-client status sshd` 可查）；8080 由服务端自带的限流兜底（默认 60 次/分钟 + 单会话配额），不需要额外网关。
4. 服务端带 `FOLLOWME_API_TOKEN` 开关：填了它以后所有写接口及会话查询都要带 `X-FollowMe-Token: <token>` 或 `Authorization: Bearer <token>` 请求头，用于对外暴露时收紧写接口；演示期间保持为空以便评委直接点开体验。
