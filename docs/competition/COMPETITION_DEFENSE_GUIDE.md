# FollowMe 华为 ICT 大赛创新赛 · 全国总决赛答辩与现场演示指南

> **定位**：华为 ICT 大赛创新赛（国一冲刺）8 分钟现场答辩脚本、双模演示编排、技术护城河提炼与评委高频十问应答手册  
> **运行入口**：桌面快捷方式 `FollowMe AI 工作台.lnk` → 仓库根目录 `Start-FollowMe.cmd`
> **安全红线**：答辩与录屏全程禁止打开或展示 `%USERPROFILE%\.followme\server.env`；离线模拟模式必须坦诚标注 `离线模拟响应（非真实AI）`，严禁冒充真实云端调用。

---

## 1. 答辩核心叙事主线（30 秒电梯演讲）

> **“传统桌面 AI 助手面临一个‘不可能三角’：全屏截图上云导致企业敏感隐私泄露、高频传输图片导致延迟高与 Token 成本爆炸、纯视觉猜测或 RPA 代点又极易点错篡改业务文件。**
> **FollowMe 给出的破局方案是‘只读本地权威 + 可逆脱敏网关 + L1/L2 双层混合感知 + 华为云 ModelArts MaaS 端云分级路由’：**
> **默认情况下，FollowMe 通过 L1 COM/UIA 零截图感知窗口与单元格；出域前，本地可逆脱敏网关自动将姓名、手机、身份证、银行卡与真实财务金额替换为占位符，回传后先做严格 Schema 校验再仅在自然语言字段本地还原；云端依托华为云 ModelArts MaaS 轻量/深度双模型分级调度，最后通过高 DPI 呼吸光环非侵入式指引人类完成关键确认——既保住了企业数据底线，又让交互延迟、带宽与 Token 成本下降一个数量级。”**

### 与华为 ICT 创新赛评分维度的精准对齐
1. **云边端协同与华为云生态结合**：客户端边缘感知与隐私脱敏 + 华为云 ModelArts Studio（MaaS）`fast_model` / `model` / `vision_model` 分级编排，天然契合“数据不出域、算力按需分级”。
2. **自主安全与工程可控**：`followme_ui`（纯界面）与 `followme_local` / `local_authority_worker.py`（特权 COM/UIA/网络进程）通过私有 JSON 管道严格隔离，受 `test_import_boundaries.py` 自动化门禁约束；原生适配 **WPS 表格（`et.exe`）与 WPS 文字（`wps.exe`）** 国产办公生态。
3. **可验证的量化闭环**：配套可复现感知基准脚本 `benchmark_perception.py`、百次级压力测试 `stress_test.py` 与受控 A/B 用户研究方案 `AB_USER_STUDY_PROTOCOL.md`。

---

## 2. 赛前环境准备与双模兜底预案（Live + Offline Fallback）

### 2.1 演示机赛前 10 分钟检查清单
1. **快捷方式启动**：双击桌面 **`FollowMe AI 工作台.lnk`**（或运行根目录 `Start-FollowMe.cmd`）。
   - 若本机存在 `%USERPROFILE%\.followme\server.env`，`Start-FollowMe.cmd` 自动调用 `apps\desktop\Start-AI-Task.cmd`（`--with-model` 启用 ModelArts MaaS）；否则自动进入 `Start-Local-Task.cmd`。
2. **准备演示沙箱窗口（全部使用合成数据，无真实 PII）**：
   - 窗口 ①：WPS 表格 / Excel 打开合成《订单与薪酬核对表.xlsx》（含合成姓名、虚拟手机号、18 位虚拟身份证、银行卡号及错误公式 `=SUM(...)` 异常行）；
   - 窗口 ②：WPS 文字 / Word 打开合成《季度核查报告.docx》（含待排版标题与导出 PDF 场景）；
   - 窗口 ③：浏览器打开本地合成申报表单页（用于跨应用任务链第 3 步演示）。
3. **WPS 12 与多屏演示机前置检查**：
   - 若使用 WPS Office 12，请确认已开启**多组件独立窗口模式**（`HKCU\Software\Kingsoft\Office\6.0\wpsoffice\Application Settings` 中 `AppComponentMode = prome_independ`），确保表格（`et.exe`）与文字（`wps.exe`）分离为独立进程；
   - 上台前提前预热打开一次 WPS 表格与 WPS 文字，关闭首次启动引导弹窗，避免阻塞 COM 读取；
   - 确认主屏与投影仪 DPI 正常（推荐演示机使用 `Win+P` 复制屏模式，FollowMe 亦已支持扩展屏坐标映射），将 FollowMe 微停靠栏（`[图标] · 提示 · 引导`）停靠在屏幕右下角。

### 2.2 华为云 ModelArts MaaS 实景模式 vs. 离线模拟兜底模式

| 场景状态 | 触发方式 | 界面状态标识 | 答辩话术处理 |
| :--- | :--- | :--- | :--- |
| **Plan A：现场联网实景模式（首选）** | 提前在演示机部署好 `%USERPROFILE%\.followme\server.env`（配置 `MAAS_BASE_URL`、`MAAS_API_KEY`、`MAAS_MODEL`、`MAAS_MODEL_FAST`、`MAAS_MODEL_VISION`），以 `Start-FollowMe.cmd` 启动 | 遥测面板路由选择 **`自动分级 (auto)`**，状态显示 `已成功调用` / `已配置，未验证` | 实时展示向华为云 ModelArts MaaS 发送的脱敏请求计数、真实延迟（ms）与真实 Token 节省。 |
| **Plan B：会场断网/限流秒级兜底（Fallback）** | 在侧边栏打开 **「架构遥测」** 页面，将路由下拉框切换为 **`离线模拟演示`**（底层触发 `SET_ROUTING_MODE` -> `"simulate_offline"`，切换 `ProtectedModelProxy(SimulatedMaaSModel)`） | 状态清晰展示 **`离线模拟`**，回答气泡明确标注 **`离线模拟响应（非真实AI）`**（`analysis_source="OFFLINE_SIMULATION"`） | **诚实透明告知评委**：“为应对考场隔离网络环境，我们一键切入确定性离线模拟通道；大家依然可以完整检验前端脱敏网关替换、分级路由决策、L2 呼吸光环与状态机全链路。” |

---

## 3. 8 分钟现场演示精准编排（8-Minute Live Demo Choreography）

> 建议采用 **“1 人主讲控节奏 + 1 人操作演示台（或单人熟练切窗）”**，严格卡准时间节点：

| 时间段 | 环节名称 | 屏幕操作动作 | 核心台词与视觉锚点 |
| :--- | :--- | :--- | :--- |
| **0:00 – 1:00** | **开场痛点与五段式架构全景** | 双击桌面 `FollowMe AI 工作台.lnk`；打开主界面侧边栏 **「架构遥测」**（`TelemetryArchitecturePage`），展示顶部 4 张 KPI 卡片与 `ArchitectureFlowCanvas` 五段链路图。 | “请看左侧五段实时架构链路：**本地感知 L1/L2 → 可逆脱敏网关 → 端云分级路由 → 华为云 ModelArts MaaS → 本地还原与光环指引**。右下角是我们极简零打扰的微停靠悬浮胶囊。” |
| **1:00 – 2:45** | **Demo 1：可逆隐私网关 Before/After + MaaS 分级路由** | 切到含合成敏感列的表格；先点击角落微停靠栏 **「提示」**（触发轻量 `CLOUD_FAST`），再在工作台发起深度异常核查（触发 `CLOUD_STRONG`）。切回 **「架构遥测」** 展示脱敏计数器、最近事件表及实时高亮节点。 | “刚才表格里有真实样式的姓名、手机号、身份证、银行卡和财务金额。在脱敏网关拦截后，出域负载中**所有原生敏感值全部变为 `[PRIVACY:NAME_1]`、`[PRIVACY:ID_1]`、`[PRIVACY:AMT_1]`**。请看遥测面板：日常轻提示自动路由到 `fast_model`，复杂对账审计自动升级到 `model`，返回后先经 Schema 与证据链校验，再在本地气泡内无损还原成原始文字。” |
| **2:45 – 4:30** | **Demo 2：L1 零截屏默认感知 + L2 显式单帧视觉扫描** | 1) 在表格中选中异常单元格，展示 **L1 COM/UIA 瞬间高亮**（零截屏、约十几毫秒）；<br>2) 故意切到一个无标准 UIA 控件的自绘/复杂功能区按钮，点击悬浮胶囊触发澄清小窗 `ClarifyMiniPopover`，由演示者**显式点击「单次视觉扫描定位」**；<br>3) 观察目标区域浮现暖赤陶色 **呼吸光环（`#C96442`/`#E07B57`）**。 | “行业里很多助手每步都在后台静默截屏；而 FollowMe 默认 **L1 零截屏**，直接读取 COM/UIA 结构。只有当 L1 找不到自绘控件时，系统才会弹窗征求用户确认——**只有我主动点下『单次视觉扫描定位』，系统才抓取这一帧窗口画面发给视觉模型**，并在内存编码用完即毁、绝不落盘，随即在目标处点亮暖色呼吸光环。” |
| **4:30 – 6:15** | **Demo 3：WPS 生态适配 + 跨应用任务链 + 习惯记忆** | 1) 切至 **WPS 表格（`et.exe`）** 或 **WPS 文字（`wps.exe`）**，演示对“输出为 PDF”等 WPS 专属词的定位；<br>2) 展开角落控制抽屉，点击 **「启动 Excel→Word→浏览器流」**；<br>3) 手动切至 Word/WPS 文字再切至浏览器，展示角落无抢焦点的 **`WhisperHintBubble` 接力提示** 与抽屉顶部的 **防错习惯条（`habit-memory.json`）**。 | “国内政企大量使用 WPS，我们专门攻克了 `KET.Application` / `RangeFromPoint` 兼容性与 WPS 文字双语同义词映射。展开角落抽屉，启动 **Excel→Word→浏览器** 跨应用任务链，当我们切换应用时，FollowMe 自动感知上下文接力，并从本地不含任何 PII 的习惯记忆中提醒历史易错点。” |
| **6:15 – 7:15** | **量化基准与压测实证** | 切换终端或 PPT 展示预先跑出的 `benchmark_perception.py`、`stress_test.py` 与 `pytest` 结果截图，并简述受控 A/B 实验方案（`AB_USER_STUDY_PROTOCOL.md`）。 | “工程可靠性不能靠嘴说：在 `benchmark_perception.py` 对比中，5% L2 按需视觉策略相比纯截屏方案大幅压缩带宽与 Token；`stress_test.py` 对 500+ 随机敏感负载连续压测实现 **0 泄露**；全仓库自动化测试超过 1,370+ 用例通过，架构边界检查 **0 违规**。” |
| **7:15 – 8:00** | **总结与商业落地展望** | 回到 FollowMe 架构全景收尾。 | “FollowMe 不替代人做危险的自动化点击，而是做**看得懂本地语义、守得住企业隐私、算得清云端成本**的桌面副驾驶。谢谢各位评委，请批评指正！” |

---

## 4. 技术护城河与核心创新点提炼

1. **进程级只读权限隔离与架构门禁（Architectural Boundary Gate）**
   - UI 层（`followme_ui`）严格禁止直接导入 `followme_local`、Win32（`win32gui` / `win32com` / `pythoncom`）或网络库；所有特权操作收敛在单线程 STA/工作者进程 `apps/desktop/tools/local_authority_worker.py` 中，通过帧长受限的私有 JSON 管道通信。
   - 该约束不是口头规范，而是由 `apps/desktop/tests/test_import_boundaries.py` 在每次测试中通过 AST 静态扫描 + 运行时 Socket/子进程探针强力守护。
2. **先校验、再局部还原（Validate-Then-Restore Security Invariant）**
   - 脱敏网关（`privacy_gateway.py`）先以最特异优先顺序（`ID_CARD` → `BANK_CARD` → `PHONE` → `AMOUNT` → `NAME`）及表头上下文进行单会话可逆替换；
   - 云端响应返回后，**必须先完成 Pydantic Schema 校验与 `evidence_id` / `target_address` / `target_control` 证据锚定校验**，最后**仅对自然语言说明字段**还原 `[PRIVACY:*]` 占位符，彻底杜绝异常输出破坏结构化索引或绕过范围校验。
3. **纯标准库零臃肿内存单帧视觉链路（Zero-Bloat L2 Capture）**
   - 不依赖 `Pillow`/`mss`/`numpy`/`requests`，纯基于 `pywin32` GDI（`PrintWindow` + 黑屏自动回退 `BitBlt`）与 Python 标准库 `zlib`/`struct` 在内存中编码 PNG，严格按逆序释放 GDI 句柄防止泄露，且自动钳位最大化窗口 DWM 负边界，保证多 DPI 下光环坐标精准贴合。
4. **华为云 ModelArts MaaS 端云四级协同路由（`TieredMaaSRouter`）**
   - 根据任务类型、单元格规模、是否含公式/对账特征及用户授权策略，在 `EDGE_LOCAL`（0 Token）→ `CLOUD_FAST`（`fast_model`）→ `CLOUD_STRONG`（`model`）→ `CLOUD_VISION_L2`（`vision_model`）之间动态路由，并支持一键 `edge_only` 断网合规锁死。

---

## 5. 量化指标汇总（Measured 实测槽位 vs. Target 预设目标）

> **答辩诚实原则**：PPT 或讲稿中引用数据时，请先运行下方命令获取本机最新实测数字并填入 **Measured** 列，绝不混用设计目标与实测输出。

### 5.1 赛前一键刷新实测数据的标准命令（在仓库根目录执行）
```powershell
# 1. 架构隔离边界零违规门禁
& ".\apps\desktop\.venv\Scripts\python.exe" -m pytest ".\apps\desktop\tests\test_import_boundaries.py" -v

# 2. 全量测试套件验证（Desktop + Core）
& ".\apps\desktop\.venv\Scripts\python.exe" -m pytest ".\apps\desktop\tests" -q --tb=short
& ".\apps\desktop\.venv\Scripts\python.exe" -m pytest ".\tests" -q --tb=short

# 3. L1+L2 混合感知对比基准（输出耗时/带宽/Token/隐私暴露对比）
& ".\apps\desktop\.venv\Scripts\python.exe" -I -B ".\apps\desktop\tools\benchmark_perception.py" --steps 20 --l2-rate 0.05

# 4. 本机压力与 500+ 载荷零泄露压测
& ".\apps\desktop\.venv\Scripts\python.exe" -I -B ".\apps\desktop\tools\stress_test.py" --iterations 100
```

### 5.2 指标对照总表

| 类别 | 指标项 | 设计目标（Target） | 本机实测 / 基线（Measured） | 来源工具 / 验证依据 |
| :--- | :--- | :--- | :--- | :--- |
| **工程基线** | 核心 + 桌面端自动化测试 | 100% 通过 | **`1,379` 项通过**：Desktop `975 passed` + Core `404 passed / 2 subtests`，0 失败；`test_import_boundaries` `2 passed`（2026-12-08 `release/followme-v2` 实测） | `pytest` |
| **安全边界** | UI/特权层隔离违规数 | 0 violations | **`0 violations`**（`test_import_boundaries.py` 2 passed，赛前复核） | `test_import_boundaries.py` |
| **隐私网关** | 500+ 随机敏感样本出域泄露 | 0 raw leaks | **`leaks=0 / 500` 样本**（masked 3000 项、restoration_failures=0；`--iterations 100`，2026-12-05） | `stress_test.py` |
| **隐私网关** | 脱敏/还原 p95 延迟 | < 5 ms / 次 | **p50 1.641 / p95 2.094 / p99 2.623 ms**（500 样本，达标） | `stress_test.py` |
| **感知对比** | L1 平均感知延迟 vs 纯截屏 | < 25 ms | **live_uia L1 `62.5–63.3 ms`**（WPS 文字自绘窗口 UIA 扫描；synthetic_ci 为 `16.0 ms`）；hybrid `130.9–132.5 ms` vs 纯截屏 baseline `934.6–936.1 ms` → **7.06–7.14x 加速**（3 次复跑） | `benchmark_perception.py` |
| **感知对比** | 单步带宽与 Token 节省率 | 节省 ≥ 90%（`l2_rate=0.05`） | synthetic_ci：`564 vs 11,280 B/step`（**-95.0%**）、`65.8 vs 1,315 tok/step`（**-95.0%**）；`benchmark_perception.py` 已修正为 `live_uia` 同口径真实帧对比（赛前将 WPS/Excel 置前台重跑命令 3 回填最新 `live_uia` 同口径数字） | `benchmark_perception.py` |
| **感知隐私** | 屏幕画面云端暴露率 | ≤ 5%（vs 纯截屏 100%） | **`5.0%`**（20 步中 1 次 L2 单帧；vs 纯截屏 baseline 100%） | `benchmark_perception.py` |
| **用户实证** | A/B 受试者 TCT / SUS / 隐私分 | TCT -25%，SUS ≥ 80 | *尚未开展*：A/B 需真实受试者（N≥16，推荐 24），本机已完成协议与记录表准备，未做未测先填 | `AB_USER_STUDY_PROTOCOL.md` |

> **本次实测记录（2026-12-05，Windows / 单屏 2560×1600@150%）**：
> - `live_uia` 下 L1 若针对 WPS 文字（自绘界面，UIA 暴露控件极少）扫描，延迟约 `62.5–63.3 ms`；Excel/WPS 表格 COM 路径与标准 UIA 窗口为原设计的主场景（约十几毫秒）。答辩引用时请注明测量条件，勿把 `live_uia` 与 `synthetic_ci` 混用；
> - `benchmark_perception.py` 已统一 `live_uia` 下 Hybrid L2 与纯截屏 Baseline 的同窗口实测 PNG 帧大小口径（在 `l2_rate=0.05` 下带宽与 Token 节省均为约 95%）。

---

## 6. 评委高频十问与标准应答（Top 10 Judge Q&A）

### Q1：现在业界很多开源项目都直接用纯多模态大模型（Pure-VLM）看截屏操作桌面，你们为什么还要做复杂的 L1 COM/UIA + L2 混合架构？
> **应答要点**：纯截屏 VLM 存在三大硬伤——① **隐私裸奔**：整屏截图会把后台聊天窗口、薪酬表等无关敏感内容一并传上云；② **结构失真**：在密密麻麻的 Excel 表格里，1280px 缩放后的图像极易看错行号、读错隐藏公式（如 `=SUM(B2:B10)` 与写死数值视觉上完全一样）；③ **成本不可控**：每步发图消耗数千视觉 Token 和 1–3 秒延迟。FollowMe 默认走 **L1 COM/UIA（零截图、读公式与准确地址、十毫秒级响应）**，仅在 L1 失效且用户明确点击授权时才拍 **1 帧窗口图像（L2）**，兼顾语义精度、隐私边界与成本。

### Q2：本地脱敏把真实姓名和金额替换成 `[PRIVACY:NAME_1]`、`[PRIVACY:AMT_1]` 后，云端大模型会不会丢失上下文推理能力？又如何防止模型返回乱码导致还原失败？
> **应答要点**：我们做了两项关键设计：① **会话内去重对齐**：同一会话中相同的姓名或金额映射到同一个编号占位符（例如表格某行与用户提问中出现的同一客户都叫 `[PRIVACY:NAME_1]`），大模型依然能准确完成关联归因与异常排查；同时在需要计算差额的对账聚合字段上支持语义化脱敏隔离；② **Validate-Then-Restore 原则**：模型输出返回后，先做严格 Pydantic 结构校验与证据锚点校验（保证不破坏 `address`、`evidence_id`、`target_control` 等结构化索引），最后**仅对自然语言解释字段**执行正则还原；即使模型未复述某占位符也不会崩溃。

### Q3：如果出现正则表达式或表头规则没有覆盖到的自由文本人名，数据真的能做到“绝对安全不出域”吗？
> **应答要点**：工程上不能对任何单一正则做“100% 绝对拦截”的夸大承诺，我们的方案是**纵深防御（Defense-in-Depth）**：第一层通过 L1 结构化读取优先提取单元格类型、列头语义和公式依赖，减少盲目全文上云；第二层针对高频高危实体（18/15 位身份证、13–19 位银行卡、手机/座机、多币种金额、带标签或敏感列头人名）实施严格出域前替换与 `contains_raw_sensitive` 二次自检拦截；第三层向企业用户提供一键 **`仅本地边缘模式（edge_only）`**，在极密内网场景下直接断绝任何云端出站请求（`EDGE_ONLY_MODE` 硬拦截）。

### Q4：为什么 FollowMe 坚持“只读引导 + 呼吸光环提醒人类点击”，而不像 RPA 那样自动替用户点鼠标、改表格？
> **应答要点**：在财务对账、公文盖章、系统提交等严肃办公场景中，**“最后一公里的决策责任必须留在人手里”**。自动代点一旦因为窗口遮挡或模型幻觉点错“确认付款/删除”，会带来不可挽回的业务事故；同时企业 IT 往往严禁三方脚本写入核心生产账套。FollowMe 通过只读接管 + 高精度定位光环，既免除了企业数据被误篡改的风险，又通过减少“找菜单、查公式、对数据”的认知摩擦，成为真正安全可落地的“人类副驾驶”。

### Q5：你们和华为云 ModelArts MaaS 的结合点在哪里？仅仅是调了 OpenAI 兼容接口吗？
> **应答要点**：OpenAI 兼容协议只是传输层标准，核心结合点在于 **ModelArts Studio（MaaS）多模型分级编排与隐私合规架构适配**：
> 1）针对桌面办公“高频碎步提示 + 低频深度审计 + 偶发视觉定位”的负载分布，FollowMe 在客户端侧建立了 `TieredMaaSRouter`，既支持对接不同规格模型（`MAAS_MODEL_FAST` / `MAAS_MODEL` / `MAAS_MODEL_VISION`），也支持在单一大模型（如 `deepseek-v4.1-flash-1017`）下按路由层级差异化控制 `max_tokens` 与 `reasoning_effort`（轻提示强制无思考极速通道、深度审计开启高配推理与完整输出上限）；
> 2）结合华为云企业级数据安全诉求，我们在端侧完成可逆脱敏后再对接 MaaS，显著降低企业在 ModelArts 侧的数据合规顾虑与 Token 账单。

### Q6：现场演示或企业专网断网时，系统会不会崩溃？如果切换到离线模拟，会不会误导用户？
> **应答要点**：绝不崩溃，也绝不欺骗用户。当未配置密钥或主动切换为 **`离线模拟演示（simulate_offline）`** 时，服务仍严格走完权限、配额、脱敏、状态机全链路，但响应由本地确定性 `SimulatedMaaSModel` 生成，并强制标记 `analysis_source="OFFLINE_SIMULATION"`，UI 上明确显示 **`离线模拟`** 与 **`离线模拟响应（非真实AI）`**；而在已配置真实云端但发生网络超时或 HTTP 报错时，L2 与分析服务**严格失败显露（Fail-Loud）**，绝不拿虚假模拟坐标冒充真实模型结果。

### Q7：跨应用任务链（Excel → Word → 浏览器）和习惯记忆是如何做到不卡死界面且不泄露隐私的？
> **应答要点**：① **全异步非阻塞通信**：UI 线程不碰任何 Win32 前台轮询或磁盘读写，所有 `WATCH_FOREGROUND`、`CHAIN_*`、`HABIT_*` 均通过异步队列交由 `local_authority_worker.py` 执行后回调信号刷新界面，且 `WhisperHintBubble` 接力提示绝不抢占用户当前输入焦点；② **无敏感习惯持久化**：`habit-memory.json` 在每次写入前强制经过 `LocalPrivacyGateway` 与路径清洗检查，仅保存“应用类别 + 触发信号类型 + 通用防错提示”，绝不保存具体文件名、路径、单元格数值或 PII。

### Q8：WPS 与 Microsoft Excel 在底层 COM 接口上存在不少差异，你们在适配 `et.exe` 和 `wps.exe` 时具体解决了哪些坑？
> **应答要点**：我们在真实适配中踩过并解决了三类典型兼容问题：① **ProgID 获取顺序与非前台 Z 序识别**：用户点击 FollowMe 按钮时前台是客户端自身，我们按可见窗口 Z 序探测最近活跃的 `et.exe` 或 `excel.exe`（并结合 `Application.Name/Path` 识别 WPS 兼容对象），动态优先连接 `KET.Application` / `ET.Application` 或 `Excel.Application`，避免双装环境下连错宿主进程；② **属性缺失保护**：WPS 某些版本缺少 `Ready`、`CalculationState` 或 `CountLarge` 属性，我们在 `local_excel_connector.py` 中统一封装了安全属性回退读取器；③ **坐标反查差异**：当 WPS 表格的 `RangeFromPoint(x, y)` 不可用或抛异常时，平滑降级为校验 `PointsToScreenPixelsX/Y` 有效矩形边界且必须落在窗口可见区域内，同时对微软 Excel 保持严格的 `RangeFromPoint` 往返核验。

### Q9：在多显示器、不同 DPI 缩放（比如笔记本 150% + 投影仪 100%）下，L2 视觉扫描和呼吸光环会不会画歪？
> **应答要点**：这是桌面工程最容易翻车的细节。我们的应对链条是：① 抓帧前在工作线程显式启用 `SetThreadDpiAwarenessContext(-4)`（Per-Monitor V2），并通过 `MonitorFromWindow` + `GetMonitorInfo` 钳位 Windows 最大化窗口自带的 `-8px` DWM 隐形边框，消除坐标偏移；② 视觉模型返回的 `[0..1000]` 归一化坐标由 `local_authority_worker` 映射为屏幕物理矩形，再交由 `VisualGuide.present_rect(...)` 结合 `QGuiApplication.screens()` 与 `map_multiscreen_target(...)` 完成主屏及扩展屏逻辑 DPI 换算与边界校核，确保在混合缩放屏上光环依然精准框住目标控件。

### Q10：这个项目的商业化前景和下一步演进路线是什么？
> **应答要点**：目标客户非常清晰——**对数据敏感但数字化交互琐碎的中大型政企财务、法务审核、政务窗口与信创 WPS 办公团队**。商业模式可采用“**端侧轻量化桌面客户端 + 华为云 ModelArts MaaS 企业专属脱敏推理配额**”的 SaaS/私有化混合交付。下一步演进聚焦三点：① 完成多行业受控 A/B 实证（按 `AB_USER_STUDY_PROTOCOL.md` 落地 `N=24` 统计评估）；② 将 `habit-memory` 升级为团队级无敏感 SOP 经验模板库；③ 深化国产信创 OS（如 OpenEuler/UOS 桌面辅助接口）与鲲鹏/昇腾 MaaS 算力的端边云一体适配。

### Q11：这个作品在华为云上到底跑在哪？只是一台虚拟机吗？

> **应答要点**：分两层说，一层是"跑在哪"，一层是"为什么这么拆"。
>
> **跑在哪**：云端是仓库里的 `apps/server`（纯标准库 HTTP 服务，镜像基于 `python:3.11-slim`，无第三方依赖，2 核 2G 实例即可），
> 用 `apps/server/deploy.sh` 一条命令起容器：`/healthz` 健康检查、`/api/overview` 配置公开视图、`/api/chat` 走华为云
> ModelArts Studio（MaaS）的 `deepseek-v4.1-flash`、`/api/tasks` 存跟进任务。构建与推送走码道（CodeArts）流水线
> `apps/server/codearts/pipeline.yaml`：代码检查 → 构建推 SWR → 主机部署，三段全绿即可截图为证。
>
> **为什么这么拆**：桌面端保持**离线优先**，模型凭据、跨设备会话、可观测性这三件事放云上；
> 桌面端调用云端的入口是 `followme_server.client.CloudSession`（token 走请求头），
> 而 `followme_ui` 依然不出现任何网络调用——云连接以注入的本地端口形式进入，架构门禁不变。
> 换句话说：**不是把桌面应用搬到浏览器里，而是把不该留在用户机器上的三样东西搬出去。**

### Q12：用户数据放在云上，合规怎么说？

> **应答要点**：三点。①**最小化**：落库的只有会话文本与任务标题/截止时间，不上传原始工作簿、截图或剪贴板；
> ②**可核对**：`/api/overview` 会公开"哪些配置项已就绪、哪些没有"，`FOLLOWME_API_TOKEN` 未设置时写接口直接拒绝，
> 部署文档里明确要求密钥只走环境变量与流水线私密参数，不写进仓库（仓库内有 `.env.example` 占位）；
> ③**可下线**：数据在单机 SQLite 一个文件里，删容器与数据卷即彻底移除，换托管 RDS 只需替换 `store.py` 一层。
