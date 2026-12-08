# FollowMe v2

**Windows 全桌面只读 AI 办公伴侣** —— 面向严肃办公场景的端云协同副驾驶（华为 ICT 大赛创新赛·赛题一：v2 交付版）。

FollowMe 坚持 **“只读本地权威 + 可逆隐私脱敏网关 + L1/L2 双层混合感知 + 华为云 ModelArts Studio（MaaS）端云分级路由”** 架构：绝不自动替用户点击鼠标或篡改业务文件，而是通过高 DPI 呼吸光环非侵入式引导人类完成核查与确认。

> **接手这个项目？** 先读 [docs/HANDOVER.md](docs/HANDOVER.md)：账号与凭证归属、代码地图、新机器启动、云端维护、证据复核、已知坑、交接检查单，一份到底。

---

## 核心能力

- **Excel / WPS 表格只读核查**：基于进程隔离的只读 COM 观测（原生兼容 Microsoft Excel 与 WPS 表格 `et.exe`），显式范围授权、逐格证据引用、公式与结果本地复核、前后读取差异对比、结构化错误卡片与可交互澄清追问。
- **全桌面通用指引（Universal Guide）**：基于 Windows UI Automation（UIA）与 Per-Monitor DPI V2 坐标对齐，对任意桌面软件提供步骤化引导与防遮挡呼吸光环高亮；L1 零截屏默认感知，仅在用户显式点击「单次视觉扫描定位」时触发内存级 L2 单帧视觉扫描（绝不落盘）。
- **文档智能审阅（Document Studio）**：支持常见办公文档本地解析与结构化审阅问答，结合本地隐私脱敏安全出域。
- **可逆隐私脱敏网关（Validate-Then-Restore）**：出域前按最高特异优先顺序自动替换姓名、手机号、身份证、银行卡、财务金额等敏感信息为单会话占位符；云端响应返回后先完成严格 Schema 与证据锚定校验，最后仅在自然语言说明字段本地无损还原。
- **华为云 ModelArts Studio（MaaS）端云四级路由**：按任务复杂度在 `EDGE_LOCAL` → `CLOUD_FAST` → `CLOUD_STRONG` → `CLOUD_VISION_L2` 之间自动调度，支持 `edge_only` 断网合规模式与诚实标识的 `OFFLINE_SIMULATION` 离线演示兜底。
- **零打扰桌面体验**：极简右下角微停靠悬浮胶囊与实时同步抽屉、工作/娱乐场景识别守护、跨应用任务链（Excel → Word/WPS → 浏览器）与无敏感本地习惯记忆（`habit-memory.json`）、托盘常驻与无闪烁过渡动效。

---

## 安全边界与架构隔离

FollowMe 将纯界面层与特权系统调用层彻底解耦，并由自动化门禁测试持续强制校验：

```text
FollowMe/
├── Start-FollowMe.cmd              # 统一启动入口（检测本地 MaaS 配置自动选择 AI/本地模式）
├── Install-FollowMe.cmd            # 新机独立环境一键安装与校验入口
├── run_followme.py                 # 底层核心采集器独立 CLI 入口
├── src/followme/                   # 核心只读采集器、UDC 安全契约与受控读取协调器
├── tests/                          # 核心采集器与安全契约回归测试（404 项）
├── docs/
│   ├── architecture/               # 数据契约与核心模块接口文档
│   ├── competition/                # 答辩演示指南、评委十问与 A/B 用户研究协议
│   └── development/                # 阶段开发与历史验收记录
└── apps/
    ├── desktop/                    # FollowMe v2 桌面客户端主工程
    │   ├── src/followme_ui/        # 纯 PySide6 界面层（严禁导入 COM/UIA/Win32/网络库）
    │   ├── src/followme_local/     # 本地权限服务、隐私网关、分级路由、UIA/L2 感知与 WPS 适配
    │   ├── src/followme_shared/    # UI 与本地权威共享的纯数据协议与地址校验
    │   ├── tools/                  # local_authority_worker.py（独立特权进程）、压测/基准与快捷方式脚本
    │   ├── assets/followme.ico     # Ribbon-F 多分辨率品牌图标
    │   └── tests/                  # 桌面端全量回归与架构边界测试（975 项）
    └── server/                     # FollowMe 云端服务：MaaS 代理 + 会话/任务持久化
        ├── src/followme_server/    # 标准库 HTTP 服务（api/config/maas/store/web），零第三方依赖
        ├── tests/                  # 服务端回归测试（39 项，全部离线）
        ├── codearts/pipeline.yaml  # 码道流水线参考模板（构建 → 推 SWR → 主机部署）
        └── DEPLOY.md               # 华为云 Flexus 部署步骤、验证命令与证据清单
```

> **自动化隔离门禁**：`apps/desktop/tests/test_import_boundaries.py` 通过 AST 静态扫描与运行时审计钩子验证 `followme_ui` 零特权/网络导入、零动态代码执行，所有 COM/UIA/HTTP 均收敛在 `apps/desktop/tools/local_authority_worker.py` 单进程通过私有 JSON 管道通信。

---

## 快速上手（Windows x64 / Python 3.11）

### 1. 获取代码

```powershell
git clone https://github.com/JohnDing36/FollowMe.git
cd FollowMe
```

### 2. 准备独立运行环境

使用官方锁定清单创建 `apps/desktop/.venv`（不污染全局 Python，离线环境可替换为 `--wheelhouse <目录>`）：

```powershell
.\Install-FollowMe.cmd --download
.\Install-FollowMe.cmd --check
```

详见 [新机安装指南](apps/desktop/NEW-MACHINE.md)。

### 3. 配置华为云 ModelArts MaaS（可选，不配置也可运行本地/离线模式）

双击 `apps\desktop\Configure-AI-Backend.cmd`，按提示填入你的华为云 ModelArts Studio（MaaS）`MAAS_BASE_URL`、`MAAS_MODEL` 与 `MAAS_API_KEY`。

- 密钥仅写入本机用户目录 `%USERPROFILE%\.followme\server.env`（绝不提交至仓库，亦不经由环境变量静默读取）。
- 配置字段模板见 [apps/desktop/.env.example](apps/desktop/.env.example)，详细指引见 [MaaS 人工配置步骤](apps/desktop/MaaS-人工配置步骤.txt)。

### 4. 启动应用与创建桌面快捷方式

```powershell
# 预检环境与进程隔离边界（不读取任何工作簿）
.\Start-FollowMe.cmd --check

# 启动 FollowMe（检测到 server.env 时自动启用 MaaS，否则以本地模式启动）
.\Start-FollowMe.cmd
```

如需在桌面生成带品牌图标的一键启动快捷方式（`FollowMe AI 工作台.lnk`）：

```powershell
powershell -ExecutionPolicy Bypass -File .\apps\desktop\tools\create_desktop_shortcut.ps1
```

---

## 自动化验证与量化工具

在仓库根目录执行（使用独立虚拟环境解释器）：

```powershell
# 1. 架构隔离边界零违规门禁
& ".\apps\desktop\.venv\Scripts\python.exe" -m pytest ".\apps\desktop\tests\test_import_boundaries.py" -v

# 2. 全量自动化测试（桌面端 + 核心安全契约）
& ".\apps\desktop\.venv\Scripts\python.exe" -m pytest ".\apps\desktop\tests" -q --tb=short
& ".\apps\desktop\.venv\Scripts\python.exe" -m pytest ".\tests" -q --tb=short

# 3. L1/L2 混合感知对比基准（带宽 / Token / 延迟 / 暴露率）
& ".\apps\desktop\.venv\Scripts\python.exe" -I -B ".\apps\desktop\tools\benchmark_perception.py" --steps 20 --l2-rate 0.05

# 4. 500+ 敏感负载零泄露与全链路压力测试
& ".\apps\desktop\.venv\Scripts\python.exe" -I -B ".\apps\desktop\tools\stress_test.py" --iterations 100
```

最新基线（2026-12-08，v2 交付版）：
- **桌面端测试**：`975 passed`（0 failed）
- **核心库测试**：`404 passed, 2 subtests passed`（0 failed）
- **服务端测试**：`39 passed`（0 failed，纯离线；`cd apps\server; python -m pytest -q`）
- **隔离门禁**：`test_import_boundaries.py` 0 违规，`Start-FollowMe.cmd --check` 通过（`gui_core_loaded: false`, `separate_authority_check: true`）
- **云端部署**：`apps/server` 已部署在华为云西南-贵阳一 Flexus L 实例上，公网 <http://1.95.4.99:8080/> 可访问，`/healthz` 返回 `model: ready`，`/api/chat` 实测走 `deepseek-v4.1-flash-1017`（证据见 [docs/evidence/deploy/](docs/evidence/deploy/README.md)）

---

## 文档导航

| 文档 | 说明 |
| :--- | :--- |
| [apps/desktop/README.md](apps/desktop/README.md) | 桌面端模块说明、启动入口与开发测试指南 |
| [apps/server/README.md](apps/server/README.md) | 云端服务接口、目录结构与本地运行/测试方式 |
| [apps/server/DEPLOY.md](apps/server/DEPLOY.md) | 华为云 Flexus 部署步骤、码道流水线配置与材料证据清单 |
| [apps/desktop/NEW-MACHINE.md](apps/desktop/NEW-MACHINE.md) | 新电脑独立环境安装与离线 wheelhouse 部署 |
| [apps/desktop/MaaS-人工配置步骤.txt](apps/desktop/MaaS-人工配置步骤.txt) | 华为云 ModelArts MaaS 密钥本机配置步骤 |
| [docs/competition/COMPETITION_DEFENSE_GUIDE.md](docs/competition/COMPETITION_DEFENSE_GUIDE.md) | 8 分钟答辩脚本、双模演示编排与评委十问手册 |
| [docs/competition/AB_USER_STUDY_PROTOCOL.md](docs/competition/AB_USER_STUDY_PROTOCOL.md) | 受控 A/B 用户实证研究方案与记录表 |
| [docs/architecture/DATA_CONTRACTS.md](docs/architecture/DATA_CONTRACTS.md) | 核心 UDC 安全与数据契约规范 |
| [docs/SETUP.md](docs/SETUP.md) | 原核心只读采集器环境与历史操作说明 |
| [docs/evidence/README.md](docs/evidence/README.md) | 开发与运行证据：码道会话记录、MaaS 实调日志与可复核脚本 |
| [docs/evidence/deploy/README.md](docs/evidence/deploy/README.md) | 公网部署证据：实例信息、`/healthz` 与 `/api/chat` 原始响应、浏览器实测截图 |
| [docs/HANDOVER.md](docs/HANDOVER.md) | **交接文档**：账号与凭证归属、代码地图、本机/云端启动、证据复核与已知坑 |

---

## 附：原核心 Excel 只读采集器（`src/followme`）

仓库根保留独立可测的只读 Excel COM 采集核心与 UDC 安全协调器（支持 `python -B run_followme.py --workbook "<工作簿名>" --seconds 300` 与 `python -B -m unittest discover -s tests -v`）。该模块仅通过 `GetActiveObject` 只读观测，不启动或修改 Excel，详情见 [docs/模块结构与接口.md](docs/模块结构与接口.md) 与 [docs/整合验收结果.md](docs/整合验收结果.md)。

> **安全提醒**：严禁将真实 API Key、`server.env`、个人业务工作簿或私人录屏提交至 Git 仓库；仓库中仅包含合成测试数据与配置模板。
