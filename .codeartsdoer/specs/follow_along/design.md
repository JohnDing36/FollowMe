# 一、需求与存量功能关系分析

> 分析对象为本仓库 `apps/desktop` 工作面（含 E13–E18 阶段修改）。行号以当前工作区实读为准，不代表 Git HEAD `8aeedb5`。
> 术语沿用 `spec.md` 第 2 章：任务/任务地图、授权对象、观察许可、云发送许可、感知通道、提示、指导、小目标、结束指导、受阻、重要错误、完成核验、待确认、归档、恢复、熟悉度偏好、主动帮助偏好、变化合并与去抖、证据版本。

## 1.1 需求功能与存量功能对比

### 1.1.1 已实现功能

| 需求功能 | 存量功能 | 代码位置 | 匹配度 |
|---------|---------|---------|--------|
| 观察许可与云发送许可相互独立、分别撤销 | 服务层以 `permission.excel_interface` / `permission.cloud_transfer` 两个独立字段维护；`set_cloud` 只改云字段且不触碰接口字段 | `apps/desktop/src/followme_local/service.py:43-59`、`service.py:291-304` | 100% |
| 确认范围前不读取工作簿 | `confirm` 才注册 `ScopeProposal/ScopeRevision/Confirmation` 并置 `excel_interface=True`；`propose` 只生成草稿 | `service.py:61-138`、`apps/desktop/src/followme_local/scope.py:51-66` | 100% |
| 读取在授权范围与版本门禁内执行 | 逐格 `issue_request → execute_read`，每格校验 `completeness`；结束前比对任务版本/权限版本，变化即拒绝发布 | `service.py:225-283` | 100% |
| 读取结果携证据 UUID、轮次与来源 | 返回 `collection/task_revision/permission_version/snapshots/source_qualification` | `service.py:256-266`、`apps/desktop/tools/local_authority_worker.py:37-51` | 100% |
| 分析结果时效校验与迟到丢弃 | 请求前记录 `collection`、`snapshot ids`、版本；返回后逐项比对，不一致抛 `OBSERVATION_CHANGED/PERMISSION_CHANGED` | `service.py:368-374`、`service.py:440-446` | 100% |
| 无自动重试、无备用模型 | 传输层忽略 `MAAS_MAX_RETRIES`（状态固定 `max_retries:0`、`retry_policy:NO_AUTOMATIC_RETRY`）；仅单模型单次请求 | `apps/desktop/src/followme_local/model_port.py:70-74`、`apps/desktop/src/followme_local/model_client.py:331-457` | 100% |
| 失败不伪装完成 | 模型失败抛 `ModelUnavailable`，服务不写 `_analysis`；面板无“已完成”文案 | `model_client.py:441-457`、`service.py:306-402` | 100% |
| 失败卡区分“是否已外发/恢复方式/数据状态” | `describe/card_text` 输出固定六段式卡片，模型操作按 `request_sent` 事实表述 | `apps/desktop/src/followme_ui/error_cards.py:113-164` | 100% |
| 错误信息脱敏（不输出 Key/请求头/服务正文） | 正则覆盖 Bearer/Authorization/api-key/token/sk-/URL userinfo/HTTP 状态行/JSON 正文 | `error_cards.py:11-35` | 100% |
| 本地证据对比（两次读取字面差异） | `ObservationHistory` 以 `(task_id, revision, permission_version)` 与格集合为比较域，轮次必须递增 | `apps/desktop/src/followme_ui/observation_changes.py:18-72` | 100% |
| 单元格定位（可靠几何 + Excel 反查 + DPI 上下文） | `locate_cell` 用 `SetThreadDpiAwarenessContext(-4)`、`PointsToScreenPixelsX/Y`、四角 `RangeFromPoint` 反查、窗口/工作簿/工作表/缩放/滚动复检 | `apps/desktop/tools/local_excel_connector.py:83-144` | 100% |
| 定位失效即停、不写死坐标 | 视觉层每 250ms 重新请求定位，坐标/DPI/单屏校验失败即 `stop()` 并 `invalidated` | `apps/desktop/src/followme_ui/visual_guide.py:10-27`、`visual_guide.py:136-190` | 100% |
| 输入法选字 Enter 不误发 | `ImeSafeLineEdit` 在 preedit 存在时忽略 Enter | `apps/desktop/src/followme_ui/qt_input.py:6-24` | 100% |
| 主窗与浮窗共享同一权威状态 | 浮窗 `floating_view()` 从主窗 `_state/_advice/buttons` 读，不持有副本；`presentation_changed` 单向刷新 | `apps/desktop/src/followme_ui/local_setup.py:369-393`、`apps/desktop/src/followme_ui/local_floating.py:189-210` | 100% |
| 暂停/撤销排队而不中断物理读取 | `_call` 在 busy 时仅对可停止操作排队，`_done` 丢弃中间结果并等待服务确认 | `local_setup.py:815-885` | 100% |
| 关闭释放未确认不得当作成功 | `CLEANUP_UNCONFIRMED` 分支保留状态、禁止继续读取 | `local_setup.py:888-906`、`task_client.py:92-106` | 100% |

### 1.1.2 需要扩展的功能

| 需求功能 | 存量功能 | 差异说明 | 扩展方向 |
|---------|---------|---------|---------|
| 以“工作簿”为授权单位、同簿换表继续 | `Draft` 固定 `workbook + sheet + area`，读取时要求活动工作表名等于确认表 | 输入差异：授权对象被收缩为“工作簿+单表+矩形范围”；行为差异：换表直接报“活动工作表不在本次确认目标中”，不跟随；边界：跨簿必须新建任务 | 把授权对象提升为 `workbook`（规范化路径 + 打开实例标识），sheet 作为“当前跟随表”动态字段；`read/observe` 接受当前活动表并校验 `sheet.Parent.FullName`；跨簿拒绝并进入“未授权对象”状态。见 2.3 `AuthorizationScope` |
| 自然语言即可建任务、内部校验不外露 | 主窗第二步表单把工作表/范围/结果位置作为可见必填（`goal_summary` 后 5 行 grid） | 输入差异：需从一句目标派生初始范围；界面差异：技术字段不得必填 | 新增 `TaskIntent` 解析（目标 → 最小观察范围候选：已用区域/当前选区/结果候选），保留 `ScopeRevision` 内部校验；UI 将其降级为“高级（可选）”。见 2.2 `INTENT/PROPOSE_V2` |
| 持续理解与自动分析（去抖、单在途、有界队列、额度） | 分析只能手动 `ANALYZE`；UI 用 `_busy` 串行丢弃并发 | 行为差异：无去抖、无队列（直接丢弃）、无会话额度、无自动观察；边界：无轮询则“持续”不成立 | 新增 `analysis_scheduler`（UI/application 层）+ worker 新增 `OBSERVE`（复用读取门禁、可指定当前表）；额度/暂停/降级集中到调度器。见 2.1.3 状态机、2.4 |
| 受阻组合判断与主动介入 | 仅按“读取失败次数 + 帮助强度”给邀请 | 行为差异：没有无进展/反复无效/近期反馈的组合信号；停顿未参与；偏好只作用于读取失败 | 新增 `intervention` 纯函数评估器：输入进展序列、重复编辑指纹、反馈动作、偏好、`still_here`；输出 `quiet/hint/error`；停顿时长只作权重不单独触发。见 2.3 `InterventionSignal` |
| 提示与指导分离、小目标指导、自动进展识别、跳过已完成、完成撤层 | `hint` 直接显示模型 `hint`；`next_step` 手动逐步推进，目标格必须与观测一致 | 行为差异：无“小目标”概念、无步骤进度持久化、无自动完成识别、无撤层；`accept_step` 只是点下一步 | 新增 `GuidanceSession` 状态机（服务端持有）：小目标 + 步骤进度 + `done_when` 的可观测条件 + 跳过集合；观测更新时重算进度；完成即 `ENDED(completed)`。见 2.1.3 |
| 三态核验“指定错误是否解决” | `_compare_recheck` 只按地址判断“仍报告/未报告/无法判断” | 语义差异：地址相同不等于同一问题；`not_reported` 已明确不等于已解决，但缺“指定错误键” | 为 issue 引入稳定 `issue_key`（地址+类型+理由指纹），核验按 key 匹配；输出 `RESOLVED/STILL_PRESENT/EVIDENCE_INSUFFICIENT`；`EMPTY/NOT_PROVIDED` 一律映射到第三态。见 2.3 `IssueRecord` |
| 完成核验、归档、恢复 | 无任何完成/历史/恢复能力；`task_completed` 恒为 `false` | 能力差异：需综合目标/验收/实际结果/收尾信号；需最小记录与恢复重核验 | 新增 `completion` 判定器 + `history` 本地存储 + worker `EVALUATE/ARCHIVE/HISTORY/RESUME`；保存、关窗、EMPTY、结束指导均不得单独触发完成。见 2.1.3、2.3 |
| 主界面以目标与授权为中心 | E18 新建页第二步有工作簿/表/范围/结果 5 个技术输入；当前页展示读取轮次、证据 UUID 等工程字段 | 布局差异：技术字段占据主流程；术语差异：`collection/evidence UUID` 直接显示 | 重构 `e18_ui`：新建页两步（目标 → 确认工作簿），范围/结果移入“高级”；当前页改为“目标/当前理解/观察+云/问题+证据”；UUID/collection 仅进诊断对话框 |
| 悬浮窗默认安静且要素齐全 | 初始即展示 8 个操作按钮 + 问句框；`结束指导` 位于滚动体内 | 行为差异：不安静、结束指导不常驻、无“观察状态双通道”、折叠后只剩标题 | 重构 `local_floating`：折叠壳（任务短句+双通道点+展开）/展开壳（唯一主提醒、提示、指导、自由输入、结束指导常驻、当前小目标、打开主窗）；见 2.5 |
| 熟悉度/主动帮助偏好真实生效 | 只有 `quiet/moderate/active` 三个帮助强度，作用于读取失败邀请 | 差异：未覆盖受阻邀请频率、未覆盖提示方式 | 偏好模型扩为 `help_intensity`（保留兼容）+ `familiarity`；`intervention` 与 `guidance` 读取偏好决定阈值/展开程度 |
| 双通道（画面/接口）分别授权 | 只有接口与云两个布尔；`screen_active` 恒 `false` | 能力差异：无画面采集实现 | 状态层加入 `channel.frame = unobserved/unsupported/active/paused/revoked`；首版明确 `unsupported`，禁止以接口冒充画面；见 2.6 |
| 定位覆盖功能区/菜单/对话框 | 只有单元格几何定位 | 能力差异：无 UI 元素目标模型与探测 | 新增 `UiTarget(kind=cell/ribbon/menu/dialog)` 契约与 `target_provider` 探测；无法确认时 `locatable=false` + 降级说明；见 2.2、2.9 |
| 低高度/125% 缩放/滚动可达 | E18 已有 `QScrollArea`，浮窗有折叠；测试覆盖 640×480 与 125% 作者验证 | 差异：滚动体与固定按钮的边界未在新布局中定义；折叠态不显示状态 | 明确“内容滚动、操作固定”骨架；见 2.5 |

### 1.1.3 需要新增的功能或接口

按业务模块分组，每项标注输入/输出/核心逻辑与依赖：

**A. 任务理解（任务地图）**
- `TaskMap` 构建与增量更新
  - 输入：已确认授权对象、用户目标文本、每次成功观测的 `EvidenceRef`、介入/核验结论。
  - 输出：`goal/scope/constraints/acceptance/progress/dependencies/evidence/issues/uncertainties/revision`。
  - 核心逻辑：只从“已发布观测 + 用户输入 + 已发布分析”派生；推测项必须标 `inferred=true` 并给来源；无证据不写“已完成”。
  - 依赖：`service` 版本元组、`model` 结构化 `Advice`、`observation_changes`。

**B. 自动分析调度**
- `AnalysisScheduler`（本地、无网络）
  - 输入：稳定变化信号（去抖后）、会话额度、云许可、暂停状态、模型状态。
  - 输出：至多一个 `OBSERVE/ANALYZE` 请求、`DEGRADED_QUOTA/DEGRADED_BACKEND/PAUSED` 状态、可见用量 `used/limit`。
  - 核心逻辑：800ms 去抖；队列上限 2，合并为“最新有意义状态”；单在途；无重试；失败即降级；额度 20/会话。
  - 依赖：`LocalTaskClient.request`（串行管道）、`service.analyze`。

**C. 介入评估**
- `evaluate_intervention(signals) -> ReminderDecision`
  - 输入：最近 N 次观测的进展标记、同格重复编辑指纹、用户反馈（接受/拒绝/异议）、`help_intensity`、`familiarity`、是否仍在授权环境。
  - 输出：`QUIET / HINT / ERROR / CLARIFY`、`evidence_strength`、`dedupe_key`、`reason_codes`。
  - 核心逻辑：受阻需 ≥2 类信号（无进展 + 反复无效/近期反馈）；停顿只作辅助；`ERROR` 仅当有结构化证据（错误值、公式引用缺失、模型 `PROVIDED` 疑点且本地事实可核对）。
  - 依赖：`TaskMap`、`result_review`、`model` 的 `issues`。

**D. 指导会话**
- `GuidanceSession`
  - 输入：小目标、模型步骤（`text/target_evidence_id/done_when`）、每次观测后的状态快照。
  - 输出：当前步骤、已完成集合、跳过集合、`locatable` 目标、`state=ACTIVE/ENDED`。
  - 核心逻辑：`done_when` 映射为本地可判定谓词（格值变化/公式包含/结果格非错误/选区到达）；无法判定时要求“重新观察”而不是自动前进；用户用不同正确方法时按目标达成判定跳过；小目标达成即撤层；`END_GUIDE` 立即撤层但保留任务/权限/提醒。
  - 依赖：`service` 当前观测、`visual_guide`、`ui_targets`。

**E. 完成核验与归档**
- `evaluate_completion(task_map, latest_evidence, closing_signals) -> COMPLETED/PENDING_CONFIRM/IN_PROGRESS/PAUSED`
  - 输入：目标/验收条件、实际结果格与引用、收尾信号（保存/关窗/EMPTY/结束指导）。
  - 输出：判定 + 理由列表 + 证据引用。
  - 核心逻辑：单一收尾信号不得升级为完成；验收不可核验项显式标 `unverifiable`；证据不足保持 `PENDING_CONFIRM`。
  - 依赖：`result_review`、`TaskMap`、`history`。

**F. 历史与恢复**
- `TaskHistoryStore`（本地 JSON，逐任务原子写）
  - 输入：任务记录（目标/要求/进度/问题/来源/恢复信息/状态/时间）。
  - 输出：列表、单条、恢复上下文。
  - 核心逻辑：不存原始云响应、不存完整屏幕录像、不存单元格值；恢复按当前文件重新核验，不恢复已撤销权限/已停止指导。
  - 依赖：文件系统（仓库已忽略 `.local.json`/`.followme-local`）。

**G. 定位目标模型**
- `UiTarget` + `TargetProvider`
  - 输入：指导步骤的语义目标（单元格/功能区按钮名/菜单路径/对话框按钮）。
  - 输出：`locatable`、`kind`、`rect/dpi/hwnd` 或 `reason=unsupported/unavailable/offscreen`。
  - 核心逻辑：单元格复用现有几何反查；功能区/菜单/对话框通过 UIA/窗口树探测，探测失败明确降级，不画猜测箭头。
  - 依赖：`local_excel_connector`、Windows UIA（外部受限）。

**H. 会话与偏好**
- `SessionState`：`used/limit`、`degraded_reason`、`observation_mode`、`last_error`。
- `PreferenceStore` 扩展：`help_intensity`（兼容现有三档）+ `familiarity`（五档，可跳过）。

## 1.2 存量功能详细分析

### 1.2.1 授权、任务与门禁（`service.py`）

- **接口契约**：`propose(**fields) -> state()`；`confirm(token) -> state()`；`state()` 返回 `state/task_id/task_revision/permission_version/excel_allowed/cloud_allowed/screen_active/draft/active/collection/...`。异常为 `ValueError`（本地拒绝）或 `ModelUnavailable`（模型侧）。副作用：`confirm` 注册协调器对象、安装权限、必要时建证据文件。
- **业务规则**：状态机当前为 `NO_TASK → AWAITING_CONFIRMATION → ACTIVE → PAUSED → ACTIVE → REVOKED → CLOSED`，异常进入 `FAULTED`。`propose` 在已有 `_accepted` 时拒绝改变目标/工作簿/表/要求（`service.py:68-72`），这是“换表继续”无法实现的直接原因。
- **扩展点**：`_disable` 是暂停/撤销的共同收敛点（`service.py:516-534`）；`read(addresses)` 已支持“范围内子集读取”，可作为工作表切换后按当前表重建 `CellRef` 的入口。
- **约束**：全部方法要求同线程（`_check_owner`）；worker 串行处理单个请求；`reader` 为同一 COM 连接器，切换工作簿必须重建/重新绑定；`collection` 单调递增，UI 对比依赖它。

### 1.2.2 读取、证据与核验上下文（`service.py` + `connector`）

- **接口契约**：`read() -> {collection, task_id, task_revision, permission_version, snapshots[], recheck_context, observed_at}`；每格为独立快照（非原子）。失败即清空 `_snapshots` 并抛错。
- **业务规则**：每次读取前清空分析/对话/待核验上下文；读取成功后才重算 `_pending_recheck`（`_build_pending_recheck` 147-172）。`_compare_recheck` 只按“地址是否仍被报告”给出三类结果（194-223）。
- **扩展点**：`recheck_context` 已经能把旧疑点位置摘要带到 UI（`_public_recheck_context` 188-192），可扩展为携带 `issue_key` 与旧证据摘要。
- **约束**：范围上限 200 格；单次读取超时 60s；`foreground()` 仅读缓存 HWND 不消耗定位额度；`locate_cell` 每次都会先执行一次完整单格读取（88-101），所以“定位”本身也是观测。

### 1.2.3 模型端口与结构化输出（`model_client.py` / `model_port.py`）

- **接口契约**：`analyze(task_instruction, authorized_snapshot_json) -> Advice`；`respond(..., question, history) -> TaskAnswer`。`Advice` 含 `summary/hint/steps[≤8]/needs_clarification/question/issues|None`；`Step` 的定位权威是 `target_evidence_id`，`target_address` 仅作一致性校验。
- **业务规则**：只接受单个 JSON 对象；`finish_reason=stop`；拒绝 `tool_calls`；证据 ID 必须属于本次观测；`issues` 三态 `None/[]/[...]` 区分“未提供/未发现/有疑点”。
- **扩展点**：请求体当前为纯文本 `messages`（`model_client.py:365-370`），**没有任何图像 content 结构**；若需画面理解必须显式扩展并先核实模型能力，不能在文本模型上假设视觉。
- **约束**：`max_tokens=4096`；请求体 ≤128KB；响应 ≤512KB；超时取 `min(timeout,45)`；`history` ≤6 条。

### 1.2.4 UI 门禁与呈现（`local_setup.py` / `e18_ui.py`）

- **接口契约**：`TaskSetupWindow` 以 `_state/_advice/_advice_step/_observation_context/_observation_cells` 为唯一 UI 权威；`_can_analyze()` 要求“当前观测就绪 + 云许可 + 模型可用”（560-562）；`_can_use_advice()` 额外要求证据 ID 集合与表格完全一致、任务/修订/权限版本一致（542-547）。
- **业务规则**：所有请求走 `_call → relay(QueuedConnection) → _done`；busy 期间只允许排队“停止类”操作；错误统一进 `error_panel`。
- **扩展点**：`presentation_changed` 是双窗刷新总线；`floating_view()` 是浮窗唯一数据入口。
- **约束**：`_call` 对并发请求直接 `return`（820-823），没有队列；`_edited` 会清空比较/核验/读取显示（395-408）；`_done` 中 `ANALYZE` 对 `steps` 要求地址与观测严格对应（962-986）。

### 1.2.5 核验与本地盘点（`result_review.py` / `observation_changes.py`）

- **接口契约**：`review(result_address, cells, changed, formula) -> checks[]`；`review_text(payload) -> str`；`ObservationHistory.observe(payload) -> 中文差异文本`。
- **业务规则**：公式解析仅做“陈列”，动态引用/结构化引用/3D 引用/错误字面量一律降级 `PARTIAL/UNSUPPORTED`，不得报“引用正确”；`task_completed` 恒 `false`。
- **扩展点**：`checks[]` 的 `key/level/title/detail` 可直接供完成核验与介入评估消费。
- **约束**：单文件正则解析，不支持整行/整列/溢出/隐式交集；证据上限 200 格。

### 1.2.6 定位与视觉层（`local_excel_connector.py` / `visual_guide.py`）

- **接口契约**：`LOCATE(snapshot_id) -> {source_snapshot_id, observed_snapshot_id, ref, geometry{visible,rect,dpi,hwnd}}`；视觉层把物理像素按 `dpi/96` 映射为逻辑坐标。
- **业务规则**：仅当 Excel 前台、非最小化、普通视图、无冻结、单窗格、未编辑、目标完整可见、四角反查一致时才给出 `visible=true`；否则返回 `visible=false` 或抛错并清空观测。
- **扩展点**：`TargetProvider` 可在同一 `LOCATE` 契约上扩展 `kind`；视觉层只需消费 `rect/dpi`。
- **约束**：只支持单元格；不支持合并/隐藏单元格；单显示器；DPI 偏差 >2% 拒绝显示；每次定位消耗一次读取额度（`_locate_count≤240`）。

### 1.2.7 悬浮窗与偏好（`local_floating.py` / `local_preferences.py`）

- **接口契约**：浮窗仅调用 `owner.buttons[key].click()`（159-163），点击时再次检查主窗按钮可用性；`accept_step` 映射到 `next_step`（164-168）；`closeEvent` 改为隐藏（224-227）。
- **业务规则**：折叠只隐藏 body/safety，不改变权限（170-187）；刷新完全由 `floating_view()` 驱动。
- **扩展点**：`floating_view` 可增加 `primary_reminder/guide_state/channels/quota` 字段而不改变主窗权威结构。
- **约束**：偏好文件仅允许 `{"help_level"}` 键，读取失败回落 `moderate`（`local_preferences.py:23-33`）；写入为临时文件 + `os.replace`。
# 二、增量设计方案

## 2.0 产品行为—现有实现—修改模块—验收映射（实施前置）

| # | 产品行为（spec 章节） | 现有实现 | 修改模块（新增/扩展） | 验收方式 |
|---|---|---|---|---|
| 1 | 自然语言目标即可开始，技术字段不必填（5.1.1-1/2） | 新建页第二步要求工作簿/表/范围/结果（`e18_ui.py:417-434`）；`Draft.create` 强制这些字段（`scope.py:51-66`） | 新增 `followme_local/task_intent.py`；扩展 `scope.py` 的 `Draft`（`area/result` 可空，内部派生）；重构 `e18_ui._build_new_page` | Qt：仅填目标可进入“确认工作簿”；离线：`INTENT` 返回内部范围候选；断言无技术必填 |
| 2 | 双许可分别取得、分别展示（5.1.1-3/8） | 已有 `excel_allowed/cloud_allowed` 与两个按钮（`local_setup.py:530-549`、`1097-1111`） | 扩展 `state()` 输出 `channels`；主窗/浮窗双状态点 | 离线：只授云不授接口时，`screen/channel` 仍为未观察；Qt：两处状态一致 |
| 3 | 以工作簿为授权单位，同簿换表继续、换簿不沿用（5.1.1-4） | 表名固定；换表即读取失败（`connector.py:50-52`） | 扩展 `scope.py`、`service.read/observe`、`connector.read_cell`（按 `workbook+active sheet` 校验）；新增 `UNBOUND_WORKBOOK` 状态 | 离线：同一 workbook、切换 sheet 后 `OBSERVE` 成功且 `sheet` 更新；换 workbook 拒绝并清空证据 |
| 4 | 空白表可开始（5.1.1-7） | 读取允许 `blank`，但 UI 需手填范围与结果 | `task_intent` 对空表给出“从 A1 起的可用区域”候选；`review/complete` 允许空结果 | 离线合成：全 blank 工作簿确认后 `ACTIVE`，无报错 |
| 5 | 离开授权环境停止采集与停算受阻时间（4.2-5） | `foreground()` 只用于定位；读取本身不因前台变化而停 | 新增 `observation_gate`（基于缓存 HWND + 活动簿检查）；`intervention` 接收 `still_here` | 离线：切到其他窗口后 `OBSERVE` 不产生新证据、`dwell` 不累加；返回后恢复 |
| 6 | 变化合并与去抖、单在途、有界队列、额度、无重试（5.2.1-3/6/8，4.1-1/2/3） | 仅手动 `ANALYZE`；并发请求直接丢弃（`local_setup.py:819-823`） | 新增 `followme_local/analysis_scheduler.py`；`service` 新增 `OBSERVE`、`session quota` | 离线事件序列：连打 10 次变化仅 1 次分析；在途时新变化合并；第 21 次拒绝并显示降级 |
| 7 | 迟到/对象变化结果丢弃（5.2.1-7） | 已比对 `collection/version`（`service.py:368-374`） | 调度器把“请求版本令牌”一并保存；返回不匹配则丢弃并记 `stale` | 离线：返回前切表/暂停，结果不落库、卡片不出现 |
| 8 | 正常安静、受阻组合信号、重要错误有据（5.3.1-1/3/4/5） | 仅“读取失败次数 + 帮助强度”邀请 | 新增 `followme_local/intervention.py`；扩展 `local_preferences`；新增 `Reminder` 模型 | 离线：正常推进 0 提醒；仅停顿 0 提醒；无进展+反复编辑+负反馈才出 1 条提示；错误卡需结构化证据 |
| 9 | 不同但正确路线不判错（5.3.1-2） | 无“路线”概念；建议步骤严格绑定地址 | `guidance` 以目标达成（`done_when` 谓词）而非路径匹配判定；介入不做“偏离计划”判断 | 离线：先插入行再求和 vs 直接改 B5，均判达标且不报错 |
| 10 | 拒绝后同问题不重复（5.3.1-9） | `_ignored_issues` 仅当前会话内按索引忽略（`local_setup.py:707-716`） | `Reminder.dedupe_key` + `dismissed_version`；仅新证据/风险升级可再评估 | 离线：拒绝后 5 次相同观测不再出卡；证据版本变化后可再评估 |
| 11 | 同一时刻一个主提醒（5.3.1-10） | 指导与错误卡可同时存在 | `ReminderQueue` 单槽位；指导中抑制同因错误卡 | Qt：指导中触发错误信号，浮窗仍只有一个主卡 |
| 12 | 提示只给方向、指导针对小目标（5.4.1-2/3） | `hint` 显示模型 `hint`；`next_step` 逐步骤人工点 | 扩展 `GuidanceSession`；`hint` 走“方向选择器”（基于任务地图，不展开操作） | 离线：`HINT` 返回 1 句方向且不含“点击/输入/选择”操作序列；`GUIDE` 直接进入小目标 |
| 13 | 定位覆盖单元格/功能区/菜单/对话框；不可定位明确降级（5.4.1-4/5） | 仅单元格（`connector.py:83-144`） | 新增 `followme_ui/ui_targets.py` + `service.locate_target`；`visual_guide` 消费 `kind/rect` | 离线契约：`ribbon/menu/dialog` 无 provider 时 `locatable=false` 且文案降级；Qt：不画框 |
| 14 | 操作后自动识别进展、跳过已完成、完成撤层（5.4.1-6/7/8） | 手动 `accept_step`；无步骤进度 | `GuidanceSession` 在每次观测后重算；服务端持有步骤进度 | 离线：观测满足 `done_when` 后 `step_index` 自动 +1；跳过已完成步骤；小目标达成后 `state=ENDED` |
| 15 | 结束指导立即撤层但保留任务/权限/错误监测（5.4.1-9） | `hide_guide` 只 `guide.stop()`（`local_setup.py:426-428`） | `GUIDE_END` 只改 `guidance.state`；`intervention` 继续运行 | 离线+Qt：撤层后 `excel_allowed/cloud_allowed` 不变；错误信号仍可出卡 |
| 16 | 反馈/反驳更新理解、旧版本失效（5.5.1-1/2/4） | `objection` 预填异议 + 对话；拒绝只清当前分析 | `TaskMap.revision` + `EvidenceVersion` 统一失效；`FEEDBACK` 更新目标/约束并撤销旧卡 | 离线：反驳后旧卡片/定位/草稿失效；新理解进入 `TaskMap` |
| 17 | 修改后自动取新证据、三态核验（5.5.1-3/5） | 需手动重新读取；E17 地址级三态 | 调度器在指导/错误卡后自动 `OBSERVE`；`IssueRecord.issue_key` 级三态 | 离线：改公式后自动观测；错误键匹配 → `RESOLVED`；EMPTY → `EVIDENCE_INSUFFICIENT` |
| 18 | 完成核验、三态、证据充分才通知归档（5.6.1-1/2/3/4/5） | 无完成能力，`task_completed=false` | 新增 `completion.py`、`history.py`、worker `EVALUATE/ARCHIVE` | 离线：仅保存/关窗/EMPTY/结束指导 → 不完成；目标+验收+实际结果+收尾 → `COMPLETED` 且归档 |
| 19 | 最小真实记录、恢复按当前文件重核验（5.6.1-6/8） | 无历史 | `history.py` + `HISTORY/RESUME`；恢复后先 `OBSERVE` 再判定 | 离线：历史空则空态；恢复后版本重建、已撤销权限不恢复、指导 `NONE` |
| 20 | 主界面目标+授权为中心、状态/证据、诊断独立、不暴露 UUID（5.7.1-1/2/3/4） | 技术字段与 `collection/证据 UUID` 可见（`e18_ui.py:603-657`） | 重构 `e18_ui`：新建两页、当前页信息架构、`DiagnosticsDialog` | Qt：默认页无 UUID/collection；诊断内可见；状态含目标/理解/双通道/问题 |
| 21 | 悬浮窗安静、要素齐全、结束指导常驻、收起不撤权（5.7.1-7/8/9/10/11） | 初始 8 按钮；`结束指导` 在滚动体；折叠只剩标题 | 重构 `local_floating`；扩展 `floating_view` | Qt：折叠态仅任务短句+双状态点+展开；指导中 `结束指导` 固定可见；折叠不改变权限 |
| 22 | 两窗同一状态、125% 缩放、滚动、IME（5.7.1-12/13/14） | 已有共享 `floating_view`、`ImeSafeLineEdit`、滚动区 | 统一 `ViewModel`（由主窗生成，浮窗只读）；`ImeSafeTextEdit`；固定操作条 | Qt：两窗同时刷新一致；640×480 与 125% 下按钮完整可点；preedit Enter 不发送 |

## 2.1 实现模型

### 2.1.1 上下文视图

```plantuml
@startuml
skinparam componentStyle rectangle
actor "普通用户" as U
component "主窗口\n(TaskSetupWindow + e18_ui)" as Main
component "悬浮窗\n(LocalTaskFloatingPanel)" as Float
component "本地任务进程\n(local_authority_worker)" as Worker
component "LocalTaskService\n(授权/读取/分析/核验)" as Svc
component "LocalExcelConnector\n(COM)" as Conn
database "本机证据日志\n(.followme-local/evidence)" as Evid
database "任务历史\n(.followme-local/history)" as Hist
component "MaaS\n(OpenAI-compatible)" as M
component "桌面版 Excel" as X

U --> Main : 目标/授权/暂停撤销/反馈
U --> Float : 提示/指导/自由输入/收起
Main --> Float : ViewModel (presentation_changed)
Float ..> Main : 仅转发按钮点击（不持有状态）
Main --> Worker : JSON lines（串行, ≤2MB）
Worker --> Svc
Svc --> Conn
Conn <--> X : COM 读取/几何/前台
Svc --> Evid : 仅用户同意时
Svc --> Hist : 归档/恢复
Svc --> M : 仅云许可 + 调度器允许时\n纯文本 JSON，无图像
@enduml
```

- 上游：主窗与浮窗共用同一 `ViewModel`（由 `TaskSetupWindow` 生成）；浮窗不直接调用 worker。
- 下游：worker 是唯一权威，串行请求-响应；Excel 只由 connector 在线程内访问；MaaS 只在 `ANALYZE/CHAT` 且云许可有效时访问。
- 频率：`OBSERVE` 由调度器按去抖窗口（≥800ms）触发；`LOCATE` 由视觉层 250ms 节流、最多 60s；模型请求 ≤1 在途、额度 20/会话。
- 存储：证据日志仅“用户勾选保存”时写；历史仅最小字段；二者均不写原始云响应/屏幕录像。

### 2.1.2 服务/组件总体架构

```plantuml
@startuml
skinparam componentStyle rectangle
package "followme_ui (Qt)" {
  [e18_ui\n新建/当前页] as UI
  [local_floating\n安静壳/展开壳] as FL
  [work_state_view\n理解/证据/问题] as WS
  [history_panel\n真实历史/恢复] as HP
  [diagnostics_dialog\n高级诊断] as DG
  [ui_targets\nUiTarget/TargetProvider] as UT
  [visual_guide\nOverlay] as VG
  [error_cards] as EC
}
package "followme_ui.application" {
  [task_client\nSerialDelivery] as TC
  [view_model\n投影/门禁] as VM
}
package "followme_local (权威)" {
  [service\n授权/读取/分析] as SVC
  [task_map] as TM
  [analysis_scheduler] as AS
  [intervention] as IV
  [guidance] as GD
  [completion] as CP
  [history] as HS
  [scope/task_intent] as SC
  [model_port/model_client] as MP
}
package "worker" {
  [local_authority_worker\ndispatch] as WK
  [local_excel_connector] as CN
}

UI --> VM
FL --> VM
WS --> VM
HP --> VM
DG --> VM
VM --> TC
TC --> WK
WK --> SVC
SVC --> TM
SVC --> GD
SVC --> CP
SVC --> HS
SVC --> SC
SVC --> MP
AS --> SVC
IV --> TM
IV --> GD
VG --> UT
UI --> VG
EC --> UI
CN --> SVC
@enduml
```

| 组件 | 职责 | 是否新增 | 依赖 |
|---|---|---|---|
| `followme_local/task_map.py` | 任务地图（目标/范围/约束/验收/进度/依赖/证据/问题/不确定）增量更新、修订号 | 新增 | `scope`、`service` 结果 |
| `followme_local/analysis_scheduler.py` | 去抖、单在途、有界队列 2、额度、暂停、降级、迟到丢弃 | 新增 | `LocalTaskClient`、`service` |
| `followme_local/intervention.py` | 受阻组合信号、错误有据判定、去重键、偏好阈值 | 新增 | `task_map`、`result_review` |
| `followme_local/guidance.py` | 小目标会话、步骤进度、`done_when` 谓词、跳过、撤层 | 新增 | `service` 观测、`ui_targets` |
| `followme_local/completion.py` | 完成三态与证据充分性 | 新增 | `task_map`、`result_review` |
| `followme_local/history.py` | 最小任务记录、原子写、恢复上下文 | 新增 | 文件系统 |
| `followme_local/task_intent.py` | 自然语言目标 → 初始范围/验收候选（内部） | 新增 | `scope` |
| `followme_local/scope.py` | 授权对象提升为 workbook；sheet 动态 | 扩展 | — |
| `followme_local/service.py` | 新增 `observe/guide_*/evaluate_complete/archive/history/resume/feedback`；版本元组 | 扩展 | 上述模块 |
| `followme_ui/ui_targets.py` | `UiTarget` 契约、能力探测、降级原因 | 新增 | connector/UIA |
| `followme_ui/e18_ui.py` | 新建两步、当前页信息架构、诊断入口 | 重构 | `ViewModel` |
| `followme_ui/local_floating.py` | 安静壳/展开壳、唯一主卡、常驻结束指导 | 重构 | `ViewModel` |
| `followme_ui/local_setup.py` | 权威状态、请求编排、版本门禁、双窗总线 | 扩展 | `analysis_scheduler` |
| `followme_ui/error_cards.py` | 增加 `OBSERVE/QUOTA/LOCATE/GUIDE/ARCHIVE` 类别 | 扩展 | — |
| `tools/local_authority_worker.py` | op 分发表扩展 | 扩展 | `service` |
| `tools/local_excel_connector.py` | 工作簿级绑定、当前表跟随、UI 目标探测 | 扩展 | COM/UIA |

配置项（全部本地、有默认值、可诊断）：
| 键 | 默认 | 说明 |
|---|---|---|
| `observe.debounce_ms` | 800 | 稳定窗口 |
| `observe.queue_limit` | 2 | 有界队列 |
| `observe.sheet_follow` | true | 同簿换表跟随 |
| `analysis.session_limit` | 20 | 每会话模型分析次数 |
| `guide.max_steps` | 8 | 与模型契约一致 |
| `guide.recheck_ms` | 1200 | 指导期观测节流（≥去抖） |
| `intervention.dwell_weight_ms` | 30000 | 仅作权重，不单独触发 |
| `locate.max_per_read` | 240 | 沿用现有额度 |
| `history.root` | `.followme-local/history` | 最小记录 |

### 2.1.3 实现设计文档

**A. 任务与授权状态机**

```plantuml
@startuml
[*] --> NO_TASK
NO_TASK --> DRAFT : INTENT(目标)
DRAFT --> AWAITING_CONFIRMATION : PROPOSE_V2(内部范围)
AWAITING_CONFIRMATION --> ACTIVE : CONFIRM(工作簿+双许可)
ACTIVE --> PAUSED : PAUSE(不自动恢复)
PAUSED --> ACTIVE : RESUME(同簿同任务)
ACTIVE --> UNBOUND : 换工作簿/离开授权环境
UNBOUND --> AWAITING_CONFIRMATION : 用户确认新工作簿
ACTIVE --> REVOKED : REVOKE(立即失效, 不自动恢复)
PAUSED --> REVOKED : REVOKE
ACTIVE --> PENDING_CONFIRM : 完成核验证据不足
PENDING_CONFIRM --> COMPLETED : 用户确认/新证据充分
PENDING_CONFIRM --> PAUSED : 用户结束工作
COMPLETED --> ARCHIVED : 自动归档(证据充分)
ACTIVE --> FAULTED : 协调器异常
REVOKED --> [*]
ARCHIVED --> [*]
@enduml
```

规则：
- 授权对象 = `AuthorizationScope(workbook_key, opened_instance, sheet_follow=true)`；`draft.sheet` 只作为“确认时当前表”，之后随活动表更新；跨工作簿进入 `UNBOUND`，清空证据/分析/指导/草稿，但保留任务地图的目标文本。
- 暂停只关“接口采集 + 自动分析 + 指导观测”，不撤销许可；撤销清空全部证据与解析缓存，二者都不自动恢复（沿用 `_disable` 语义）。
- 离开授权环境（Excel 非前台/最小化/活动簿不符）只暂停“采集与受阻计时”，不进入 `PAUSED`，返回后自动恢复（状态上表现为 `ACTIVE + observation_gate=BLOCKED`）。

**B. 分析调度状态机**

```plantuml
@startuml
[*] --> IDLE
IDLE --> DEBOUNCING : 有意义变化
DEBOUNCING --> DEBOUNCING : 新变化(重置窗口)
DEBOUNCING --> BLOCKED : 无云许可/暂停/额度尽/降级
DEBOUNCING --> IN_FLIGHT : 窗口到期且允许
IN_FLIGHT --> IDLE : 成功且版本匹配
IN_FLIGHT --> STALE : 成功但版本不匹配
IN_FLIGHT --> DEGRADED : 失败(不重试)
IN_FLIGHT --> IDLE : 队列有新状态且允许
BLOCKED --> IDLE : 许可恢复/额度重置(新会话)
STALE --> IDLE
DEGRADED --> IDLE : 显式恢复配置后
@enduml
```

规则（对应 4.1/4.2）：
1. 去抖 800ms；变化指纹 = `(workbook, sheet, 排序后的 address:value/formula/is_error)`；指纹相同不触发。
2. 队列上限 2：入队时若已有 2 条，丢弃中间项，仅保留“最新指纹”。
3. 单在途：`IN_FLIGHT` 期间只入队不发送；worker 本身串行，调度器额外保证 UI 侧不并发。
4. 额度：会话内成功“发出”的 `ANALYZE` 次数 ≤20；达到后 `DEGRADED_QUOTA`，停止自动分析但保留 `OBSERVE`。
5. 失败：`MODEL_NOT_CONFIGURED / TRANSPORT / HTTP / RESPONSE_INVALID` 一律进入 `DEGRADED_BACKEND`，不重试、不切换模型；界面显示“分析暂不可用，当前仅本地观察”。
6. 迟到：返回时校验 `(task_id, task_revision, permission_version, collection, workbook, sheet)`；任一不匹配 → `STALE`，丢弃且不改任务地图。
7. `OBSERVE` 本身不计额度；只有模型调用计额度。

**C. 指导会话状态机**

```plantuml
@startuml
[*] --> NONE
NONE --> ACTIVE : GUIDE_START(小目标)
ACTIVE --> ACTIVE : 新观测/步骤达成/跳过/无法定位降级
ACTIVE --> ENDED_COMPLETED : 小目标 done_when 全部满足
ACTIVE --> ENDED_USER : GUIDE_END
ACTIVE --> INVALIDATED : 版本/权限/对象变化
ENDED_COMPLETED --> NONE : 自动撤层
ENDED_USER --> NONE : 立即撤层(保留任务/权限/监测)
INVALIDATED --> NONE : 撤层并说明
@enduml
```

规则：
- 任一时刻至多一个小目标（`small_goal` 一句可理解描述，如“把 B5 合计覆盖 B2:B4”）。
- 步骤进度 `completed_step_ids` / `skipped_step_ids` 持久于会话；判定基于 `done_when` 谓词（值/公式/错误状态/选区），不以“用户点了下一步”为准。
- 同一小目标内不重复询问“是否继续”；用户用不同正确方法达成后续步骤时直接跳过。
- 无法可靠定位时步骤仍展示文字 + `locatable=false` 说明，不画箭头；不阻塞指导。
- `GUIDE_END` 只改 `guidance`，不改 `authorization/task`；独立错误监测继续。

**D. 提醒与介入状态机**

```plantuml
@startuml
[*] --> QUIET
QUIET --> EVALUATING : 观测/反馈/重复编辑
EVALUATING --> QUIET : 信号不足/偏好抑制
EVALUATING --> HINT : 受阻组合成立
EVALUATING --> ERROR : 有据错误
EVALUATING --> CLARIFY : 目标不确定且影响判断
HINT --> DISMISSED : 用户关闭/时间到
ERROR --> DISMISSED : 用户关闭/拒绝
CLARIFY --> ANSWERED : 用户回答
DISMISSED --> QUIET
ANSWERED --> QUIET
@enduml
```

规则：
- 受阻 = 至少两类信号：`no_progress`（连续 N 次观测无任务地图进展）+（`repeated_edit` 同格 ≥3 次相同无效编辑 或 `negative_feedback` 近期拒绝/异议）；`dwell` 只提升置信度，单独不触发。
- `ERROR` 需要本地可核对事实：错误值、结果格不在范围、公式引用缺失且已解析、或模型 `PROVIDED` 疑点且 `reason/impact` 可映射到观测事实；不得因“与建议路径不同”报错。
- `dedupe_key = hash(address, issue_type, evidence_fingerprint)`；拒绝后记录 `dismissed_at_version`，仅证据版本变化或风险升级（错误值新增/影响面扩大）才重新评估。
- 单槽位：同一时刻只有一个主提醒；指导激活时，同因错误合并进指导卡，不双弹。
- 偏好：`help_intensity=quiet` 时 `HINT` 阈值 +1 类信号、`CLARIFY` 延后到自然边界；`ERROR` 不受偏好关闭。

**E. 完成核验流程**

```plantuml
@startuml
start
:收集任务地图(目标/验收/进度);
:收集最新已发布证据(结果格/引用/错误);
:收集收尾信号(保存/关窗/EMPTY/结束指导);
if (验收条件可核验且全部满足?) then (是)
  if (实际结果与验收一致?) then (是)
    :COMPLETED(证据充分);
    :轻量通知 + 自动归档;
  else (否/不可判定)
    :PENDING_CONFIRM;
  endif
else (不可核验/未满足)
  if (用户结束工作?) then (是)
    :PAUSED(暂停/中断);
  else (否)
    :IN_PROGRESS;
  endif
endif
stop
@enduml
```

规则：保存/关窗/`EMPTY`/指导结束任一项单独出现时，最多把状态推进到 `PENDING_CONFIRM`，绝不 `COMPLETED`；`EMPTY` 只表示“本次未报告疑点”。

**F. 观测流程（持续理解）**

```plantuml
@startuml
start
:调度器 tick;
if (云许可/暂停/额度/降级?) then (允许)
  :OBSERVE(当前工作簿+当前表);
  :版本门禁(workbook/sheet/版本/完整性);
  if (通过?) then (是)
    :发布 collection+1;
    :更新 TaskMap(证据/进度/问题);
    :重算 Guidance 进度;
    :评估 Intervention;
    if (有意义变化且允许) then (是)
      :入队 ANALYZE(合并);
    endif
  else (否)
    :丢弃并记录原因(换表/换簿/离开/编辑中);
  endif
else (不允许)
  :仅本地状态, 不发模型;
endif
stop
@enduml
```

## 2.2 接口设计

### 2.2.1 总体设计

接口分五组，统一走 worker 的 JSON lines（`request_id + op + params`），遵循现有 `dispatch` 的“精确参数集合”校验（`local_authority_worker.py:18-22`）。新增 op 必须给出精确 `shapes` 集合，未知字段拒绝。

| 分组 | 接口 | 稳定性 | 说明 |
|---|---|---|---|
| 会话/任务 | `STATE`（既有） | 稳定 | 增加 `task_progress/channels/quota/guidance/reminder/history_count` 字段（只增不改） |
| 会话/任务 | `INTENT` | 实验 | 目标文本 → 内部范围/验收候选（不读取） |
| 会话/任务 | `PROPOSE_V2` | 实验 | 内部派生草稿（技术字段可空） |
| 会话/任务 | `CONFIRM/PAUSE/RESUME/REVOKE/SET_CLOUD/CLOSE`（既有） | 稳定 | 语义不变；`CONFIRM` 增加工作簿级授权 |
| 观察 | `READ`（既有） | 稳定 | 保持“显式读取”语义 |
| 观察 | `OBSERVE` | 实验 | 自动观察，复用读取门禁；返回 `changed/fingerprint` |
| 观察 | `FEEDBACK` | 实验 | 用户补充/反驳/拒绝 → 更新任务地图 + 版本 |
| 分析 | `ANALYZE`（既有） | 稳定 | 仍为单次显式分析；调度器调用 |
| 分析 | `HINT` | 实验 | 基于任务地图给一句方向（不调用模型、不展开操作） |
| 指导 | `GUIDE_START/GUIDE_STEP/GUIDE_END` | 实验 | 小目标会话与撤层 |
| 核验/完成 | `RECHECK` | 实验 | 指定 issue_key 的三态核验 |
| 核验/完成 | `EVALUATE` | 实验 | 完成三态判定（不写文件） |
| 历史 | `ARCHIVE/HISTORY/RESUME` | 实验 | 归档、列表、恢复（恢复后重新观察） |
| 定位 | `LOCATE`（既有） | 稳定 | 单元格几何 |
| 定位 | `LOCATE_TARGET` | 实验 | `UiTarget` 多类型定位；不支持时 `locatable=false` |
| 诊断 | `DIAGNOSTICS` | 实验 | 版本、额度、降级原因、通道状态（无私人内容） |

版本策略：`STATE` 只增字段；新增 op 以 `_V2/实验` 标注，默认关闭由 UI 能力开关控制；旧字段保留一个迭代。所有返回体必须是可 JSON 序列化的纯数据，不返回权限对象、工作簿路径（除 `active.workbook` 用户可见字段）或模型原文之外的内容。

### 2.2.2 接口清单

#### 2.2.2.1 会话与任务

**INTENT**
- 签名：`INTENT(params: {goal: str, workbook?: str}) -> {intent_id, goal, scope_candidate{sheet, area, result?}, acceptance_candidate[], questions[]}`
- 业务：把自然语言目标转为内部最小范围候选；不读取、不调用模型、不授予任何许可。
- 前置：`goal` 1–2000 字；服务处于 `NO_TASK/DRAFT`。
- 后置：写入 `TaskMap.goal`（`inferred` 字段标记推导项）；返回 0 或 1 个必要问题（不得返回问卷）。
- 异常：`INVALID_INTENT`（空/超长）、`TASK_EXISTS`（已有活动任务）。
- 示例：用户输入“我要做一个家庭开支明细表” → `scope_candidate={sheet:"当前表", area:"A1:H200", result:null}`，`questions=[]`。

**PROPOSE_V2**
- 签名：`PROPOSE_V2(params: {intent_id, workbook, sheet?, area?, result?, requirements?, expected?, persist?}) -> DraftView`
- 业务：在 workbook 级授权上生成内部 `ScopeRevision` 草稿；`area/result` 缺省时用 `scope_candidate`；仍执行 200 格上限与“结果在范围内”校验（不可见）。
- 前置：`INTENT` 已建立；`workbook` 为绝对 `.xlsx` 路径且当前可打开。
- 后置：`AWAITING_CONFIRMATION`；旧票证失效；不读取。
- 异常：`SCOPE_INVALID`（超 200 格/结果越界）、`WORKBOOK_NOT_OPEN`（当前未打开）、`TASK_EXISTS`。

**CONFIRM（既有语义扩展）**
- 签名：`CONFIRM(params:{token}) -> State`
- 业务：确认工作簿级授权 + 两张许可（观察/云由 UI 分别传）；安装 `AuthorizationScope(workbook_key, opened_instance, sheet_follow)`。
- 前置：`AWAITING_CONFIRMATION` 且 token 匹配；用户已分别确认观察许可；云许可可拒绝。
- 后置：`ACTIVE`；`permission.excel_interface=True`；`cloud_transfer` 按用户选择；`sheet` = 当前活动表。
- 异常：`CONFIRM_STALE`、`EVIDENCE_DIR_UNAVAILABLE`（勾选保存但目录不可用）。

**FEEDBACK**
- 签名：`FEEDBACK(params:{kind:"clarify"|"correct"|"reject"|"accept", text?, reminder_id?, issue_key?}) -> {task_map_revision, invalidated:[...]}`
- 业务：更新理解或记录拒绝；`correct/clarify` 改目标/约束（`TaskMap.revision+1`），旧卡片/定位/草稿失效；`reject` 只记去重。
- 前置：`ACTIVE/PAUSED/PENDING_CONFIRM`；`text ≤1200`。
- 后置：返回被失效对象清单（`reminders/steps/locate/chat_draft`），UI 立即撤层；不调用模型。
- 异常：`INVALID_FEEDBACK`、`NO_TASK`。

#### 2.2.2.2 观察

**OBSERVE**
- 签名：`OBSERVE(params:{mode:"auto"|"after_guide"|"after_fix", addresses?: [str]}) -> {collection, task_id, task_revision, permission_version, workbook, sheet, snapshots[], changed{fingerprint, addresses[]}, recheck_context?, gate:"OK"|"LEFT_APP"|"SHEET_CHANGED"|"BOOK_CHANGED"|"EDITING"}`
- 业务：自动观察当前工作簿的当前表；`addresses` 缺省时读取“当前任务地图关注集合”（结果格 + 错误疑点格 + 指导目标格 + 用户范围），仍受 200 格与授权限制。
- 前置：`ACTIVE`；观察许可有效；云许可不影响本接口。
- 后置：成功则 `collection+1`、更新 `_snapshots` 与任务地图证据；`gate != OK` 时不发布新 collection、不推进受阻计时。
- 异常：`NO_OBSERVATION_SCOPE`、`OUT_OF_SCOPE`、`READ_INCOMPLETE`、`BOOK_CHANGED`（需用户重新确认）。
- 说明：`OBSERVE` 与 `READ` 共用同一 `issue_request/execute_read` 门禁；区别仅在触发者与关注集合，不能绕过任何校验。

#### 2.2.2.3 分析

**ANALYZE（既有）**
- 签名：`ANALYZE(params:{}) -> AdviceResult`
- 业务：对“最近一次已发布观测”调用一次模型；不读取、不重试、不切模型。
- 前置：`ACTIVE`、云许可、当前观测就绪、调度器标记 `ALLOW`。
- 后置：成功写 `_analysis` 与任务地图问题；失败清空 `_analysis` 并返回结构化错误。
- 异常：`NO_OBSERVATION`、`MODEL_NOT_CONFIGURED`、`MODEL_TRANSPORT`、`MODEL_HTTP_ERROR`、`MODEL_RESPONSE_INVALID`、`EVIDENCE_MISMATCH`、`OBSERVATION_CHANGED`、`PERMISSION_CHANGED`、`QUOTA_EXCEEDED`。

**HINT**
- 签名：`HINT(params:{}) -> {hint: str, basis: [evidence_id...], small_goal?: str, locatable: bool}`
- 业务：从任务地图与最新证据生成“一句方向”；不产生分步操作、不调用模型、不改变权限。
- 前置：`ACTIVE` 且有当前有效观测。
- 后置：无状态变化（可重复调用）；UI 以单卡展示。
- 异常：`NO_OBSERVATION`、`NO_DIRECTION`（证据不足时明确说“需要先完成/确认 X”）。

#### 2.2.2.4 指导

**GUIDE_START**
- 签名：`GUIDE_START(params:{small_goal?: str, evidence_ids?: [str], source:"user"|"error_card"}) -> GuidanceView`
- 业务：开启一个小目标指导。`small_goal` 缺省时由任务地图选择“下一个可完成局部目标”；步骤来自最近一次 `Advice.steps`（若可用）或本地派生 1–3 步。
- 前置：`ACTIVE`、观测就绪、`guidance=NONE`。
- 后置：`guidance=ACTIVE`；`locatable` 按 `UiTarget` 能力计算；不写 Excel。
- 异常：`GUIDE_ALREADY_ACTIVE`、`NO_OBSERVATION`、`NO_SMALL_GOAL`。

**GUIDE_STEP**
- 签名：`GUIDE_STEP(params:{}) -> GuidanceView`（可选：`skip_step_id`）
- 业务：返回当前步骤与进度；通常由观测自动推进，此接口用于“用户主动跳过/重看”。
- 前置：`guidance=ACTIVE`。
- 后置：只改会话进度，不改任务/权限。
- 异常：`GUIDE_NOT_ACTIVE`。

**GUIDE_END**
- 签名：`GUIDE_END(params:{reason:"user"|"completed"|"invalidated"}) -> {guidance:"NONE", task_state, authorization_unchanged: true}`
- 业务：立即撤层；完成/失效由服务内部触发，用户按钮只传 `user`。
- 前置：无（`NONE` 时幂等返回）。
- 后置：指导层消失；任务、许可、独立错误监测保持。
- 异常：无（幂等）。

#### 2.2.2.5 核验与完成

**RECHECK**
- 签名：`RECHECK(params:{issue_keys:[str]}) -> [{issue_key, address, issue_type, state:"RESOLVED"|"STILL_PRESENT"|"EVIDENCE_INSUFFICIENT", reason, evidence_ids[]}]`
- 业务：基于**最新观测**与最新分析核验指定问题；不重复调用模型（若最新分析缺失，返回第三态并说明）。
- 前置：`issue_keys` 属于当前任务地图；当前观测就绪。
- 后置：更新 `IssueRecord.resolution_state`；不改变任务完成状态。
- 异常：`UNKNOWN_ISSUE`、`NO_OBSERVATION`。
- 语义：`EMPTY`/`NOT_PROVIDED`/位置未读/证据版本变化 → `EVIDENCE_INSUFFICIENT`；地址+类型+理由指纹仍命中 → `STILL_PRESENT`；明确不再命中且该位置已读 → `RESOLVED`。

**EVALUATE**
- 签名：`EVALUATE(params:{closing?: "saved"|"closed"|"empty"|"guide_ended"}) -> {state:"COMPLETED"|"PENDING_CONFIRM"|"IN_PROGRESS"|"PAUSED", reasons[], evidence_ids[], acceptance[]}`
- 业务：完成三态判定；`closing` 只作为辅助输入。
- 前置：`ACTIVE/PAUSED/PENDING_CONFIRM`。
- 后置：仅改任务进度字段；`COMPLETED` 不自动写文件，由调度器决定是否 `ARCHIVE`。
- 异常：`NO_TASK`。
- 语义：任一 `closing` 单独出现 → 最高 `PENDING_CONFIRM`；`EMPTY` 不推进。

#### 2.2.2.6 历史

**ARCHIVE**
- 签名：`ARCHIVE(params:{}) -> {record_id, path, archived_at}`
- 业务：证据充分且（完成或用户显式归档）时写最小记录；不写原始云响应/录像/单元格值。
- 前置：`COMPLETED` 或 `PENDING_CONFIRM`（用户显式）+ 记录字段完整。
- 后置：原子写 `history/<record_id>.json`；返回可恢复 ID。
- 异常：`HISTORY_WRITE_FAILED`（明确提示，不丢当前任务）、`ALREADY_ARCHIVED`。

**HISTORY**
- 签名：`HISTORY(params:{}) -> {records:[{record_id, goal, status, updated_at, has_recovery}]}`
- 业务：真实历史列表；空则空数组，不生成示例记录。
- 前置：无。
- 后置：只读。
- 异常：`HISTORY_READ_FAILED`（显示“历史不可用”，不伪造）。

**RESUME**
- 签名：`RESUME(params:{record_id}) -> {task_map, needs_authorization: true, guidance:"NONE"}`
- 业务：载入目标/要求/进度/问题/恢复信息；**不恢复权限与指导**；随后必须 `INTENT/PROPOSE_V2/CONFIRM` 重新授权，再 `OBSERVE` 重核验。
- 前置：记录存在且未损坏。
- 后置：`TaskMap` 以记录为起点、`revision+1`；`authorization=NONE`；`guidance=NONE`。
- 异常：`RECORD_NOT_FOUND`、`RECORD_INVALID`。

#### 2.2.2.7 定位与诊断

**LOCATE_TARGET**
- 签名：`LOCATE_TARGET(params:{target:{kind:"cell"|"ribbon"|"menu"|"dialog", address?, label?, path?}}) -> {locatable, kind, geometry{visible,rect,dpi,hwnd}?, reason?, fallback_text}`
- 业务：解析指导目标位置；单元格复用几何反查；功能区/菜单/对话框由 `TargetProvider` 探测。
- 前置：`ACTIVE`、观察许可；`kind=cell` 时地址必须属于当前观测证据。
- 后置：成功返回几何；失败返回 `locatable=false` + 明确原因（`unsupported/unavailable/offscreen/not_foreground`）。
- 异常：`UNKNOWN_TARGET`、`STALE_EVIDENCE`。
- 约束：不得返回猜测坐标；`ribbon/menu/dialog` 由运行时探测（UIAutomation COM / Ribbon CommandBars / 窗口树）确定目标几何；仅当本次无法可靠确认时返回 `locatable=false` + 具体原因（`unavailable/not_foreground/offscreen`）。**不得在设计上把 `ribbon/menu/dialog` 永久排除，也不得用写死的 `unsupported` 冒充探测结果。**

**DIAGNOSTICS**
- 签名：`DIAGNOSTICS(params:{}) -> {versions{...}, model{state, model_name, verified_call}, quota{used,limit}, degraded_reason?, channels{interface,frame}, last_error{code,external}, evidence_count, history_count}`
- 业务：高级诊断，不含 Key/请求头/私人工作簿内容/原始模型响应。
- 前置：无。
- 后置：只读。
- 异常：无（字段缺失以 `UNKNOWN` 表示）。
## 2.3 数据模型

### 2.3.1 设计目标

1. **与 spec 术语一一对应**：任务地图、授权对象、观察许可、云发送许可、感知通道、证据版本、提示/指导/小目标、受阻、重要错误、完成核验、待确认、归档、恢复。
2. **版本可失效**：所有可操作结果（卡片、定位、步骤、草稿、对话上下文）都携带 `EvidenceVersion`；对象/权限/任务变化即整体失效，避免“旧结果贴新表”。
3. **事实与推测分离**：证据只记录“已观察到的事实 + 来源 + 时间”；模型输出只作为 `inferred/hypothesis`，UI 必须分区展示。
4. **最小持久化**：默认只存内存任务地图；历史仅最小字段；不存原始云响应、完整屏幕录像、请求头、密钥、单元格值集合（除用户勾选证据日志的既有行为）。
5. **能力可降级**：画面通道、功能区/菜单/对话框定位、视觉模型都以“能力状态”显式表达，而不是假装可用。

### 2.3.2 模型实现

```plantuml
@startuml
skinparam classAttributeIconSize 0

class EvidenceRef {
  evidence_id : str
  address : str
  source : interface|frame|user_feedback
  observed_at : str
  fact : CellFact
  version : EvidenceVersion
}

class CellFact {
  cell_type : str
  value_literal : str
  formula : str
  is_error : bool
  error_text : str
}

class EvidenceVersion {
  task_id : str
  task_revision : int
  permission_version : int
  collection : int
  workbook_key : str
  sheet : str
}

class TaskMap {
  goal : str
  goal_inferred : bool
  scope : Scope
  constraints : list
  acceptance : list~AcceptanceItem~
  progress : Progress
  dependencies : list
  uncertainties : list
  revision : int
  +apply_evidence(refs : EvidenceRef[])
  +apply_feedback(kind, text)
  +invalidate(version)
}

class AcceptanceItem {
  key : str
  description : str
  verifiable : bool
  verified_by : str
}

class Progress {
  state : NO_TASK|IN_PROGRESS|PAUSED|PENDING_CONFIRM|COMPLETED
  done : list
  pending : list
  needs_review : list
}

class Scope {
  workbook_key : str
  opened_instance : str
  sheet_follow : bool
  current_sheet : str
  watched_addresses : list
  max_cells : int
}

class Authorization {
  workbook_key : str
  observe : GRANTED|PAUSED|REVOKED|NONE
  cloud : GRANTED|REVOKED|NONE
  channel_interface : ACTIVE|PAUSED|REVOKED|UNSUPPORTED
  channel_frame : ACTIVE|PAUSED|REVOKED|UNSUPPORTED
  +can_collect() : bool
  +can_send() : bool
}

class IssueRecord {
  issue_key : str
  address : str
  issue_type : str
  first_seen : EvidenceVersion
  last_seen : EvidenceVersion
  evidence_strength : CONFIRMED|SUSPECTED|NOT_OBSERVED
  resolution : UNKNOWN|RESOLVED|STILL_PRESENT|EVIDENCE_INSUFFICIENT
  +matches(issue) : bool
}

class Reminder {
  reminder_id : str
  kind : HINT|ERROR|CLARIFY
  text : str
  evidence_strength : CONFIRMED|SUSPECTED|INSUFFICIENT
  dedupe_key : str
  dismissed_at : EvidenceVersion
  version : EvidenceVersion
}

class GuidanceSession {
  small_goal : str
  state : NONE|ACTIVE|ENDED_COMPLETED|ENDED_USER|INVALIDATED
  steps : list~GuidanceStep~
  completed : set
  skipped : set
  version : EvidenceVersion
  +advance(refs : EvidenceRef[]) : bool
  +locatable_targets() : list~UiTarget~
}

class GuidanceStep {
  step_id : str
  text : str
  target : UiTarget
  done_when : DonePredicate
  locatable : bool
}

class UiTarget {
  kind : cell|ribbon|menu|dialog
  address : str
  label : str
  path : str
  locatable : bool
  reason : str
}

class DonePredicate {
  kind : value_changed|formula_contains|not_error|selection_reached|cell_nonblank
  address : str
  expected : str
}

class InterventionSignal {
  no_progress_streak : int
  repeated_edit_count : int
  recent_negative_feedback : bool
  dwell_ms : int
  still_authorized_foreground : bool
  help_intensity : quiet|moderate|active
  familiarity : novice|basic|comfortable|advanced|expert
}

class CompletionVerdict {
  state : COMPLETED|PENDING_CONFIRM|IN_PROGRESS|PAUSED
  reasons : list
  evidence_ids : list
  acceptance : list~AcceptanceItem~
}

class TaskRecord {
  record_id : str
  goal : str
  requirements : str
  progress_state : str
  issues_summary : list
  source : str
  recovery : RecoveryInfo
  created_at : str
  updated_at : str
}

class RecoveryInfo {
  workbook_display_name : str
  last_sheet : str
  last_goal_revision : int
  needs_reauthorization : bool
  guidance_resume : false
}

EvidenceRef --> CellFact
EvidenceRef --> EvidenceVersion
TaskMap --> Scope
TaskMap --> Progress
Progress --> AcceptanceItem
TaskMap --> EvidenceRef : cites
IssueRecord --> EvidenceVersion
Reminder --> EvidenceVersion
GuidanceSession --> GuidanceStep
GuidanceStep --> UiTarget
GuidanceStep --> DonePredicate
CompletionVerdict --> AcceptanceItem
TaskRecord --> RecoveryInfo
InterventionSignal ..> Reminder : decides
TaskMap --> IssueRecord : tracks
@enduml
```

关系与多重性：
- `TaskMap 1 — * EvidenceRef`：任务地图只引用证据 ID，不复制整格值（证据日志在用户同意时另存）。
- `TaskMap 1 — * IssueRecord`：每个问题有稳定 `issue_key`，用于去重与核验。
- `GuidanceSession 1 — 1..8 GuidanceStep`；任一时刻至多一个 `ACTIVE` 会话。
- `Reminder 1 — 1 EvidenceVersion`；旧版本提醒不得重新展示。

### 2.3.3 生命周期与持久化

| 对象 | 创建 | 失效/销毁 | 持久化 |
|---|---|---|---|
| `Authorization` | `CONFIRM` | `REVOKE`/跨簿 `UNBOUND`/进程退出 | 不持久化（重启需重新授权） |
| `TaskMap` | `INTENT` | 任务完成归档/用户新建 | 内存；归档时提取最小字段 |
| `EvidenceRef` | `READ/OBSERVE` 成功 | 下一次发布、版本变化、离开环境 | 仅 `persist=true` 时进证据日志（既有） |
| `IssueRecord` | 首次分析/本地事实派生 | `TaskMap` 重建/对象变化 | 归档时仅存摘要 |
| `Reminder` | 介入评估 | 关闭/拒绝/版本变化 | 不持久化 |
| `GuidanceSession` | `GUIDE_START` | `GUIDE_END`/完成/失效 | 不持久化（恢复不恢复指导） |
| `TaskRecord` | `ARCHIVE` | 用户删除 | `history/<record_id>.json`，原子写 |

归档文件最小字段（不是数据库表）：`record_id, goal, requirements, progress_state, issues_summary[{address, issue_type, resolution}], source(workbook display name + sheet), recovery{last_goal_revision, needs_reauthorization}, created_at, updated_at`。禁止写入：完整单元格值、原始模型响应、Key、请求头、屏幕录像。

## 2.4 并发与失效策略

1. **单一权威**：worker 串行管道是唯一权威；UI 的 `_state/_advice` 只是投影。浮窗不持有可写状态（延续 `local_floating.py:159-168` 的“点击时复核”）。
2. **单在途**：`AnalysisScheduler` 在 `IN_FLIGHT` 时只入队；worker 本身一次只处理一条请求。任何 UI 路径（提示/指导/反馈/读取）都不得绕过调度器直接发 `ANALYZE`。
3. **有界队列（2）+ 合并**：入队时比较 `change_fingerprint`；相同则丢弃；已满 2 条则丢中间、留最新。每次只发送最新队列项。
4. **版本令牌**：每次请求携带 `(task_id, task_revision, permission_version, collection, workbook_key, sheet, map_revision)`。返回不匹配时：
   - 模型结果 → `STALE`，不写 `TaskMap`，不出现卡片/指导；
   - 观测结果 → 丢弃并 `OBSERVE` 重试 0 次（下一次调度重新触发）。
5. **对象/权限变化即失效**：`FEEDBACK(correct)`、`PAUSE/REVOKE`、`SET_CLOUD(False)`、换簿、换表（若 `sheet_follow=false`）都递增 `TaskMap.revision` 或 `permission_version`，并撤销 `Reminder/GuidanceSession/chat draft/locate`。
6. **离开授权环境**：`observation_gate` 每 500ms 用缓存 HWND + 活动簿检查（不读格）；`BLOCKED` 时 `OBSERVE` 不发布、`dwell` 不累加；返回后重置 `no_progress_streak` 的计时（保留“无进展次数”但不算受阻时间）。
7. **额度与降级并发**：额度计数只在“请求真正发出”时 +1；并发路径由调度器单线程事件循环串行化，避免双计。
8. **关闭**：`CLOSE` 仍为最高优先级；关闭中不接收新 `OBSERVE/ANALYZE`；未确认释放保持 `CLEANUP_UNCONFIRMED`（沿用现有语义）。
9. **状态刷新竞态**：`relay(QueuedConnection)` 保证回填在 GUI 线程；过期回调通过 `request_seq` 丢弃（新增序号，不与 `_busy` 混用）。

## 2.5 Qt 界面信息架构

### 2.5.1 主窗口（`e18_ui` 重构）

1. **顶部固定条（不随正文滚动）**
   - 左：`观察：已授予/暂停/已撤销`、`画面：未启用`、`云发送：已授权/未授权/额度 3/20`（三个独立 chip，真实状态）。
   - 右：`暂停 / 恢复 / 撤销观察 / 收起悬浮窗`。按钮固定高度、可换行但不裁切。
2. **左侧导航**：`新建任务 / 当前工作 / 历史 / 高级诊断`。不显示 UUID、collection、evidence id。
3. **新建页（两步）**
   - 步骤 1：一句目标输入（`ImeSafeLineEdit/QTextEdit`，主按钮“继续”），下方 2–3 个示例短语；不要求文件/表/范围。
   - 步骤 2：`确认工作簿` 卡片（显示文件名 + 工作表名 + “将观察的范围”自然语言摘要），两个独立开关：`允许观察当前工作簿`、`允许把必要内容发送到云端（可稍后开启）`；“高级（可选）”折叠区才出现范围/结果位置。
   - 空表提示：`这是一张空白表，可以从 A1 开始`；无 Excel 时只给“请先打开 Excel 和目标工作簿”，不代操作。
4. **当前工作页**
   - 目标卡（可编辑，编辑即 `FEEDBACK(correct)`）。
   - 当前理解卡：范围/验收/进度/依赖/不确定项（来自 `TaskMap`，推测项带“推测”标记）。
   - 证据卡：最近一次观测摘要（时间、格数、变化、错误数），点击“查看证据”展开（地址 + 值/公式 + 来源），仍不显示 UUID。
   - 问题卡：`严重程度/位置/事实/影响/状态（已证实/怀疑/不足）/核验按钮`。
   - 操作条：`提示`、`指导`、`结束指导`（指导中可用）、`提问`。
5. **历史页**：真实列表（目标、状态、更新时间、恢复）；空态为“还没有历史任务”，不造示例。
6. **高级诊断对话框**：版本号、模型名与 `verified_call`、额度、降级原因、通道状态、最近错误码与外发状态、证据/历史计数；明确“此页不含私人内容”。
7. **可达性**：正文 `QScrollArea`，操作条固定；`setMinimumWidth(0)` + `Expanding` 按钮；640×480 与 125% 下所有按钮可点；`QTextEdit` 使用 IME 安全子类。

### 2.5.2 悬浮窗（`local_floating` 重构）

1. **折叠壳（默认）**：`F` 标 + 当前任务短句（≤1 行）+ `接口●/云●` 两个状态点 + `展开`。高度 44–56px；不显示操作按钮。
2. **展开壳**：
   - 头部：任务名 + `收起`。
   - 状态行：`观察中/已暂停/已撤销`、`云：可用/已降级（额度）/未授权`、`画面：未启用`。
   - **唯一主提醒槽**：按 `Reminder.kind` 渲染（方向提示一句话 / 错误卡：位置+事实+影响+“查看指导” / 澄清问题：单问题 + 输入）。
   - 操作行：`提示` `指导` `自由输入`（三项常驻）；指导中追加 `结束指导`（固定可见，不随正文滚走）。
   - 当前小目标行：`正在指导：<一句小目标> · 步骤 2/4`。
   - 底部：`打开主窗口`、`设置`。
3. 行为：
   - `WA_ShowWithoutActivating` + `WindowStaysOnTopHint`；不抢 Excel 焦点。
   - 折叠/展开只改呈现，不改权限；`closeEvent` 隐藏而非退出（沿用）。
   - 指导完成 → 自动回到折叠壳（安静）；错误监测继续。
   - 主窗与浮窗共用 `ViewModel`，同一 `reminder/guidance/channels/quota` 字段。
4. 视觉：不遮挡 Excel 关键编辑区（默认贴右上，宽度 320，展开高度 ≤ 屏幕可用高度 - 90）；125% 下 `QScrollArea` 承载正文，操作条固定。

### 2.5.3 两窗一致性

`ViewModel` 由 `TaskSetupWindow` 生成：`{task, channels, quota, reminder, guidance, status, can_chat, enabled{}}`。浮窗只读；按钮点击通过 owner 方法执行；`presentation_changed` 同时刷新两窗。禁止任何浮窗本地任务状态副本。

## 2.6 降级与错误语义

| 场景 | 用户可见语义 | 内部行为 | 禁止 |
|---|---|---|---|
| 无 Excel/无目标工作簿 | “请先打开 Excel 和目标工作簿，我再开始跟随” | `INTENT` 可建任务，`CONFIRM` 前提示打开 | 启动/操作 Excel |
| 换到未授权工作簿 | “当前工作簿未授权，需重新确认” | `UNBOUND`，清空证据/分析/指导 | 沿用旧授权 |
| 同簿换表 | 静默跟随，状态行更新表名 | `sheet` 更新，重建关注地址 | 沿用旧表地址 |
| 离开授权环境 | 状态“已暂停观察（离开工作簿）” | 停止采集/受阻计时，返回恢复 | 继续读其他窗口 |
| 云许可未授 | “云发送：未授权（仅本地观察）” | 不自动分析，`HINT` 仍本地可用 | 用画面/接口冒充云 |
| 会话额度用尽 | “本会话分析 20/20，已停止自动分析；可继续本地提示/指导” | `DEGRADED_QUOTA`，不发模型 | 静默继续调用 |
| 后端不可用 | “分析暂不可用，当前仅本地观察” | `DEGRADED_BACKEND`，无重试/无备用模型 | 伪装完成/补预设答案 |
| 模型失败 | 错误卡：原因/外发/数据/恢复 | 清空旧建议，保留本地证据 | 显示“已完成” |
| 无法定位（单元格） | “暂时无法精确定位：<原因>；请确认 Excel 在前台且目标可见” | `locatable=false` | 画猜测框/固定箭头 |
| 功能区/菜单/对话框本次无法可靠定位 | “暂时无法精确定位该功能区/菜单/对话框目标：<原因>；可先按文字说明操作，或确认 Excel 在前台且目标可见” | `locatable=false` + 运行时具体原因（不得写死 `unsupported`） | 宣称永久不支持 / 画猜测框 |
| 画面通道 | “画面观察：首版未启用（仅接口）” | `channel_frame=UNSUPPORTED` | 把接口当画面 |
| 证据不足 | “待确认：证据不足，无法确认已完成” | `PENDING_CONFIRM` | 标记完成/自动归档 |
| 旧版本 | 卡片/定位/指导直接消失，状态提示“已更新” | 版本失效 | 显示旧 UUID/旧地址 |

错误码映射：沿用 `error_cards._CODE_TITLES/_CODE_ACTIONS`（`error_cards.py:56-99`），新增：
`OBSERVE_LEFT_APP`（未外发，恢复：回到工作簿）、`OBSERVE_BOOK_CHANGED`（未外发，恢复：重新确认）、`QUOTA_EXCEEDED`（未发送，恢复：新会话或调整）、`LOCATE_UNSUPPORTED`（未外发，恢复：按文字说明）、`GUIDE_STALE`（未外发，恢复：重新提示/指导）、`HISTORY_WRITE_FAILED`（未外发，恢复：检查目录）。
## 2.7 测试策略

### 2.7.1 测试分层与替身纪律

| 层 | 工具/位置 | 替身边界 | 禁止 |
|---|---|---|---|
| 纯函数/模型 | `tests/test_task_map.py`、`test_intervention.py`、`test_completion.py`、`test_guidance.py` | 纯数据，无 Qt/无 IO | 不得把夹具结果当真实模型结果 |
| 服务/离线事件序列 | `LocalTaskService` + `FakeCells`（`tests/test_local_authority.py`）+ `FakeClient`（`test_local_setup_gui.py`） | 仅测试内：合成单元格、固定时钟、脚本化模型 | 正常启动入口不得选择 fixture worker（现有 `fixtures/offline_authority_worker.py` 已注明 TEST-ONLY） |
| Qt 行为 | `QApplication + QTest`，沿用 `test_e18_real_ui.py` / `test_local_floating.py` 夹具 | 仅测试内 | 不得用截图/像素断言冒充可访问性 |
| 合成表零模型 Excel | 手工脚本 `tools/check_e19_live.py`（新增，需真实 Excel） | 真实 COM，模型关闭 | 不得替代真实 MaaS；不得保存私人工作簿 |
| 真实模型 | 本轮**0 次请求** | 无 | 不得读取/输出 Key、server.env、请求头 |

### 2.7.2 必须覆盖的离线事件序列（逐条对应 spec）

| 编号 | 场景 | 断言要点 | 对应章节 |
|---|---|---|---|
| S1 | 正常推进（连续有效编辑） | 0 主提醒、0 模型自动调用之外的打扰；`intervention=QUIET` | 5.3.1-1 |
| S2 | 仅长时间停顿 | 不判受阻；`dwell` 增加但 `Reminder=None` | 5.3.1-3 |
| S3 | 不同但正确路线 | 指导 `completed` 按目标判定；无错误卡 | 5.3.1-2、5.4.1-7 |
| S4 | 受阻组合（无进展+反复无效+负反馈） | 恰好 1 条 `HINT`，文案不含操作序列 | 5.3.1-4 |
| S5 | 重要错误（结果格错误值 + 公式漏引） | 1 条 `ERROR`，含位置/事实/影响/指导入口 | 5.3.1-5 |
| S6 | 证据不足的疑点 | `evidence_strength=SUSPECTED` 不升级为错误 | 5.3.1-5 |
| S7 | 拒绝后同问题 | 同 `dedupe_key` 不再出现；新证据后可再评估 | 5.3.1-9 |
| S8 | 指导中独立错误 | 只有一个主卡（指导内合并） | 5.3.1-10 |
| S9 | 提示 vs 指导 | `HINT` 无步骤；`GUIDE_START` 直接一个小目标 | 5.4.1-2/3 |
| S10 | 操作后自动进展/跳过/完成撤层 | `step_index` 自动推进；`state=ENDED_COMPLETED`；指导层消失 | 5.4.1-6/7/8 |
| S11 | 结束指导 | 指导层消失；`authorization` 不变；错误监测仍评估 | 5.4.1-9 |
| S12 | 无法定位（单元格离屏/编辑中） | `locatable=false` + 原因；无 overlay | 5.4.1-5 |
| S13 | 功能区/菜单/对话框 | 运行时探测：可定位给真实几何，本次不可靠则 `locatable=false`+具体原因；不宣称完整指导 | 5.4.1-4 |
| S14 | 换表（同簿） | `OBSERVE` 成功、`sheet` 更新、证据重建、指导失效 | 5.1.1-4 |
| S15 | 换簿 | `UNBOUND`、证据/分析/指导清空、要求重新确认 | 5.1.1-4、4.2-5 |
| S16 | 离开/返回 | 离开不发布、`dwell` 不累加；返回恢复采集 | 4.2-5 |
| S17 | 暂停/恢复/撤销 | 暂停不自动恢复；撤销后切回原簿也不恢复；恢复需同任务 | 5.1.1、6.2 |
| S18 | 请求合并/在途/额度 | 连发 10 变 → 1 次分析；在途合并；第 21 次 `DEGRADED_QUOTA` | 4.1-1/2/3 |
| S19 | 迟到结果 | 返回前换表/暂停 → `STALE`，卡片/地图不变 | 5.2.1-7 |
| S20 | 空白表开始 | 全 blank 可 `ACTIVE`；`scope_candidate` 有效；无拒绝 | 5.1.1-7 |
| S21 | 必要澄清 | 只 1 个问题；不先发问卷 | 5.2.1-2 |
| S22 | 错误修复核验 | 旧 issue → `RESOLVED`；EMPTY → `EVIDENCE_INSUFFICIENT`；未再报告 ≠ 已解决 | 5.5.1-5 |
| S23 | 完成/暂停/待确认 | 保存/关窗/EMPTY/结束指导单独 → 最高 `PENDING_CONFIRM`；目标+验收+结果+收尾 → `COMPLETED` | 5.6.1-1/2/3 |
| S24 | 归档/恢复 | 证据充分才归档；恢复不恢复权限/指导；按当前文件重核验 | 5.6.1-4/8 |
| S25 | 两窗状态 | 同一提醒/指导/双通道/额度；无第二份任务 | 5.7.1-12 |
| S26 | 低高度/125%/滚动 | 640×480、125% 下按钮完整；正文可滚；不裁切 | 5.7.1-13 |
| S27 | IME Enter | preedit 中 Enter 不发送；选词后 Enter 才发送 | 5.7.1-14 |
| S28 | 反馈/反驳 | 更新 `TaskMap.revision`；旧卡片/定位/草稿失效；不再坚持旧判断 | 5.5.1-1/2/4 |
| S29 | 空历史 | 空数组、空态文案；无虚构记录 | 5.7.1-5 |
| S30 | 不显示虚假状态 | 无假绿点/假完成/假保存；画面通道显示未启用 | 5.7.1-15 |

### 2.7.3 现有测试的复用与修改

- 复用：`test_e18_real_ui.py`（新建/确认/导航/浮窗折叠/IME/小窗口）、`test_local_floating.py`（共享状态/排队停止/权限变更/关闭失败）、`test_e17_issue_recheck.py`（三态语义）、`test_observation_changes.py`（比较域清空）、`test_result_review.py`（本地盘点边界）、`test_error_card_states.py`（外发事实）。
- 需要调整（因需求变化）：现有断言“必须填工作表/范围/结果”与“悬浮窗初始按钮可见”将与新 IA 冲突，应改为“高级区可选”和“折叠态安静/展开态要素齐全”；不得删除原有的权限/失效/失败断言。
- 新增：`test_task_map.py`、`test_intervention.py`、`test_completion.py`、`test_guidance.py`、`test_analysis_scheduler.py`、`test_history_resume.py`、`test_ui_targets.py`、`test_workbook_scope.py`。

## 2.8 实施批次与验收方式（供任务拆分环节生成 tasks.md）

> 本节是**实施顺序建议**，不是 tasks.md；tasks.md 由任务拆分环节依据本设计生成，写入同目录。批次按依赖排序，每批都必须可运行、可测试，不允许以“分阶段”为由留空壳或 mock 进入正常入口。

| 批次 | 任务 | 依赖 | 验收方式 | 本轮可完成 |
|---|---|---|---|---|
| B0 | 数据契约：`EvidenceVersion/TaskMap/IssueRecord/Reminder/GuidanceSession/UiTarget` + 版本令牌 + 序列化边界 | — | 纯函数单测；JSON 校验；无 UI 变更 | 是 |
| B1 | 授权对象升级：`AuthorizationScope`（workbook 级、sheet 跟随、离开/返回门禁）；`scope/task_intent`；`UNBOUND` | B0 | 离线 S14/S15/S16/S17/S20；合成表脚本 | 是（真实 Excel 需手工） |
| B2 | 持续观察与调度：`OBSERVE`、`analysis_scheduler`、额度/降级/合并/迟到 | B0/B1 | 离线 S18/S19/S21；Qt 额度展示 | 是（模型请求=0，用脚本化模型替身） |
| B3 | 理解与介入：`TaskMap` 更新、`intervention`、偏好阈值、`HINT/FEEDBACK`、单提醒槽 | B2 | 离线 S1–S8/S28；Qt 主卡唯一 | 是 |
| B4 | 动态指导：`GuidanceSession`、`GUIDE_*`、自动进展/跳过/撤层、`ui_targets`（cell 优先） | B2/B3 | 离线 S9–S13；Qt 结束指导常驻 | 是（功能区/菜单/对话框真实探测受限） |
| B5 | 核验/完成/归档/恢复：`RECHECK/EVALUATE/ARCHIVE/HISTORY/RESUME`、`history` | B3/B4 | 离线 S22/S23/S24/S29；恢复后重核验 | 是 |
| B6 | 主窗/浮窗接线：`e18_ui` 重构、`local_floating` 重构、`ViewModel`、诊断对话框、可达性/IME | B3–B5 | Qt S25/S26/S27/S30；既有 E18/浮窗测试修订 | 是 |
| B7 | 回归与受限报告：全量离线序列、Qt 行为、合成表零模型脚本；记录失败与未验证边界 | B6 | `pytest -q`（桌面套件）；手工清单 | 是（真实 MaaS/真实 Excel 端到端不在本轮） |

每项任务的标注必须包含：`验收=离线事件/Qt/合成表零模型/待真实模型`；外部受限项在 tasks.md 中单列，不得伪装为“已完成”。

## 2.9 外部受限与未验证边界

1. **视觉/图像模型能力未核实**：当前 `OpenAICompatibleModel` 只发送文本 `messages`（`model_client.py:365-370`），请求体无 `image_url`/base64 结构；`ModelSettings` 也无视觉参数。设计不假设文本模型支持图像，不私自换模型。结构化 Excel/UI 信息优先；若后续需要画面理解，必须先核实 MaaS 接口与模型能力，再单独立项。
2. **功能区/菜单/对话框定位**：现有 `locate_cell` 只用 COM 几何 + `RangeFromPoint`。**本轮实现运行时探测**（UIAutomation COM + Ribbon/CommandBars + 窗口树），首批覆盖建表/数字格式/筛选等可验证目标；真实覆盖率取决于 Excel 版本、语言、前台窗口状态，未在本机真实 Excel 验证前如实标注。探测不可靠时**运行时**返回 `locatable=false` + 具体原因并给文字替代，**不得设计上永久排除，也不得画猜测框**。
3. **Excel 事件驱动**：现有 worker 是请求-响应管道，无 COM 事件推送；设计用“有界轮询 + 去抖”实现持续观察，事件订阅留待后续。轮询期间“离开授权环境”依赖前台 HWND/活动簿检查，存在窗口切换瞬间的竞态，未做真实长时验证。
4. **画面通道**：首版无屏幕采集，状态固定 `UNSUPPORTED`；不得以接口状态冒充画面观察。
5. **真实 MaaS 请求**：本轮 0 次；所有模型相关测试使用脚本化替身（仅测试内）。模型输出质量、视觉能力、真实限流/额度、真实超时行为均未验证。
6. **真实 Excel 端到端**：合成表脚本可覆盖空白表/公式/错误值/换表，但 125% DPI、双屏、不同 Excel 版本、受保护视图、合并单元格、冻结窗格等边界未在本轮验证；现有 `locate_cell` 对合并/隐藏/冻结明确拒绝。
7. **恢复与归档**：文件系统权限、网络盘、只读目录、损坏记录的行为需在 B5 用故障注入测试覆盖；真实多用户/多机共享不在范围。
8. **性能**：`OBSERVE` 轮询对 CPU/COM 占用的真实影响未测；200 格上限、60s 超时沿用现有约束，未做更大范围验证。
9. **输入法**：仅 `QLineEdit` 有 preedit 保护；若自由输入改用 `QTextEdit`，需新增 `ImeSafeTextEdit` 并测试（S27）。
10. **作者验证 vs 独立验证**：本设计不宣称整体 MVP 完成，也不替代独立外审/换机复测；所有“已实现”以当前工作区实读为依据，运行时行为仍需测试证据。

---

**文档边界**：本文件只做技术设计，不包含实现代码、不生成 tasks.md。tasks.md 由任务拆分环节基于本设计（2.0 映射、2.8 批次）生成，写入 `.codeartsdoer/specs/follow_along/tasks.md`。