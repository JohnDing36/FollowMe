# E19 跟随式协作编码任务清单

依据：`spec.md`（需求规格）与同目录 `design.md`（技术设计 2.0/2.8/2.9）。
工作区：本仓库 `apps/desktop` 工作面，分支 `feature/e9-observation`。
本文档只拆分任务，不包含实现代码；所有复选框初始为未勾选。

## 0. 执行约定（先读，避免误操作）

1. **工作区纪律**：当前工作区含大量 E13–E18 未提交修改与未跟踪文件，视为基线。禁止 `git reset`、`git clean`、切换工作区、丢弃修改；不得用 Git HEAD `8aeedb5` 覆盖当前文件。不要在本轮提交或推送。
2. **真实模型预算**：本轮真实 MaaS 请求 **0 次**。所有模型路径必须使用 `apps/desktop/tests/test_model_analysis.py::ModelFixture` 或 `apps/desktop/tests/fixtures/offline_authority_worker.py`（TEST-ONLY）。正常启动入口不得选择 fixture worker。任何“待真实模型”项保持未勾选。
3. **测试命令**：以下命令默认在 `apps/desktop` 目录执行。
   - 单文件：`python -m pytest tests/test_task_map.py -q`
   - 单用例：`python -m pytest tests/test_intervention.py::test_s01_normal_progress_is_quiet -q`
   - 全量桌面套件：`python -m pytest tests -q`
4. **验收标签**：
   - `[离线]`：纯函数或 `LocalTaskService + FakeCells/FakeClient` 事件序列，无 Qt、无真实 Excel、无真实模型。
   - `[Qt]`：`QApplication + QTest`，需要桌面会话，不需要真实 Excel。
   - `[真Excel]`：`tools/check_e19_live.py` 对临时合成表副本执行，需真实 Excel；本轮只保证脚本可写，执行结果按手工记录。
   - `[真模型:本轮0]`：必须真实 MaaS 才能验证，本轮不执行，保持未勾选。
   - `[受限]`：当前外部能力无法实现，只做契约与降级，任务保持未勾选并说明边界。
5. **完成判定**：子任务只有在对应命令通过、且原始输出保留后才可勾选；失败输出不得删除。`[真模型:本轮0]`、`[真Excel]` 未执行项不得勾选。
6. **不得**：以“界面看起来对”替代 pytest；以脚本模型替身输出冒充真实模型结果；以接口通道状态冒充画面通道；把“未再报告”写成“已解决”。

## 1. 批次依赖与覆盖

```
B0 契约 ──> B1 授权/观察 ──> B2 调度 ──> B3 理解/介入 ──> B4 指导 ──> B5 核验/完成/归档
                                                        └──────────────> B6 主窗/浮窗接线 ──> B7 回归/受限报告
```

需求覆盖对照：

| 需求 | 任务 |
|---|---|
| 5.1.1-1/2/7、4.5-4（自然语言开始、内部校验、空白表） | 2.2、2.3、2.6、7.3 |
| 5.1.1-3/8、6.2（双许可独立、双通道） | 2.3、7.3、7.4 |
| 5.1.1-4、4.2-5（工作簿级授权、换表/换簿、离开返回） | 2.1、2.4、2.7、2.8 |
| 4.1-1/2/3、5.2.1-3/6/7/8（去抖、单在途、队列、额度、迟到、无重试） | 3.1–3.4 |
| 5.3.1 全部（安静、不同路线、受阻组合、错误有据、去重、单提醒、偏好） | 4.1–4.7 |
| 5.4.1 全部（提示/指导分离、小目标、定位覆盖、自动进展、跳过、退场、结束指导） | 5.1–5.7 |
| 5.5.1（反馈更新、旧版本失效、三态核验） | 4.4、6.1、6.4 |
| 5.6.1 全部（完成三态、归档、恢复） | 6.2–6.4 |
| 5.7.1-1..15（主窗/浮窗、共享状态、缩放、IME、不造假） | 7.1–7.9 |
| 4.4（可观测、用量可见、日志） | 6.4、7.3、7.4、8.4 |

## 2. 批次 B0：数据契约、版本令牌与序列化边界

批次出口：新增 8 个契约对象可独立构造、可 JSON 序列化、版本不匹配可判定失效；不接入 UI、不读取 Excel、不调用模型。

### 2.1 建立任务地图与证据版本契约
- [ ] 目标：定义 `EvidenceVersion`、`CellFact`、`EvidenceRef`、`AcceptanceItem`、`Progress`、`IssueRecord`、`Reminder`、`TaskMap` 的纯数据契约；`TaskMap` 只允许从“已发布观测 + 用户输入 + 已发布分析”派生，推测项必须 `inferred=True` 并带来源。
- 涉及文件：新增 `apps/desktop/src/followme_local/task_map.py`。
- 依赖：无。
- 验收：`[离线] python -m pytest tests/test_task_map.py -q`，用例 `test_evidence_ref_serializes_without_workbook_path`、`test_inferred_items_are_marked`、`test_issue_key_is_stable_across_reason_case`。
- 条件：可独立完成。

### 2.2 建立定位目标契约
- [ ] 目标：定义 `UiTarget(kind=cell|ribbon|menu|dialog, address, label, path, locatable, reason)` 与 `fallback_text()`；契约层只允许 `locatable=False + reason`，禁止构造猜测坐标。
- 涉及文件：新增 `apps/desktop/src/followme_ui/ui_targets.py`（本批只放契约与降级文案，探测在 5.3）。
- 依赖：无。
- 验收：`[离线] python -m pytest tests/test_ui_targets.py -q`，用例 `test_ui_target_requires_known_kind`、`test_unsupported_target_has_fallback_text`、`test_cell_target_without_reason_is_not_locatable`。
- 条件：可独立完成。

### 2.3 建立指导会话数据契约
- [ ] 目标：定义 `GuidanceSession`、`GuidanceStep`、`DonePredicate` 与 `GuidanceView` 的纯数据契约；本批只支持构造、序列化、`state` 枚举，不实现推进（推进在 5.1）。
- 涉及文件：新增 `apps/desktop/src/followme_local/guidance.py`（仅契约段）。
- 依赖：2.1、2.2。
- 验收：`[离线] python -m pytest tests/test_guidance.py -q -k "contract"`，用例 `test_contract_session_has_at_most_one_active`、`test_contract_step_requires_done_when`。
- 条件：可独立完成。

### 2.4 实现统一版本令牌与失效判定
- [ ] 目标：提供 `make_version(...)`、`EvidenceVersion.is_same_scope(other)`、`TaskMap.invalidate(version)` 的判定规则；版本元组固定包含 `task_id/task_revision/permission_version/collection/workbook_key/sheet`。
- 涉及文件：修改 `apps/desktop/src/followme_local/task_map.py`。
- 依赖：2.1。
- 验收：`[离线] python -m pytest tests/test_task_map.py -q -k version`，用例 `test_version_mismatch_invalidates_task_map`、`test_same_version_keeps_evidence`、`test_sheet_change_changes_version`。
- 条件：可独立完成。

### 2.5 固定序列化边界
- [ ] 目标：所有契约提供 `to_wire()`（JSON 可序列化、无 `Path`/枚举对象）；禁止输出工作簿绝对路径、原始模型响应、密钥、请求头；`workbook_key` 只输出规范化短标识，不输出完整路径。
- 涉及文件：修改 `apps/desktop/src/followme_local/task_map.py`、`apps/desktop/src/followme_ui/ui_targets.py`、`apps/desktop/src/followme_local/guidance.py`。
- 依赖：2.1–2.4。
- 验收：`[离线] python -m pytest tests/test_task_map.py -q -k wire`，用例 `test_wire_is_plain_json`、`test_wire_never_contains_absolute_workbook_path`、`test_wire_never_contains_raw_model_response`。
- 条件：可独立完成。

### 2.6 建立纯函数单测基线
- [ ] 目标：补齐 B0 单测，禁止在测试内启动 Qt、读取文件或调用模型；测试夹具只用内存数据。
- 涉及文件：新增 `apps/desktop/tests/test_task_map.py`；新增 `apps/desktop/tests/test_ui_targets.py`（契约子集）；新增 `apps/desktop/tests/test_guidance.py`（契约子集）。
- 依赖：2.1–2.5。
- 验收：`[离线] python -m pytest tests/test_task_map.py tests/test_ui_targets.py tests/test_guidance.py -q`，全部通过且无网络/无 Qt 导入。
- 条件：可独立完成。

## 3. 批次 B1：授权对象升级与观察门禁

批次出口：授权以工作簿为单位；同簿换表跟随；换簿进入 `UNBOUND` 并清空证据；离开授权环境不发布观测、不计受阻时间；空白表可进入 `ACTIVE`；既有 `PROPOSE/CONFIRM/READ` 语义与 E13–E18 测试保持兼容。

### 3.1 新增工作簿级授权对象
- [ ] 目标：新增 `AuthorizationScope(workbook_key, opened_instance, sheet_follow=True, current_sheet, watched_addresses, max_cells=200)` 与 `workbook_key(path)`（规范化盘符/路径，不暴露完整路径）；提供 `with_sheet(sheet)` 重建同地址关注集合。
- 涉及文件：修改 `apps/desktop/src/followme_local/scope.py`。
- 依赖：2.1。
- 验收：`[离线] python -m pytest tests/test_workbook_scope.py -q -k authorization_scope`，用例 `test_authorization_is_workbook_level`、`test_with_sheet_keeps_same_addresses`、`test_scope_rejects_more_than_200_cells`。
- 条件：可独立完成。

### 3.2 扩展草稿允许技术字段留空
- [ ] 目标：新增 `Draft.create_v2(goal, requirements="", expected="", workbook, sheet=None, area=None, result=None, persist=False, scope_candidate=None)`；`area/result` 缺省时取内部候选，仍执行 200 格与“结果必须在范围内”校验；保留原 `Draft.create` 与 `PROPOSE` 行为不变。
- 涉及文件：修改 `apps/desktop/src/followme_local/scope.py`。
- 依赖：3.1。
- 验收：`[离线] python -m pytest tests/test_workbook_scope.py -q -k "draft_v2"`，用例 `test_propose_v2_accepts_missing_area_and_result`、`test_propose_v2_still_rejects_result_outside_range`、`test_legacy_draft_create_is_unchanged`。
- 条件：可独立完成。

### 3.3 新增自然语言意图解析
- [ ] 目标：新增 `parse_goal(goal, *, sheet=None, used_range=None, has_data=None) -> Intent`；输出 `scope_candidate{sheet, area, result?}`、`acceptance_candidates[]`、`questions[]`；空表给 `A1:H200` 候选；`questions` 至多 1 条；空/超长（>2000 字）拒绝；不读磁盘、不调模型。
- 涉及文件：新增 `apps/desktop/src/followme_local/task_intent.py`。
- 依赖：2.1、3.1、3.2。
- 验收：`[离线] python -m pytest tests/test_workbook_scope.py -q -k intent`，用例 `test_intent_from_single_sentence`、`test_intent_blank_sheet_candidate_from_a1`、`test_intent_rejects_empty_and_overlong`、`test_intent_returns_at_most_one_question`。
- 条件：可独立完成。

### 3.4 服务层新增 INTENT/PROPOSE_V2 与状态字段
- [ ] 目标：`LocalTaskService` 新增 `intent(goal)`（状态 `NO_TASK→DRAFT`）、`propose_v2(**fields)`（`DRAFT→AWAITING_CONFIRMATION`）；`state()` 只增不改，增加 `channels{interface,frame}`、`scope{workbook,sheet,sheet_follow}`、`intent`；`screen_active` 保持 `False` 且画面通道固定 `UNSUPPORTED`。
- 涉及文件：修改 `apps/desktop/src/followme_local/service.py`。
- 依赖：3.1–3.3。
- 验收：`[离线] python -m pytest tests/test_workbook_scope.py -q -k "service_intent"`，用例 `test_service_intent_creates_draft_state`、`test_state_channels_are_independent`、`test_screen_channel_is_unsupported_not_active`。
- 条件：可独立完成。

### 3.5 连接器支持工作簿绑定与当前表跟随
- [ ] 目标：`LocalExcelConnector` 新增 `bind_workbook(path)`（返回 `workbook_key/opened_instance/active_sheet`，未打开抛 `WORKBOOK_NOT_OPEN`）、`active_sheet()`、`active_workbook_key()`；`read_cell` 保持既有返回结构并校验 `ref.sheet == active_sheet`。
- 涉及文件：修改 `apps/desktop/tools/local_excel_connector.py`。
- 依赖：3.1。
- 验收：`[真Excel] 手工执行`：打开两个工作簿，`bind_workbook` 后切换工作表可读、切到另一工作簿返回不匹配；本轮脚本见 8.2。`[离线]` 以 duck-type 替身验证调用顺序（`tests/test_workbook_scope.py::test_connector_binds_once_and_reads_active_sheet`）。
- 条件：连接器改动可独立完成；真实 COM 行为需真实 Excel。

### 3.6 确认与读取按工作簿/当前表执行
- [ ] 目标：`confirm(token)` 增加工作簿级安装：保存 `_scope`（`workbook_key/opened_instance/current_sheet`），`permission.excel_interface=True` 的语义不变；`read(addresses)` 用 `_scope.current_sheet` 重建 `CellRef`，并在读取前后校验活动簿/活动表；表变化时用新表重建关注地址，不得沿用旧表快照。
- 涉及文件：修改 `apps/desktop/src/followme_local/service.py`。
- 依赖：3.1、3.2、3.5。
- 验收：`[离线] python -m pytest tests/test_workbook_scope.py -q -k "read_follow"`，用例 `test_s14_same_workbook_sheet_switch_continues`、`test_read_rebuilds_cells_on_new_sheet`、`test_read_rejects_sheet_mismatch`。
- 条件：可独立完成（用替身 reader）；真实 Excel 需 8.2。

### 3.7 换簿进入 UNBOUND 并清空可操作结果
- [ ] 目标：读取/观察前检测当前活动簿与 `_scope.workbook_key` 不一致时进入 `UNBOUND`；清空 `_snapshots/_analysis/_pending_recheck` 与草稿，保留任务地图目标文本；返回 `OBSERVE_BOOK_CHANGED`，要求重新确认；撤销后切回原簿不得自动恢复。
- 涉及文件：修改 `apps/desktop/src/followme_local/service.py`。
- 依赖：3.6。
- 验收：`[离线] python -m pytest tests/test_workbook_scope.py -q -k "unbound or s17"`，用例 `test_s15_workbook_change_enters_unbound_and_clears_evidence`、`test_unbound_keeps_goal_text`、`test_s17_pause_resume_revoke_no_auto_resume`、`test_revoke_does_not_auto_restore_on_return`。
- 条件：可独立完成。

### 3.8 离开/返回观察门禁
- [ ] 目标：新增 `observation_gate()` 结果 `OK/LEFT_APP/SHEET_CHANGED/BOOK_CHANGED`；`LEFT_APP` 时不发布新 collection、不累加受阻 `dwell`、不进入 `PAUSED`；返回后自动恢复采集；状态输出 `observation_gate`。
- 涉及文件：修改 `apps/desktop/tools/local_excel_connector.py`、`apps/desktop/src/followme_local/service.py`。
- 依赖：3.5、3.6。
- 验收：`[离线] python -m pytest tests/test_workbook_scope.py -q -k "left_app"`，用例 `test_s16_left_app_blocks_publish_and_dwell`、`test_s16_return_resumes_collection`、`test_gate_does_not_change_permission_state`。
- 条件：可独立完成（替身注入前台/HWND 状态）；真实切窗竞态见 8.5 受限项。

### 3.9 空白表可开始
- [ ] 目标：空工作簿（无数据、无公式、无结果格）在 `INTENT → PROPOSE_V2 → CONFIRM` 后进入 `ACTIVE`；读取允许 `cell_type=blank`；不得因空白拒绝；结果位置允许为空。
- 涉及文件：修改 `apps/desktop/src/followme_local/task_intent.py`、`apps/desktop/src/followme_local/scope.py`、`apps/desktop/src/followme_local/service.py`。
- 依赖：3.3、3.4、3.6。
- 验收：`[离线] python -m pytest tests/test_workbook_scope.py -q -k blank`，用例 `test_s20_blank_workbook_starts`、`test_s20_blank_read_does_not_raise`、`test_s20_no_required_technical_fields`。
- 条件：可独立完成。

### 3.10 扩展测试替身，保持既有 E13–E18 套件兼容
- [ ] 目标：在 `FakeCells` 增加 `bind_workbook/active_sheet/active_workbook_key/observation_gate` 的最小行为（默认单簿单表、gate=OK）；不改变既有 `read_cell` 返回值；`LocalTaskService` 对缺少上述方法的替身不得静默伪造成功。
- 涉及文件：修改 `apps/desktop/tests/test_local_authority.py`。
- 依赖：3.5–3.9。
- 验收：`[离线] python -m pytest tests/test_local_authority.py tests/test_local_setup_gui.py -q` 保持通过；`python -m pytest tests/test_workbook_scope.py -q` 通过。
- 条件：可独立完成。

## 4. 批次 B2：持续观察与自动分析调度

批次出口：连续变化经 800ms 去抖仅发 1 次分析；单在途、队列上限 2、合并最新；额度 20/会话且可见；失败降级不重试；迟到结果丢弃；`OBSERVE` 不计额度；真实模型请求为 0（全部用脚本替身）。

### 4.1 新增分析调度器
- [ ] 目标：新增 `AnalysisScheduler(send, *, clock, debounce_ms=800, queue_limit=2, session_limit=20)`；状态机 `IDLE/DEBOUNCING/IN_FLIGHT/STALE/DEGRADED/BLOCKED`；提供 `note_change(fingerprint, token)`、`tick()`、`complete(token, result, error)`、`state() -> {phase, used, limit, degraded_reason, queued, inflight, last_stale}`、`new_session()`、`reset_degraded()`；失败不自动重试、不切模型。
- 涉及文件：新增 `apps/desktop/src/followme_local/analysis_scheduler.py`。
- 依赖：2.4。
- 验收：`[离线] python -m pytest tests/test_analysis_scheduler.py -q -k "debounce or queue"`，用例 `test_s18_ten_rapid_changes_produce_one_request`、`test_debounce_resets_on_new_change`、`test_queue_limit_two_keeps_latest`。
- 条件：可独立完成（时钟与 send 可注入）。

### 4.2 服务层新增 OBSERVE
- [ ] 目标：`observe(mode="auto"|"after_guide"|"after_fix", addresses=None)` 复用 `read` 的 `issue_request/execute_read` 门禁；关注集合 = 结果格 + 当前疑点格 + 指导目标格 + 用户范围（≤200）；返回 `collection/task_revision/permission_version/workbook/sheet/snapshots/changed{fingerprint,addresses}/gate`；`gate != OK` 不发布新 collection、不写证据日志。
- 涉及文件：修改 `apps/desktop/src/followme_local/service.py`。
- 依赖：3.6–3.9、4.1。
- 验收：`[离线] python -m pytest tests/test_workbook_scope.py -q -k "observe"`，`test_observe_uses_same_gate_as_read`、`test_observe_gate_error_does_not_publish`；把 3.6 的 `test_s14_same_workbook_sheet_switch_continues` 增加 `OBSERVE` 断言（测试名保留）；`tests/test_analysis_scheduler.py::test_observe_not_counted_in_quota`。
- 条件：可独立完成。

### 4.3 服务层新增会话额度与降级原因
- [ ] 目标：`state()` 增 `quota{used,limit}` 与 `degraded_reason`；`analyze()` 在调用模型前检查额度；仅在 `request_sent` 为 `True/UNKNOWN` 时 `used+1`；达到上限抛 `QUOTA_EXCEEDED` 且不发请求；`confirm` 新任务重置额度；`SET_CLOUD(False)` 不得清零已用额度。
- 涉及文件：修改 `apps/desktop/src/followme_local/service.py`。
- 依赖：4.2。
- 验收：`[离线] python -m pytest tests/test_analysis_scheduler.py -q -k quota`，用例 `test_s18_quota_21st_request_degrades`、`test_quota_counts_only_sent_requests`、`test_quota_resets_on_new_task`、`test_backend_failure_degrades_without_retry`。
- 条件：可独立完成。

### 4.4 迟到结果判定
- [ ] 目标：调度器保存请求版本令牌；返回时比对 `(task_id, task_revision, permission_version, collection, workbook_key, sheet)`；不匹配进入 `STALE`，结果不写任务地图、不出卡片；`service.analyze` 既有 `OBSERVATION_CHANGED/PERMISSION_CHANGED` 保持。
- 涉及文件：修改 `apps/desktop/src/followme_local/analysis_scheduler.py`、`apps/desktop/src/followme_local/service.py`。
- 依赖：4.1–4.3。
- 验收：`[离线] python -m pytest tests/test_analysis_scheduler.py -q -k stale`，用例 `test_s19_late_result_after_sheet_change_is_stale`、`test_s19_late_result_after_pause_is_stale`、`test_stale_does_not_change_task_map`。
- 条件：可独立完成。

### 4.5 Worker 分发表扩展
- [ ] 目标：`dispatch` 新增精确 shapes：`INTENT{goal}`、`PROPOSE_V2{intent_id,workbook,sheet,area,result,requirements,expected,persist}`、`OBSERVE{mode,addresses}`；未知字段拒绝；`OBSERVE` 复用 `READ` 的 shared request context 裁剪，避免重复 200 格信封。
- 涉及文件：修改 `apps/desktop/tools/local_authority_worker.py`。
- 依赖：3.4、4.2。
- 验收：`[离线] python -m pytest tests/test_local_wire.py -q`，新增用例 `test_e19_new_ops_reject_unknown_fields`、`test_observe_payload_uses_shared_request_context`。
- 条件：可独立完成。

### 4.6 UI 接入调度器（最小接线）
- [ ] 目标：`TaskSetupWindow` 创建 `AnalysisScheduler`；用 `QTimer` 触发 `OBSERVE`（门禁 500ms、去抖由调度器）；所有 `ANALYZE` 路径统一经调度器，禁止 UI 直接并发发 `ANALYZE`；顶部状态显示 `额度 used/limit` 与降级原因；暂停/撤销/关闭时停止 tick。
- 涉及文件：修改 `apps/desktop/src/followme_ui/local_setup.py`。
- 依赖：4.1–4.5。
- 验收：`[离线] python -m pytest tests/test_local_setup_gui.py -q -k "scheduler or quota"`，用例 `test_ui_never_sends_analyze_outside_scheduler`、`test_quota_visible_in_status`、`test_pause_stops_observe_tick`；本批先断言状态文本，B6 重构后把 `test_quota_visible_in_status` 改为断言额度 chip，测试名保留。
- 条件：可独立完成。

### 4.7 错误卡新增观察/额度类别
- [ ] 目标：`error_cards` 新增 `OBSERVE_LEFT_APP`、`OBSERVE_BOOK_CHANGED`、`QUOTA_EXCEEDED` 的标题/动作/外发事实；`QUOTA_EXCEEDED` 必须 `request_sent=False`；不得把额度提示写成模型失败。
- 涉及文件：修改 `apps/desktop/src/followme_ui/error_cards.py`。
- 依赖：4.3。
- 验收：`[离线] python -m pytest tests/test_error_card_states.py tests/test_error_cards.py -q`，新增用例 `test_e19_observe_codes_are_local_only`、`test_quota_card_is_not_model_failure`。
- 条件：可独立完成。

### 4.8 必要澄清只问一个
- [ ] 目标：`INTENT.questions` 至多 1 条；`ANALYZE` 返回 `needs_clarification=True` 时仅保留 1 个问题，不连续追问；不先发问卷。
- 涉及文件：修改 `apps/desktop/src/followme_local/task_intent.py`、`apps/desktop/src/followme_local/service.py`、`apps/desktop/src/followme_ui/local_setup.py`。
- 依赖：3.3、4.6。
- 验收：`[离线] python -m pytest tests/test_workbook_scope.py -q -k clarification`，用例 `test_s21_at_most_one_question`、`test_clarification_does_not_chain`。
- 条件：可独立完成。

## 5. 批次 B3：任务地图更新、介入评估与提示

批次出口：正常推进 0 打扰；仅停顿不判受阻；不同正确路线不报错；受阻组合恰好 1 条方向提示；重要错误需结构化证据；拒绝后同键不再重复；同一时刻只有一个主提醒；偏好真实生效；反馈更新任务地图并失效旧结果。

### 5.1 实现任务地图增量更新
- [ ] 目标：`TaskMap.apply_evidence(refs)` 只接受同版本证据，更新 `progress/evidence/issues/uncertainties/revision` 并返回 `changed_addresses/progress_delta`；`apply_feedback(kind,text)` 支持 `clarify/correct/reject/accept`；`correct/clarify` 递增 `revision`；无证据不得写“已完成”。
- 涉及文件：修改 `apps/desktop/src/followme_local/task_map.py`。
- 依赖：2.1、2.4。
- 验收：`[离线] python -m pytest tests/test_task_map.py -q -k apply`，用例 `test_apply_evidence_is_version_bound`、`test_feedback_increments_revision`、`test_no_evidence_never_marks_done`、`test_inferred_progress_is_marked`。
- 条件：可独立完成。

### 5.2 新增介入评估器与单提醒槽
- [ ] 目标：新增 `InterventionSignal`、`evaluate_intervention(signal) -> ReminderDecision`、`ReminderQueue`；`QUIET` 规则：`still_authorized_foreground=False` 或信号不足；`HINT` 需 ≥2 类信号（`no_progress_streak>=3` 且 `repeated_edit_count>=3` 或 `recent_negative_feedback`）；`dwell_ms` 只作权重；`ERROR` 仅当调用方传入已核对事实；`CLARIFY` 仅在影响判断且至多 1 条；`dedupe_key = sha256(address|issue_type|evidence_fingerprint)`；拒绝记录 `dismissed_at_version`；指导激活时同因错误合并，不双弹。
- 涉及文件：新增 `apps/desktop/src/followme_local/intervention.py`。
- 依赖：5.1。
- 验收：`[离线] python -m pytest tests/test_intervention.py -q`，用例 `test_s01_normal_progress_is_quiet`、`test_s02_dwell_alone_is_quiet`、`test_s04_blocked_requires_two_signals`、`test_s04_repeated_invalid_edit_with_negative_feedback_emits_one_hint`、`test_s05_error_requires_structured_evidence`、`test_s06_suspected_issue_is_not_error`、`test_s07_dismissed_key_not_repeated_until_new_version`、`test_s08_guide_error_merges_into_single_reminder`。
- 条件：可独立完成。

### 5.3 扩展偏好：熟悉度与主动帮助
- [ ] 目标：`local_preferences` 支持 `{"help_level"}` 兼容读取，并新增可选 `help_intensity`（quiet/moderate/active）与 `familiarity`（novice/basic/comfortable/advanced/expert）；严格键校验、读取失败回落 `moderate`、写入临时文件+`os.replace`；`help_intensity=quiet` 时 `HINT` 阈值 +1 类信号，`ERROR` 不受影响。
- 涉及文件：修改 `apps/desktop/src/followme_ui/local_preferences.py`、`apps/desktop/src/followme_local/intervention.py`。
- 依赖：5.2。
- 验收：`[离线] python -m pytest tests/test_intervention.py -q -k preference`，用例 `test_preference_quiet_keeps_error_but_raises_hint_threshold`、`test_preferences_legacy_help_level_still_loads`、`test_preferences_reject_unknown_keys`。
- 条件：可独立完成。

### 5.4 服务层新增 HINT 与 FEEDBACK
- [ ] 目标：`hint()` 从任务地图与最新证据生成 1 句方向（不调模型、不产生步骤、不改权限），证据不足返回 `NO_DIRECTION` 并说明“需先完成/确认 X”；`feedback(kind,text,reminder_id,issue_key)` 更新任务地图并返回 `{task_map_revision, invalidated:[reminders,steps,locate,chat_draft]}`。
- 涉及文件：修改 `apps/desktop/src/followme_local/service.py`。
- 依赖：5.1、5.2。
- 验收：`[离线] python -m pytest tests/test_intervention.py -q -k "hint or feedback"`，用例 `test_s09_hint_returns_direction_without_steps`、`test_hint_does_not_call_model`、`test_s28_feedback_updates_map_and_invalidates`。
- 条件：可独立完成。

### 5.5 服务层接入介入评估与状态输出
- [ ] 目标：每次成功 `OBSERVE` 后调用 `evaluate_intervention`，把结果写入单槽位；`state()` 增 `task_progress{state,done,pending,needs_review}`、`reminder{...}`、`session{quota,degraded_reason}`；`PAUSE/REVOKE/SET_CLOUD(False)/换簿` 时清空提醒。
- 涉及文件：修改 `apps/desktop/src/followme_local/service.py`。
- 依赖：5.2、5.4、4.2。
- 验收：`[离线] python -m pytest tests/test_intervention.py -q -k state`，用例 `test_state_exposes_task_progress_and_reminder`、`test_permission_change_clears_reminder`、`test_pause_does_not_emit_hint`。
- 条件：可独立完成。

### 5.6 Worker 分发表扩展
- [ ] 目标：新增 `HINT{}`、`FEEDBACK{kind,text,reminder_id,issue_key}` 精确 shapes；`HINT` 与 `FEEDBACK` 的 `request_sent` 固定为 `False`。
- 涉及文件：修改 `apps/desktop/tools/local_authority_worker.py`。
- 依赖：5.4。
- 验收：`[离线] python -m pytest tests/test_local_wire.py -q -k "hint or feedback"`，用例 `test_hint_shape_is_exact`、`test_feedback_requires_kind`。
- 条件：可独立完成。

### 5.7 主窗/浮窗显示唯一主提醒
- [ ] 目标：`_done` 把 `reminder` 渲染为唯一主卡（方向提示一句/错误卡/澄清问题）；指导激活时抑制同因错误卡；拒绝按钮调用 `FEEDBACK(reject)` 并去重；`floating_view()` 增 `primary_reminder{kind,text,evidence_strength,actions}` 与 `guide_active`。
- 涉及文件：修改 `apps/desktop/src/followme_ui/local_setup.py`。
- 依赖：5.5。
- 验收：`[Qt] python -m pytest tests/test_local_setup_gui.py -q -k reminder`，用例 `test_s08_single_primary_reminder_in_window`、`test_reject_removes_card_and_keeps_state`、`test_floating_view_exposes_primary_reminder`。
- 条件：可独立完成（需桌面 Qt 会话）。

## 6. 批次 B4：动态局部指导

批次出口：提示与指导分离；指导直接进入一个小目标；`done_when` 自动推进并跳过已完成；小目标完成自动撤层；结束指导立即撤层但保留任务/权限/错误监测；单元格不可定位明确降级；功能区/菜单/对话框明确 `unsupported`。

### 6.1 实现指导会话推进
- [ ] 目标：`GuidanceSession.start(small_goal, steps, version)`、`advance(refs) -> GuidanceView`、`end(reason)`、`invalidate(version)`；`done_when` 谓词支持 `value_changed/formula_contains/not_error/selection_reached/cell_nonblank`；步骤命中即 `completed`；后续步骤提前命中则前面未命中步骤标记 `skipped`；全部完成后 `state=ENDED_COMPLETED`；`GUIDE_END(user)` → `ENDED_USER`；版本/权限/对象变化 → `INVALIDATED`。
- 涉及文件：修改 `apps/desktop/src/followme_local/guidance.py`。
- 依赖：2.3、5.1。
- 验收：`[离线] python -m pytest tests/test_guidance.py -q -k "advance or skip or end"`，用例 `test_s10_auto_advance_on_done_when`、`test_s03_different_correct_path_skips_completed_step`、`test_s10_small_goal_completion_ends_session`、`test_s11_end_guide_keeps_task_and_authorization`、`test_version_change_invalidates_session`。
- 条件：可独立完成。

### 6.2 服务层新增 GUIDE_START/GUIDE_STEP/GUIDE_END 与本地步骤派生
- [ ] 目标：`guide_start(small_goal=None, evidence_ids=None, source="user")`；步骤优先取最近 `Advice.steps`（≤8），不可用时由 `local_steps(task_map, evidence)` 派生 1–3 步（结果格、可核验验收项）；`observe` 成功后自动 `advance`；`guide_end(reason)` 幂等，只改 `guidance`。
- 涉及文件：修改 `apps/desktop/src/followme_local/service.py`。
- 依赖：6.1、4.2、5.5。
- 验收：`[离线] python -m pytest tests/test_guidance.py -q -k service`，用例 `test_s09_guide_start_enters_single_small_goal`、`test_guide_start_without_model_derives_local_steps`、`test_guide_end_is_idempotent`、`test_guide_end_does_not_touch_authorization`。
- 条件：可独立完成。

### 6.3 实现定位目标探测（单元格优先）
- [ ] 目标：`TargetProvider(connector).locate(target, snapshot_id=None)`；`cell` 复用 `connector.locate_cell`，无当前证据返回 `locatable=False, reason=stale_evidence`；`ribbon/menu/dialog` 由**运行时探测**（UIAutomation COM / Ribbon CommandBars / 窗口树）确定，首批覆盖建表/数字格式/筛选相关按钮与对话框；仅当本次无法可靠确认时 `locatable=False, reason=<具体原因>`；`capabilities()` 反映运行时探测结果（可用 True、不可用才 False），**不得固定 False**；禁止返回猜测坐标。
- 涉及文件：修改 `apps/desktop/src/followme_ui/ui_targets.py`。
- 依赖：2.2、3.5。
- 验收：`[离线] python -m pytest tests/test_ui_targets.py -q`，用例 `test_s12_cell_unlocatable_has_reason`、`test_s13_ribbon_menu_dialog_runtime_probe`、`test_provider_never_returns_guessed_rect`、`test_capabilities_reflect_runtime_probe`。
- 条件：可独立完成（替身 connector）；真实 UIA/Ribbon 探测为受限项，见 8.5。

### 6.4 连接器与服务新增 LOCATE_TARGET
- [ ] 目标：`connector.locate_target(target, snapshot_id)` 支持 `kind=cell`；`ribbon/menu/dialog` 走运行时探测，成功返回几何、失败返回具体 `reason`（`unavailable/not_foreground/offscreen`），**不得设计上固定 `unsupported`**；`service.locate_target(target)` 校验观察许可与证据版本，返回 `{locatable,kind,geometry?,reason?,fallback_text}`；`STALE_EVIDENCE/UNKNOWN_TARGET` 明确错误码。
- 涉及文件：修改 `apps/desktop/tools/local_excel_connector.py`、`apps/desktop/src/followme_local/service.py`。
- 依赖：6.3、3.5。
- 验收：`[离线] python -m pytest tests/test_ui_targets.py -q -k service`，用例 `test_locate_target_cell_uses_current_evidence`、`test_locate_target_rejects_stale_evidence`、`test_locate_target_ribbon_runtime_probe`。
- 条件：可独立完成（替身）；真实几何需真实 Excel。

### 6.5 视觉层消费定位结果并拒绝降级目标
- [ ] 目标：`visual_guide` 新增 `start_target(UiTarget)`，仅在 `kind=cell and locatable and geometry.visible` 时绘制；其他情况 `stop()` 并给出降级文案；保留旧 `start(label,address)` 兼容既有测试；定位失效 2s 内撤下（沿用 250ms 刷新）。
- 涉及文件：修改 `apps/desktop/src/followme_ui/visual_guide.py`。
- 依赖：6.3。
- 验收：`[Qt] python -m pytest tests/test_visual_guide.py -q`，新增用例 `test_start_target_refuses_unsupported_kind`、`test_start_target_requires_visible_geometry`、`test_existing_start_signature_still_works`。
- 条件：可独立完成（需桌面 Qt 会话）；真实视觉可见性待 8.5。

### 6.6 Worker 分发表扩展
- [ ] 目标：新增 `GUIDE_START{small_goal,evidence_ids,source}`、`GUIDE_STEP{skip_step_id}`、`GUIDE_END{reason}`、`LOCATE_TARGET{target}` 精确 shapes；未知字段拒绝。
- 涉及文件：修改 `apps/desktop/tools/local_authority_worker.py`。
- 依赖：6.2、6.4。
- 验收：`[离线] python -m pytest tests/test_local_wire.py -q -k guide`，用例 `test_guide_ops_shapes_are_exact`、`test_locate_target_requires_kind`。
- 条件：可独立完成。

### 6.7 UI 接入提示/指导分离与结束指导常驻
- [ ] 目标：`hint` 按钮只发 `HINT`（不展开步骤）；`guide` 按钮直接发 `GUIDE_START`（不再二次询问）；展开壳把 `结束指导` 移出滚动体、指导中固定可见；指导完成回安静态；`_stop_visual` 改为发 `GUIDE_END(user)`，不再只 `guide.stop()`。
- 涉及文件：修改 `apps/desktop/src/followme_ui/local_setup.py`、`apps/desktop/src/followme_ui/local_floating.py`。
- 依赖：6.2、6.5。
- 验收：`[Qt] python -m pytest tests/test_local_floating.py tests/test_local_setup_gui.py -q -k guide`，用例 `test_s09_hint_and_guide_use_different_ops`、`test_end_guide_button_visible_while_guiding`、`test_s11_end_guide_hides_overlay_but_keeps_permissions`。
- 条件：可独立完成（需桌面 Qt 会话）。

## 7. 批次 B5：核验、完成、归档与恢复

批次出口：`issue_key` 级三态核验；保存/关窗/EMPTY/结束指导单独出现最多到 `PENDING_CONFIRM`；证据充分才 `COMPLETED` 并归档；历史为空返回空数组；恢复不恢复权限与指导；历史写入失败保留当前任务。

### 7.1 引入 issue_key 与三态核验
- [ ] 目标：`IssueRecord.issue_key` 由 `地址+类型+理由指纹` 生成，`matches(issue)` 稳定；`service.recheck(issue_keys)` 基于最新观测与最新分析输出 `RESOLVED/STILL_PRESENT/EVIDENCE_INSUFFICIENT`；`EMPTY/NOT_PROVIDED/位置未读/版本变化` 一律第三态；保留既有地址级 `_compare_recheck` 供 E17 测试。
- 涉及文件：修改 `apps/desktop/src/followme_local/task_map.py`、`apps/desktop/src/followme_local/service.py`。
- 依赖：5.1、5.5。
- 验收：`[离线] python -m pytest tests/test_completion.py -q -k recheck`，用例 `test_s22_recheck_resolved_when_key_not_matched`、`test_s22_empty_maps_to_evidence_insufficient`、`test_s22_not_reread_is_insufficient`、`test_e17_address_level_recheck_still_passes`。
- 条件：可独立完成。

### 7.2 新增完成判定器
- [ ] 目标：`evaluate_completion(task_map, latest_evidence, closing=None, user_confirmed=False) -> CompletionVerdict`；`COMPLETED` 需“可核验验收全部满足 + 实际结果证据存在”；任一收尾信号单独出现最高 `PENDING_CONFIRM`；`unverifiable` 显式列出且不得升级；目标未达成且用户结束工作 → `PAUSED`；否则 `IN_PROGRESS`。
- 涉及文件：新增 `apps/desktop/src/followme_local/completion.py`。
- 依赖：7.1、5.1。
- 验收：`[离线] python -m pytest tests/test_completion.py -q -k completion`，用例 `test_s23_saved_alone_is_pending_confirm`、`test_s23_closed_alone_is_pending_confirm`、`test_s23_empty_alone_is_pending_confirm`、`test_s23_guide_ended_alone_is_pending_confirm`、`test_s23_goal_acceptance_result_completes`、`test_s23_unverifiable_stays_pending`、`test_s23_user_ends_without_goal_is_paused`。
- 条件：可独立完成。

### 7.3 新增历史存储
- [ ] 目标：新增 `TaskHistoryStore(root)`：`archive(record)` 原子写（临时文件 + `os.replace`）、`list()`、`load(record_id)`、`resume_context(record)`；字段白名单固定为 `record_id/goal/requirements/progress_state/issues_summary/source/recovery/created_at/updated_at`；拒绝写入单元格值、原始模型响应、屏幕录像、Key、请求头；目录不可写/记录损坏返回明确错误码。
- 涉及文件：新增 `apps/desktop/src/followme_local/history.py`。
- 依赖：2.1、7.2。
- 验收：`[离线] python -m pytest tests/test_history_resume.py -q -k store`，用例 `test_archive_atomic_write_and_minimal_fields`、`test_archive_excludes_values_and_raw_model_response`、`test_history_write_failure_is_explicit`、`test_corrupt_record_is_invalid_not_fake`。
- 条件：可独立完成（`tmp_path`）。

### 7.4 服务层新增 EVALUATE/ARCHIVE/HISTORY/RESUME
- [ ] 目标：`evaluate(closing=None)` 只改任务进度字段；`archive()` 在 `COMPLETED` 或 `PENDING_CONFIRM` 且用户显式要求时写记录，返回 `record_id/path/archived_at`；`history()` 空则空数组；`resume(record_id)` 以记录为起点 `revision+1`，返回 `needs_authorization=True`、`guidance=NONE`，清空 `_accepted/_snapshots/_analysis/_scope`，不恢复权限与指导；恢复后必须重新 `INTENT/PROPOSE_V2/CONFIRM` 再 `OBSERVE`。
- 涉及文件：修改 `apps/desktop/src/followme_local/service.py`。
- 依赖：7.1–7.3。
- 验收：`[离线] python -m pytest tests/test_history_resume.py -q`，用例 `test_s24_archive_requires_sufficient_evidence`、`test_s24_resume_does_not_restore_authorization_or_guidance`、`test_s24_resume_reobserves_current_file`、`test_s29_empty_history_is_empty_list`、`test_archive_never_writes_raw_response`。
- 条件：可独立完成。

### 7.5 Worker 分发表扩展
- [ ] 目标：新增 `RECHECK{issue_keys}`、`EVALUATE{closing}`、`ARCHIVE{}`、`HISTORY{}`、`RESUME{record_id}` 精确 shapes；`RECHECK/EVALUATE/HISTORY` 的 `request_sent=False`；`RESUME` 不得自动建权限。
- 涉及文件：修改 `apps/desktop/tools/local_authority_worker.py`。
- 依赖：7.4。
- 验收：`[离线] python -m pytest tests/test_local_wire.py -q -k "recheck or history"`，用例 `test_e19_verify_ops_shapes_are_exact`、`test_resume_does_not_install_permission`。
- 条件：可独立完成。

### 7.6 错误卡新增历史类别
- [ ] 目标：`error_cards` 新增 `HISTORY_WRITE_FAILED`（本地失败、未外发、恢复：检查目录），并保证 `RECORD_INVALID/RECORD_NOT_FOUND` 有明确文案，不显示假历史。
- 涉及文件：修改 `apps/desktop/src/followme_ui/error_cards.py`。
- 依赖：7.3。
- 验收：`[离线] python -m pytest tests/test_error_cards.py -q -k history`，用例 `test_history_write_failed_is_local_only`、`test_missing_record_has_no_fake_entry`。
- 条件：可独立完成。

## 8. 批次 B6：主窗/浮窗接线与可达性

批次出口：主窗以目标与双许可为中心；技术字段降级到“高级（可选）”；当前页不显示 UUID/collection；历史空态真实；诊断独立；浮窗默认折叠安静、展开要素齐全、结束指导常驻；两窗共享同一 ViewModel；640×480 与 125% 下按钮可点；IME Enter 不误发。

### 8.1 新增 ViewModel 与门禁
- [ ] 目标：新增 `ViewModel{task, channels, quota, reminder, guidance, status, can_chat, enabled}`；由主窗生成，浮窗只读；提供 `can_hint/can_guide/can_end_guide/can_chat` 的统一门禁，禁止两窗各自复制状态。
- 涉及文件：新增 `apps/desktop/src/followme_ui/application/view_model.py`。
- 依赖：5.5、6.2、7.4。
- 验收：`[离线] python -m pytest tests/test_e19_ui.py -q -k "view_model"`，用例 `test_view_model_is_plain_data`、`test_view_model_gates_require_matching_versions`。
- 条件：可独立完成。

### 8.2 主窗生成 ViewModel 并驱动双窗
- [ ] 目标：`TaskSetupWindow` 统一生成 ViewModel；`presentation_changed` 同时刷新主窗与浮窗；`floating_view()` 改为读取 ViewModel（保留旧键兼容一个迭代）；浮窗按钮点击仍通过 owner 复核按钮可用性。
- 涉及文件：修改 `apps/desktop/src/followme_ui/local_setup.py`。
- 依赖：8.1。
- 验收：`[Qt] python -m pytest tests/test_e19_ui.py -q -k "s25"`，用例 `test_s25_two_windows_share_same_reminder_and_quota`、`test_s25_no_second_task_copy_in_floating`。
- 条件：可独立完成（需桌面 Qt 会话）。

### 8.3 重构主窗信息架构
- [ ] 目标：顶部固定条含 `观察/画面/云发送/额度` 四个独立 chip 与 `暂停/恢复/撤销观察/收起悬浮窗`；导航改为 `新建任务/当前工作/历史/高级诊断`；新建页两步（目标 → 确认工作簿 + 两个独立许可开关 + 高级折叠区）；当前页为目标卡/理解卡/证据卡/问题卡/操作条；历史页空态“还没有历史任务”；诊断对话框独立。
- 涉及文件：修改 `apps/desktop/src/followme_ui/e18_ui.py`、`apps/desktop/src/followme_ui/local_setup.py`。
- 依赖：8.2。
- 验收：`[Qt] python -m pytest tests/test_e19_ui.py tests/test_e18_real_ui.py -q`，用例 `test_new_page_requires_only_goal_before_workbook_confirmation`、`test_current_page_hides_uuids_and_collection`、`test_diagnostics_dialog_shows_versions_and_quota`、`test_history_empty_state_has_no_fake_records`、`test_top_bar_permission_chips_are_independent`、`test_top_bar_quota_chip_reflects_used_and_degraded`。
- 条件：可独立完成（需桌面 Qt 会话）。

### 8.4 重构浮窗为折叠壳/展开壳
- [ ] 目标：默认折叠壳 = `F` 标 + 任务短句（≤1 行）+ `接口●/云●` 两点 + `展开`，高度 44–56px，不显示操作按钮；展开壳 = 状态行、唯一主提醒槽、`提示/指导/自由输入` 常驻、指导中 `结束指导` 固定可见、当前小目标行、`打开主窗口/设置`；`WA_ShowWithoutActivating` 保持；折叠只改呈现；`closeEvent` 隐藏而非退出。
- 涉及文件：修改 `apps/desktop/src/followme_ui/local_floating.py`、`apps/desktop/src/followme_ui/local_setup.py`。
- 依赖：8.2、6.7。
- 验收：`[Qt] python -m pytest tests/test_local_floating.py tests/test_e19_ui.py -q -k floating`，用例 `test_floating_default_folded_is_quiet`、`test_floating_expanded_has_entries_and_channels`、`test_fold_does_not_change_permissions`、`test_end_guide_stays_visible_during_guide`。
- 条件：可独立完成（需桌面 Qt 会话）。

### 8.5 新增 IME 安全多行输入
- [ ] 目标：新增 `ImeSafeTextEdit`（`QTextEdit` 子类，preedit 存在时忽略 Enter；选词结束后的 Enter 才发送）；自由输入与目标输入使用该控件；`QLineEdit` 的既有保护保留。
- 涉及文件：修改 `apps/desktop/src/followme_ui/qt_input.py`、`apps/desktop/src/followme_ui/local_floating.py`、`apps/desktop/src/followme_ui/e18_ui.py`。
- 依赖：8.3、8.4。
- 验收：`[Qt] python -m pytest tests/test_e19_ui.py -q -k "s27"`，用例 `test_s27_ime_preedit_enter_does_not_send_in_textedit`、`test_s27_ime_commit_enter_sends_once`。
- 条件：可独立完成（需桌面 Qt 会话）。

### 8.6 可达性与缩放
- [ ] 目标：正文放入 `QScrollArea`，操作条固定在滚动区外；按钮 `setMinimumWidth(0)` + `Expanding`，固定高度可换行；640×480 与 125% 缩放下所有按钮完整可点；不得用截图断言替代控件可达性检查。
- 涉及文件：修改 `apps/desktop/src/followme_ui/e18_ui.py`、`apps/desktop/src/followme_ui/local_floating.py`、`apps/desktop/src/followme_ui/local_setup.py`。
- 依赖：8.3、8.4。
- 验收：`[Qt] python -m pytest tests/test_e19_ui.py -q -k "s26"`，用例 `test_s26_640x480_buttons_reachable`、`test_s26_125_percent_scrollable_without_clipping`、`test_s26_action_bar_not_in_scroll_area`。
- 条件：可独立完成（需桌面 Qt 会话）；真实 DPI 显示效果见 8.5 受限项。

### 8.7 不显示虚假状态
- [ ] 目标：画面通道显示“未启用（仅接口）”；无假授权绿点、假完成数、假保存成功、假历史；`screen_active` 不得因接口许可变为 true；空历史显示空态；模型失败页面不出现“已完成”。
- 涉及文件：修改 `apps/desktop/src/followme_ui/e18_ui.py`、`apps/desktop/src/followme_ui/local_floating.py`、`apps/desktop/src/followme_ui/local_setup.py`。
- 依赖：8.3、8.4。
- 验收：`[Qt] python -m pytest tests/test_e19_ui.py -q -k "s30"`，用例 `test_s30_no_fake_green_dot_or_completion`、`test_s30_frame_channel_shows_unsupported`、`test_s30_model_failure_never_shows_completed`。
- 条件：可独立完成（需桌面 Qt 会话）。

### 8.8 扩展 UI 测试替身与修订既有断言
- [ ] 目标：`tests/test_local_setup_gui.py::FakeClient` 映射新增全部 e19 op；`tests/test_e18_real_ui.py` 中“必须填工作表/范围/结果”的断言改为“高级（可选）”；`tests/test_local_floating.py` 中“初始 8 按钮可见”改为“折叠安静/展开要素齐全”；不得删除权限、失效、失败、`CLEANUP_UNCONFIRMED` 断言。
- 涉及文件：修改 `apps/desktop/tests/test_local_setup_gui.py`、`apps/desktop/tests/test_e18_real_ui.py`、`apps/desktop/tests/test_local_floating.py`。
- 依赖：8.1–8.7。
- 验收：`[Qt] python -m pytest tests/test_e18_real_ui.py tests/test_local_floating.py -q` 全部通过；`git diff --stat` 中不得出现被删除的权限/失败测试函数。
- 条件：可独立完成（需桌面 Qt 会话）。

## 9. 批次 B7：端到端验收、回归与受限报告

批次出口：三条产品路径（A/B/安静反例）离线通过；全量桌面套件通过；真实模型请求审计为 0；受限项与未验证边界逐条列明且保持未勾选；失败日志原样保留。

### 9.1 端到端路径 A：从零家庭开支明细表
- [ ] 目标：空白工作簿 + 一句“我要做一个家庭开支明细表” → `INTENT`（无技术字段）→ `PROPOSE_V2` → `CONFIRM`（只授观察）→ `ACTIVE` → 逐行录入表头/日期/金额（连续变化）→ 0 主动打扰 → 结果格求和 → `EVALUATE` 证据不足为 `PENDING_CONFIRM` → 补齐验收与结果证据后 `COMPLETED`。
- 涉及文件：新增 `apps/desktop/tests/test_e19_flows.py`。
- 依赖：3.9、4.2、5.2、7.2。
- 验收：`[离线] python -m pytest tests/test_e19_flows.py -q -k flow_a`，用例 `test_flow_a_from_blank_household_expense_sheet`、`test_flow_a_no_interruption_during_entry`、`test_flow_a_never_requires_technical_fields`。
- 条件：可独立完成（`FakeCells` 空白表 + `ModelFixture` 脚本模型；模型请求只在测试进程内）。

### 9.2 端到端路径 B：已有销售报表继续工作
- [ ] 目标：已有销售报表（含 B2:B5 与公式）→ 观察现有结果 → `TaskMap` 进度非空 → 用户用两种正确路线（先插入行再求和 / 直接改结果格）都判达标且不报错 → 反馈“标题稍后改、先求和”后更新理解 → 保存信号 + 目标/验收/结果齐备 → `COMPLETED` 并归档。
- 涉及文件：修改 `apps/desktop/tests/test_e19_flows.py`。
- 依赖：5.1、6.1、7.2、7.4。
- 验收：`[离线] python -m pytest tests/test_e19_flows.py -q -k flow_b`，用例 `test_flow_b_existing_sales_report_continues`、`test_flow_b_two_correct_routes_both_accepted`、`test_flow_b_feedback_updates_understanding`、`test_flow_b_archives_only_when_sufficient`。
- 条件：可独立完成（脚本模型替身）。

### 9.3 “应安静”反例
- [ ] 目标：显式验证两类不打扰路径：①用户采用不同但正确路线，系统不改道、不报错；②仅停顿时长增加，系统不判受阻、不出卡；并验证“无进展 + 反复无效 + 负反馈”组合才出 1 条提示。
- 涉及文件：修改 `apps/desktop/tests/test_e19_flows.py`、`apps/desktop/tests/test_intervention.py`。
- 依赖：5.2、6.1。
- 验收：`[离线] python -m pytest tests/test_e19_flows.py tests/test_intervention.py -q -k "quiet or s02 or s03"`，用例 `test_quiet_paths_do_not_interrupt`、`test_s02_dwell_alone_is_quiet`、`test_s03_different_correct_route`。
- 条件：可独立完成。

### 9.4 新增合成表零模型 Excel 检查脚本
- [ ] 目标：新增 `tools/check_e19_live.py --workbook <副本路径> --evidence-root <临时目录>`；对副本执行：空白表开始、同簿换表、换簿拒绝、离开/返回、公式错误、`EVALUATE`、`ARCHIVE/HISTORY/RESUME`；模型固定 `DisconnectedModel`；输出 JSON 摘要到 `evidence/e19/`；不得保存私人工作簿、不得写回原文件。
- 涉及文件：新增 `apps/desktop/tools/check_e19_live.py`。
- 依赖：3.10、4.2、7.5（脚本只走服务层，不依赖 UI 重构）。
- 验收：`[真Excel] 手工执行`：`python tools/check_e19_live.py --workbook <临时副本.xlsx> --evidence-root <临时目录>`，逐项核对 JSON 结果；本轮未执行则保持未勾选。
- 条件：需真实 Excel 与桌面会话；脚本可独立编写。

### 9.5 全量离线回归与失败保留
- [ ] 目标：运行 `python -m pytest tests -q`；收集失败；把原始输出保存到 `apps/desktop/evidence/e19/pytest-<时间戳>.log`；不得删除或改写失败日志；修复后重生成本文件，不覆盖历史日志。
- 涉及文件：无代码新增；产出 `apps/desktop/evidence/e19/` 日志。
- 依赖：9.1–9.4。
- 验收：`[离线] python -m pytest tests -q`；失败项在任务清单中记录文件名+用例名+错误首行。
- 条件：可独立完成（需桌面 Qt 会话）。

### 9.6 真实模型请求审计
- [ ] 目标：核对本轮所有运行记录中不存在 `analysis_source=MODEL_SERVICE` 且 `verified_call=true` 的真实请求；核对未读取/未输出 Key、`server.env`、请求头；若发现真实请求，记为失败并停止后续真实调用。
- 涉及文件：无代码新增；检查 `apps/desktop/evidence/` 与测试输出。
- 依赖：9.5。
- 验收：`[离线] rg -n "MODEL_SERVICE|verified_call" apps/desktop/evidence/e19` 的结果逐条解释；真实请求计数必须为 0，否则本任务失败。
- 条件：可独立完成。

### 9.7 受限项与未验证边界登记（保持未勾选）
- [ ] 目标：逐条登记以下边界，禁止写成已完成：
  - `[真模型:本轮0]` 真实 MaaS 输出质量、结构化合规、限流/额度、真实超时；本轮 0 请求。
  - `[受限]` 画面通道采集与视觉模型：首版 `channel_frame=UNSUPPORTED`，接口不得冒充画面。
  - `[真Excel/受限]` 功能区/菜单/对话框真实定位：已实现运行时 UIAutomation/Ribbon 探测路径；首批可验证目标若在本机真实 Excel 无法可靠确认，则运行时降级并如实记录具体原因（不写死 `unsupported`、不设计永久排除、不画猜测框）。
  - `[受限]` Excel COM 事件推送：本轮用有界轮询；离开/返回存在窗口切换竞态，未做长时验证。
  - `[受限]` 保存/关窗自动检测：无 COM 事件来源，`EVALUATE.closing` 只能由 UI/测试显式传入。
  - `[真Excel]` 125% DPI、双屏、不同 Excel 版本、受保护视图、合并单元格、冻结窗格：需真实 Excel 手工验证。
  - `[受限]` `OBSERVE` 轮询的真实 CPU/COM 占用、200 格以上范围、60s 超时外行为：未测。
  - `[受限]` 独立外审/换机复测：本清单不宣称整体 MVP 完成，不替代独立验证。
- 涉及文件：本文件（tasks.md）第 9.7 节。
- 依赖：9.5、9.6。
- 验收：`[离线]` 人工核对上述条目均无勾选、无“已实现/已通过”表述。
- 条件：可独立完成。

## 10. S1–S30 场景测试清单核对

| 场景 | 测试文件 | 用例名前缀 |
|---|---|---|
| S1 正常推进安静 | `tests/test_intervention.py` | `test_s01_` |
| S2 仅停顿 | `tests/test_intervention.py` | `test_s02_` |
| S3 不同正确路线 | `tests/test_guidance.py`、`tests/test_e19_flows.py` | `test_s03_` |
| S4 受阻组合 | `tests/test_intervention.py` | `test_s04_` |
| S5 重要错误 | `tests/test_intervention.py` | `test_s05_` |
| S6 证据不足疑点 | `tests/test_intervention.py` | `test_s06_` |
| S7 拒绝去重 | `tests/test_intervention.py` | `test_s07_` |
| S8 指导中单主卡 | `tests/test_intervention.py` | `test_s08_` |
| S9 提示 vs 指导 | `tests/test_guidance.py` | `test_s09_` |
| S10 自动进展/跳过/撤层 | `tests/test_guidance.py` | `test_s10_` |
| S11 结束指导 | `tests/test_guidance.py`、`tests/test_local_floating.py` | `test_s11_` |
| S12 单元格不可定位 | `tests/test_ui_targets.py` | `test_s12_` |
| S13 功能区/菜单/对话框 | `tests/test_ui_targets.py` | `test_s13_` |
| S14 同簿换表 | `tests/test_workbook_scope.py` | `test_s14_` |
| S15 换簿 | `tests/test_workbook_scope.py` | `test_s15_` |
| S16 离开/返回 | `tests/test_workbook_scope.py` | `test_s16_` |
| S17 暂停/恢复/撤销 | `tests/test_workbook_scope.py` | `test_s17_` |
| S18 请求合并/在途/额度 | `tests/test_analysis_scheduler.py` | `test_s18_` |
| S19 迟到结果 | `tests/test_analysis_scheduler.py` | `test_s19_` |
| S20 空白表开始 | `tests/test_workbook_scope.py` | `test_s20_` |
| S21 必要澄清 | `tests/test_workbook_scope.py` | `test_s21_` |
| S22 错误修复核验 | `tests/test_completion.py` | `test_s22_` |
| S23 完成/暂停/待确认 | `tests/test_completion.py` | `test_s23_` |
| S24 归档/恢复 | `tests/test_history_resume.py` | `test_s24_` |
| S25 两窗状态 | `tests/test_e19_ui.py` | `test_s25_` |
| S26 低高度/125%/滚动 | `tests/test_e19_ui.py` | `test_s26_` |
| S27 IME Enter | `tests/test_e19_ui.py` | `test_s27_` |
| S28 反馈/反驳 | `tests/test_intervention.py` | `test_s28_` |
| S29 空历史 | `tests/test_history_resume.py` | `test_s29_` |
| S30 不显示虚假状态 | `tests/test_e19_ui.py` | `test_s30_` |

### 10.1 核对 S1–S30 场景测试清单
- [ ] 目标：确认 S1–S30 每个编号至少有一个 `test_sNN_` 用例且通过（S26/S27/S30 需 Qt）；缺号即为未完成，须回到对应批次补用例，不得用同名表格代替实现。
- 涉及文件：`apps/desktop/tests/` 下 B0–B6 新增与修改的测试文件；本文件第 10 节表格。
- 依赖：2.6、3.10、4.1–4.8、5.2、6.1、7.1–7.4、8.8。
- 验收：`[离线] python -m pytest tests -q -k "test_s"`，并用 `rg -o "test_s[0-9]{2}" apps/desktop/tests | sort -u` 核对 30 个编号齐全。
- 条件：可独立完成（Qt 场景需桌面会话）。