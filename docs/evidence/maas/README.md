# 华为云 MaaS 真实调用证据

交付版本的模型通道走的是华为云 MaaS 的 OpenAI 兼容接口，不是任何境外接口。

## 配置（`~/.followme/server.env`，由用户在设置页填写，不入库）

| 键 | 值 |
| --- | --- |
| `MAAS_BASE_URL` | `https://api.modelarts-maas.com/openai/v1` |
| `MAAS_MODEL` | `deepseek-v4.1-flash-1017` |
| `MAAS_FAST_MODEL` / `MAAS_VISION_MODEL` | 同上 |
| `MAAS_REASONING_EFFORT` | `none` |
| `MAAS_TIMEOUT` | `30` |
| `MAAS_MAX_RETRIES` | `0`（不自动重试收费请求） |
| `MAAS_API_KEY` | 86 位，仅存本机，不在任何证据文件里 |

控制台上对应的服务名是 **DeepSeek-V4.1-Flash-1017**（版本 20261017），按 token 计费 ¥2.00 / ¥8.00 每百万 token —— 见 `screenshots/maas-api-call.png`。

## 实测（2026-12-08T13:06:50+08:00，真实计费 2 次调用）

| 阶段 | 结果 | 耗时 | tokens（服务端回传，非估算） |
| --- | --- | --- | --- |
| `understand`（目标理解） | 成功，输出结构化理解 | 4815 ms | 647 + 292 = **939** |
| `analyze`（表格分析） | 成功，给出 1 步动作 + 引用 evidence id | 2612 ms | 1096 + 172 = **1268** |

`analyze` 的回答里，模型读出 B2:B4 = 12000 / 9800 / 13500 都在、且没有合计格，于是给出“B5 输入 `=SUM(B2:B4)`”这一步，并把 B5 对应的 evidence id 作为 `target_evidence_id` 引用回来（`done_when` 要求“等于 12000+9800+13500 的结果”）。也就是说它读的是我们发过去的真实单元格数据，不是编话术。

原始返回见 `maas-live-call.json` 的 `transport_log[].response.content_head`。同一提示词两次跑的输出措辞会变（另一次直接给出 35300），耗时 2.6–4.8 s，token 数也有浮动，属正常。

## 复跑

```bash
python docs/evidence/maas/run_live_evidence.py
```

脚本用产品自己的 `followme_local.model_client`（`load_backend_model` → `ChatCompletionsModel`），只在传输层 `_post` 上套一层记录器，不改请求内容。注意 `analyze` 的 `authorized_snapshot_json` 要传**逐格的 JSON 字符串序列**（tuple/list），传单个数组字符串会 0 ms 失败。

## 材料

- `maas-live-call.json` — 完整元数据：endpoint、model、每次调用的耗时/usage/finish_reason、响应内容头 600 字符（**不含 Authorization**）
- `run_live_evidence.py` — 采集脚本（可复跑）
- `screenshots/maas-console-home.png` — MaaS 控制台总览
- `screenshots/maas3-models.png` / `maas4-model.png` — 模型广场与模型详情
- `screenshots/maas-api-call.png` — API 调用说明页，服务名与计费单价
