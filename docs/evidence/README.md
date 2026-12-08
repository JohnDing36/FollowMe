# 运行与开发证据（Evidence）

本目录放的是**可复核的原始证据**，不是结论性描述。三个子目录分别对应赛题要求的三项落地证据：

| 目录 | 证明什么 | 关键材料 |
| --- | --- | --- |
| `codearts/` | 项目**确实在华为码道（CodeArts Doer，模型 DeepSeek-V4.1-Flash-1017）上做过真实开发**，且有可运行产出 | 会话转录、过程截图、Agent 产出的协议代码、本地复验的 pytest 结果 |
| `maas/` | 交付版本的模型通道**确实打的是华为云 MaaS**，不是别家的接口 | 真实调用的请求/响应元数据 JSON、控制台截图、可复跑的采集脚本 |
| `deploy/` | 云端服务**确实部署在华为云 ECS 上并可公网访问**，且公网那一端调的就是 MaaS | 公网地址与 `/healthz`、`/api/chat` 原始响应 JSON、浏览器实测截图 |

## 一句话结论

- 码道侧：2026-11-13 19:17–19:26 在 Web 版码道工作台跑完一个完整任务（FollowMe 统一数据协议 v0.1），页面显示“已完成 1m60s”，扣 7.34 积分；产出的 8 个文件已抽到本地独立跑通 `pytest` → **14 passed**。
- MaaS 侧：2026-12-08 用产品自己的 `model_client.py` 走 `https://api.modelarts-maas.com/openai/v1` 实调 `deepseek-v4.1-flash-1017` 两次（`understand` 939 tokens、`analyze` 1268 tokens），耗时 2.6–4.8 s，模型给出的动作与引用都基于我们发过去的真实单元格数据。
- 部署侧：2026-12-08 把 `apps/server` 部署到华为云西南-贵阳一的 Flexus L 实例（主用 `http://1.95.4.99/`、备用 `http://1.95.4.99:8080/`，systemd 托管、纯标准库、常驻约 14 MB），公网 `curl` 与浏览器均可用；该实例上的 `/api/chat` 响应回显 `model: deepseek-v4.1-flash-1017`，即“部署的那台机器”与“MaaS 那条通道”是同一条链路。

## 怎么复核

```bash
# 1) 码道产出物（离线，无需联网）
cd docs/evidence/codearts/task1
python -m pytest -q          # 期望：14 passed

# 2) 真实 MaaS 调用（需要 ~/.followme/server.env 里有 MAAS_API_KEY，会真实计费）
python docs/evidence/maas/run_live_evidence.py
# 结果写到 docs/evidence/maas/maas-live-call.json

# 3) 公网部署（只要网络通就能验，不消耗积分）
curl -s http://1.95.4.99:8080/healthz
curl -s -X POST http://1.95.4.99:8080/api/chat -H 'Content-Type: application/json' -d '{"message":"你好"}'
```

## 口径说明（不建议含糊的地方）

1. **码道是 2026-11 就开通并真实用过的**（体验版 0 元、赠 4500 积分、扣 7.34），不是赛前临时补的。开通流程、订单号、积分流水都在截图里。
2. **v2 交付版本的主干开发发生在 12 月初**，那段时间用的是什么编辑器/什么模型，本目录不伪造记录；能拿出来的硬证据是“码道通道可跑、接口同源、模型同款”这三件事（见 `maas/`）。
3. 本地环境里**没有安装码道客户端**（只有 Web 版使用记录），也没有 `.vscode` 的码道插件 —— 如果需要现场演示码道，请用 Web 工作台 `https://devcloud.cn-north-4.huaweicloud.com/chat/`。
4. 截图里的账号 id（`hid_9ssj6qbf6i4xzkj`）是团队自有账号，未做打码；身份证/学生认证类截图**没有**放进本目录。
5. 部署用的那台 Flexus 实例是按年购买的团队自有实例，公网地址 `1.95.4.99:8080` 在租期内持续可用。初赛环节只交材料、不做现场演示，因此这个地址的用途是**自查与晋级后演示**：材料里的 JSON 与截图就是当时的实测，任何时候都能按 `deploy/README.md` 从零复现。
