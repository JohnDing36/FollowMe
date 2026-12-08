# 码道（CodeArts Doer）真实使用记录

平台：华为云码道 CodeArts Doer（Web 版工作台）
入口：`https://devcloud.cn-north-4.huaweicloud.com/chat/`（华北-北京四；西南-贵阳一不支持，会跳 nonsupportRegion）
模型：**DeepSeek-V4.1-Flash-1017**（工作台默认模型）
套餐：体验版（0 元 / 1 个月，赠送 4500 积分）
账号：`hid_9ssj6qbf6i4xzkj`（团队自有）
会话 id：`93a4206a-63d2-4b1b-ac5b-0643fd0184d7`
时间：2026-11-13 19:17 发起 → 19:26 完成（页面显示“已完成 1m60s”）

## 1. 那次任务做了什么

给 FollowMe 里程碑二定一份统一数据契约，并要一个真能跑的校验模块。原始提示词 680 字符，要求五条：JSON Schema 2020-12 的 `dataset.schema.json`、列类型只允许 string/number/integer/boolean/date/any、时间统一 ISO 8601 UTC、只用标准库实现 `validate_dataset(dataset: dict) -> list[str]` 且错误信息带路径（如 `dataset.tables[0].rows[0][1]`）、给 `examples/valid.json` 与 `examples/invalid.json`、pytest 至少 3 个用例。

Agent 自己起终端敲命令（`ls -la /workspace`、`mkdir -p schema/ examples/ tests/`、`pip install pytest -q`），中途页面文字长度从 311 字符涨到 25,143 字符。

## 2. 产出（原样保存在 `task1/`）

| 文件 | 说明 |
| --- | --- |
| `task1/schema/dataset.schema.json` | JSON Schema 2020-12 数据契约 |
| `task1/followme/protocol.py` | 307 行，含 `COLUMN_TYPES` 与 `validate_dataset()`，错误带路径 |
| `task1/followme/__init__.py` | 包导出 |
| `task1/examples/valid.json` / `invalid.json` | 合法/非法样例 |
| `task1/tests/test_protocol.py` | 12 个测试函数 + 2 个参数化用例 = 14 例 |
| `task1/conftest.py`, `task1/pyproject.toml` | `followme-protocol 0.1.0`、`testpaths=["tests"]` |

## 3. 独立复验（不听 Agent 自述）

把代码从会话转录里按 ASCII 行前缀抽出来，落到本地重跑：

```
python -m pytest -q
14 passed, 1 warning in 0.11s
```

本次组装证据目录时又重跑了一遍，结果一致（见 `pytest-task1.txt`）。这证明码道那边的产出是真能跑的代码，不是截图表演。

## 4. 材料清单

- `session-transcript.md`：会话转录全文（23361 字符，GBK 转 UTF-8，含完整代码）
- `screenshots/`：控制台开通 → 工作台会话 → 过程轮询 → 用量扣分，共 14 张
  - `doer-north4.png` 码道控制台（华北-北京四）
  - `doer-console.png` / `codearts-doer.png` 进入码道
  - `doer-webchat.png` 工作台，右上可见模型 DeepSeek-V4.1-Flash-1017
  - `doer-task1-2/6/11/17/end/full.png` 任务从发起到“已完成”的过程
  - `doer-usage-after.png` 已用积分 7.34 / 4500
  - `doer-portal-home.png` 套餐与用量
  - `doer-pg3.png` 智能体中心、`doer-pg4.png` 技能与规则中心
- `task1/`：Agent 产出的工程（可直接跑）
- `pytest-task1.txt`：本地复验日志

## 5. 边界（别把话说满）

- 这次只用了内建的“智能体”能力 + 终端命令，**没有**自定义 Skill、也没有自定义 Agent；技能中心当时是空的。如果评委问“你们用码道做过什么”，答“做过协议与校验模块，14 例测试全过”，别说成“整个项目都在码道里做的”。
- 码道**没有**接入本仓库（Web 版只认 AtomGit 授权，不支持 GitHub 直连）。要重现就用 Web 工作台贴提示词。
- 本地开发机**没有装**码道客户端，别在现场说“打开客户端给你看”。
