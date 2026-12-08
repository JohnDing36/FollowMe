# FollowMe 桌面应用（`apps/desktop`）

FollowMe v2 的 Windows 桌面主工程（PySide6 + 独立特权工作进程架构）。所有界面逻辑位于 `src/followme_ui/`，所有只读 Excel/WPS COM、Windows UIA、L2 内存抓帧、隐私脱敏网关与华为云 ModelArts MaaS 网络传输均隔离在 `src/followme_local/` 与 `tools/local_authority_worker.py` 中。

---

## 启动与配置入口

| 入口脚本 | 作用 |
| :--- | :--- |
| 根目录 `Start-FollowMe.cmd` | 统一入口：检测到 `%USERPROFILE%\.followme\server.env` 时自动调用 `Start-AI-Task.cmd`，否则调用 `Start-Local-Task.cmd` |
| `Start-AI-Task.cmd` | 以 `--with-model` 启动，接入本机配置的华为云 ModelArts MaaS |
| `Start-Local-Task.cmd` | 仅本地模式启动（不加载模型配置，不发起云端请求） |
| `Configure-AI-Backend.cmd` | 交互式写入 `%USERPROFILE%\.followme\server.env`（Key 不回显、不入库） |
| `Setup-Clean-Env.cmd`（或根目录 `Install-FollowMe.cmd`） | 基于锁定清单创建独立 `.venv` 并校验导入边界 |
| `Start-FollowMe-Demo.cmd` / `Start-Excel-Demo.cmd` | 独立隔离的历史合成演示壳（与真实任务通道分离） |

预检命令（不打开工作簿、不调用模型）：

```powershell
& '.\Start-Local-Task.cmd' --check
```

---

## 目录与模块说明

```text
apps/desktop/
├── src/
│   ├── followme_ui/              # 纯 PySide6 前端（零 COM/UIA/Win32/HTTP 导入）
│   │   ├── local_setup.py        # 主工作台窗口、托盘常驻、会话生命周期与权限控制
│   │   ├── e18_ui.py             # 极简首页、智能意图路由、专注卡片与内联澄清回复
│   │   ├── local_floating.py     # 右下角微停靠悬浮胶囊与实时同步控制抽屉
│   │   ├── studio_pages.py       # 通用桌面指引、文档审阅、历史与架构遥测页面
│   │   ├── visual_guide.py       # 高 DPI / 多屏暖赤陶色呼吸光环覆盖层
│   │   ├── desktop_guardian.py   # 工作/娱乐识别与零抢焦点气泡提醒
│   │   ├── design_system.py      # 暖 editorial 浅/深主题令牌、矢量图标与无闪烁过渡
│   │   └── result_review.py      # 本地确定性结果复核与公式盘点
│   ├── followme_local/           # 特权本地权威层（仅由独立工作进程加载）
│   │   ├── service.py            # 核心任务状态机、门禁与业务编排
│   │   ├── privacy_gateway.py    # 本地可逆隐私脱敏网关（Validate-Then-Restore）
│   │   ├── tiered_router.py      # 端云四级路由（EDGE/FAST/STRONG/VISION）与离线模拟
│   │   ├── model_port.py         # HTTPS 严格校验传输层（拒绝明文 HTTP 与凭据泄漏）
│   │   ├── model_client.py       # OpenAI 兼容模型请求编排与 Schema 强校验
│   │   ├── universal_guide.py    # Per-Monitor DPI V2 UIA 控件定位与通用桌面引导
│   │   ├── vision_perception.py  # 显式授权 L2 单帧纯标准库内存 PNG 抓帧
│   │   ├── wps_adapter.py        # WPS 表格（et.exe）/ 文字（wps.exe）原生兼容适配
│   │   ├── document_studio.py    # 本地文档解析与只读审阅
│   │   ├── task_chains.py        # 跨应用任务链（Excel → Word/WPS → 浏览器）
│   │   ├── habit_memory.py       # 无 PII 通用防错习惯持久化
│   │   └── telemetry.py          # 端云路由、脱敏与延迟实时遥测采集
│   └── followme_shared/          # 跨进程纯数据协议、单元格地址与对账核验
├── tools/
│   ├── local_authority_worker.py # 独立特权子进程（私有 JSON 管道服务端）
│   ├── local_excel_connector.py  # 只读 Excel/WPS COM STA 连接器
│   ├── benchmark_perception.py   # L1/L2 混合感知与纯截屏基线对比脚本
│   ├── stress_test.py            # 500+ 敏感样本零泄露与全链路压力测试
│   └── create_desktop_shortcut.ps1 # 桌面品牌快捷方式生成脚本
├── assets/followme.ico           # 多分辨率 Ribbon-F 图标
├── outputs/followme-excel-demo-20261120/FollowMe-Demo.xlsx # 合成练习工作簿
├── vendor/baseline/FollowMe/     # 锁定基线核心源码（供独立环境 .pth 与工作进程加载）
└── tests/                        # 975 项自动化测试（含 test_import_boundaries.py）
```

---

## 测试与环境安装

在新电脑安装独立环境请阅读 [NEW-MACHINE.md](NEW-MACHINE.md)；配置华为云 ModelArts MaaS 请阅读 [MaaS-人工配置步骤.txt](MaaS-人工配置步骤.txt)。

在 `apps/desktop` 目录运行完整回归测试：

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q --tb=short
.\.venv\Scripts\python.exe -m pytest tests\test_import_boundaries.py -v
```

> 历史阶段记录与早期专项手册保留在 [E9-OBSERVATION-GUIDE.md](E9-OBSERVATION-GUIDE.md) 及 `E3-LOCAL-GUIDE.md`–`E6-LOCAL-GUIDE.md` 中供追溯，实际启动与最新能力以本文件及仓库根目录 [README.md](../../README.md) 为准。
