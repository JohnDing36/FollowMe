# Unified Data Contract v0.1（审查修复版）

## R1 timeout严格输入契约（2026-11-14）

本节补充并优先解释下文L2类型规则：None直接保留无限等待语义；其他值仅接受type(timeout) is int或type(timeout) is float。不得用元组类型成员相等比较、isinstance或隐式数值转换代替身份判断。bool、所有子类/自定义数值对象（含元类伪装int/float）在比较数值和调用转换钩子之前ValueError。

身份确认后校验[0, threading.TIMEOUT_MAX]；原生float还须isfinite，原生int不转float。NaN、正负Infinity、负数、超平台上限均拒绝；-0.0、0及上限保留原语义。

set_permissions、mark_proposal_reviewed、activate_revision以及DispatchUpdate.wait共用_check_timeout；每个公开变更入口均在权限/版本、ticket、stop Event及pending登记变化之前校验。DispatchUpdatePending是异常容器，使用exc.update.wait()；非法wait不改变已有waiting/completed状态，不撤销先前合法撤权。

R1新增测试同时比较权威快照、更新登记/完成Event及屏障身份，并用另一线程占有屏障时的非阻塞探测和实际读取验证边界。恶意元类的__eq__及自定义__float__均不应被校验器执行。原Read Dispatch Barrier、共享回调栈、审阅/确认、预算与范围校验均未修改。

本轮修改前200项pytest；修复后306项pytest、23项unittest通过；R1专项106项、M1/L2/H1专项75项通过，均无失败/跳过。AST22文件、CLI帮助及diff检查通过。本节不将历史1500次重复结果冒充本轮运行。

旧Controller.run的R2非有限timeout语义单独留到桥接验收，不属于此进程内UDC等待契约；正常CLI已有上限及有限范围检查。没有真实Excel新协议验收，协议仍待独立复审、未冻结。


更新：2026-11-14（Asia/Shanghai）。本文件描述 F1～F8、H1派发屏障及M1/L2专项修复后的当前实现；协议尚未冻结，开发日志早期记录仅作为历史。

## 协议规范

- Pydantic v2；冻结模型、禁止多余字段、拒绝非有限数、默认值校验、实例重验。所有模型带 schema_version="0.1"；Record 实体统一 UUID 和 UTC created_at。
- 元数据时间接受带时区 ISO 8601 或 datetime，统一 UTC，拒绝无时区时间及数字时间戳。Excel 日期保留无时区墙钟字符串。
- model_dump(mode="json") / model_dump_json() 输出；model_validate() / model_validate_json() 输入；tuple 序列化为数组。model_json_schema() 提供结构。
- _plain() 拒绝任意实例、COM 和非字符串字典键，没有 str/COM 序列化回退。值为严格标量。
- CellRef 按工作簿、工作表及单格 A1 定位；去掉 $、列转大写，限制 A1～XFD1048576，精确匹配名称。Cells 去重排序。区域表达式/整行整列不支持。
- DTO 校验不提供授权。model_copy(update=...)、model_construct()、自行构造 JSON 不能代替权威状态检查。
- 当前仍是未发布 0.1：相对首轮未提交 DTO 新增关联 Proposal、位置来源和版本，删除提醒字段；不做静默兼容。

## 实体

| 模型 | 职责 |
|---|---|
| TaskSpec | instruction、proposal、revision、review、confirmation；公开 require_monitoring 重验全部交叉关系 |
| ScopeProposal | cells、initial_read_cells、result_candidates；注册不代表已经审阅 |
| ScopeRevision | proposal_id、previous_revision_id、cells、result_location、result_location_source |
| ScopeConfirmation | task_id、revision_id、完整修订 SHA-256、review_id、confirmed_by、位置确认 |
| PermissionContext | version、独立 Excel/屏幕/云/记忆授权、Excel 明确读取清单 |
| ExcelSnapshot | request、观测 cells、completeness、reason；不表达业务判断 |
| ExcelEvent | 会话、顺序、角色、request、snapshot、错误/清理元数据 |
| ReadRequest | task_revision_version、permission_version、exploration_budget_id 及任务、权限、阶段、读取清单 |
| ProposalReview | 确切已展示 Proposal 的摘要、审阅者和 accepted/rejected 结果 |
| ExplorationBudget | initial 固定预算或明确重新授权的独立 extension 记录 |
| EvidenceAssessment | 来源分类与 trusted_excel_source=False，只作查询结果 |

辅助模型还有 CellData、AdapterError。跨事件单调性和 Excel 持久身份未实现。

## 权威协调与并发

每个TaskCoordinator使用自己的状态RLock管理权威状态，并为每个任务建立一个所有 ticket 共享的 RLock 派发屏障。全局锁只覆盖状态事务，不覆盖外部回调；任务屏障覆盖最终校验到同步回调和结果复验结束的全过程。没有数据库、Redis、云或后台线程。

同一任务生命周期必须复用一个可信 Coordinator。重建实例不代表恢复任务。注册/审阅/激活/授权方法仅供可信用户交互层调用，不对不可信 Agent 开放；reviewed_by/confirmed_by 字符串不是身份认证。

### 提案、结果位置和修订

1. register_task 仅登记无 Proposal/Revision/Confirmation 的草稿；同 ID 不可重注册。
2. register_proposal 检查 task_id，同 ID 不可覆盖成不同内容。
3. 交互层实际展示后调用 mark_proposal_reviewed，记录确切 ProposalReview 与 accepted/rejected 结果。注册本身不算审阅；拒绝结果不允许有效修订/确认。重审当前提案取消旧请求，旧确认失效。
4. register_revision 实际解析本任务 Proposal、核对审阅摘要、任务归属和范围子集。超出已展示范围必须新建、展示、审阅新的提案。parent 必须存在于本任务历史。
5. user_direct 位置不必属于 AI 候选；ai_candidate 必须属于已审阅的 result_candidates。两种来源都必须显式确认位置。
6. create_confirmation 必须使用该修订 Proposal 的当前接受审阅 ID；确认创建时间不得早于审阅，TaskSpec 绑定审阅与提案完整摘要。权威注册表保存签发确认，重复相同动作幂等，冲突拒绝。
7. activate_revision(expected_previous_revision_id=...) 在锁内核对当前 head 和新 parent，并比对权威签发确认后更新 head/任务版本。外部构造的未登记确认不可激活。历史允许分支，竞争只能一个激活成功。

TaskSpec.require_monitoring 自身重验 ID、摘要、时间、Proposal/Review/Confirmation 关联和位置确认，但不查询注册表；实际监测还须 Coordinator 权威门禁。TaskSpec.revise 只生成清除确认的新 DTO，登记历史分支不替换当前任务，只有成功激活才更换当前版本。

结果位置可在读取范围之外；确认不授予读取或写入。读取核验该位置仍需相应审阅范围、激活修订和 Excel 读取授权。require_write 始终拒绝。

### 任务级预算

每个 task_id 自动建立一次 initial budget，固定 200 格。各 Proposal.initial_read_cells 仍为其 cells 子集且去重最多 200；Proposal.cells 和最终 Revision.cells 没有 200 上限。

issue_request 在同一锁内校验权限/范围，计算本 budget 已预留集合与请求集合的并集，检查上限后预留并签发 ticket。多个 Proposal 共享任务初始预算；重叠不重复计数；换 Proposal、撤权、失败和取消均不退款、不重置。超额直接拒绝，不自动拆批。

用户明确重新授权后，可信交互层调用 authorize_exploration_extension，提供 authorized_by、authorization_reference、authorized_cells、limit，建立独立记录。请求必须显式指定该 budget_id，且在扩展清单内；原 200 格记录不变。同一任务的 authorization_reference 唯一映射账本：相同参数返回同一 ID/既有消耗，不同额度、清单或授权者冲突拒绝；注册和预留共锁。不同真实授权可独立预算。授权引用是审计记录，不是签名，可信交互层不得为同一次授权自动生成新引用。

任务一旦激活，scope_proposal 不再允许读取未来提案范围。该阶段必须引用当前已审阅、确认、激活的 Proposal，且 cells 属于当前 Revision.cells；仅新建、审阅甚至确认新提案均不足，须激活新的修订。两个阶段在签发及执行时共用此门禁，另受 Excel 接口权限限制。草稿初次探索保留上述任务级预算约束。

### 当前版本、读取前门禁和撤销

PermissionContext.version 初始为 1 且全部拒绝。set_permissions(expected_version=...) CAS 更新完整权限、递增版本，旧 grant 不能覆盖新撤权。任务每次激活也递增任务版本。

issue_request 从权威状态填入 task_revision_version/permission_version 并登记 one-shot ticket。直接构造不同 ID 的请求即使版本正确也无法读取。_current 重验 DTO、登记内容、当前任务及权限版本和内容、取消状态。

ExcelMapper.start_monitoring(..., coordinator=co) 委托权威启动；callback(request, stop_event) 只调度并快速返回。每次读取都必须走 execute_read(request, read_cell)，后续读取应重新签发请求，不允许直接建立绕过门禁的 COM 读取循环。

execute_read 与 start_monitoring 均先在全局锁下解析请求、释放全局锁，再获取同任务共享屏障，最后在短暂全局锁内执行最终权威校验。屏障一直持有到回调及复验退出，调用者线程保持不变。激活新修订、重审当前提案或更新权限，均关闭新的签发/派发并取消相关 ticket、设置 stop Event；所有改变当前授权的失效入口共用屏障排空机制。成功/失败请求均不能重放。

撤权分为“请求关闭/发停止信号”和“屏障已排空/完成”两个阶段；不能以 Event 已设置或提前计数当作实际派发已结束。两个相同 expected_version 的更新仍只有一个 CAS 成功。正在运行或最后检查后暂停的同步回调必须退出任务屏障，撤权才返回成功；晚返回数据拒绝登记。因此不会有旧授权的实际回调在成功撤权返回后才启动，不依赖 Event 检查与 IO 之间恰好没有调度。原 COM 桥接尚未实现，不能强行中断外部调用。

读取回调在调用者线程同步执行。Coordinator 不创建/迁移 COM 线程、不跨线程清理；monitor 需响应 Event 并在原拥有线程保留原初始化、消息泵及清理机制。启动回调只安排后台循环并返回，不得等待需要同一屏障的其他线程；后台每次读取必须再走 execute_read，不能直接派发不受屏障管理的异步 IO。

### 屏障完成、超时和锁顺序（H1）

- set_permissions 正常返回 PermissionContext，才表示本次更新已排空旧派发。mark_proposal_reviewed / activate_revision 需要使当前授权失效时也遵循相同完成语义。
- timeout=None保留等待语义；数值仅接受原生int/float（排除bool），必须有限且在[0, threading.TIMEOUT_MAX]内。所有更新入口在状态变更/发信号之前校验，update.wait也先校验。超时抛DispatchUpdatePending(status="timed_out")，不返回成功、不回滚权限、不重开入口；update.status仍为waiting/completed。
- 回调内重入撤权先发取消信号，再抛 DispatchUpdatePending(status="waiting")，防止自己等待自己；退出最外层派发后自动排空并完成。等待期间另一次权限/范围更新报告未完成或 CAS 冲突，不覆盖当前转换，不自动重新授权。
- DispatchUpdate 是进程内完成句柄，不是协议 DTO，也不提供额外读取权限。current_state 中的新权限版本只表示已应用取消，不代表派发排空；完成应看更新返回或句柄。
- 获取顺序：全局锁解析并释放 → 任务屏障 → 全局锁最终检查；撤权全局锁中发信号并释放 → 非阻塞尝试屏障 → 锁外等待完成 Event。没有持有全局锁阻塞获取屏障的路径。
- 同线程同任务嵌套派发使用RLock，最外层退出前不能完成撤权。嵌套检测由所有Coordinator共享的按线程隔离上下文提供，栈记录实际屏障对象。跨任务、跨Coordinator嵌套均只非阻塞尝试，忙时抛NestedDispatchBlocked(ValueError)。任意Coordinator回调内都不能阻塞等待未完成更新句柄。
- 证明：读取先占屏障，则回调全部退出前无法确认排空；撤权先完成排空，则旧票据取消/版本失效，随后取得屏障也无法通过最终校验。仅通过初步校验的排队请求不获得读取权限。该证明依赖屏障覆盖真实同步回调，不把尚未执行 IO 的准入重定义为已执行。
- 不合作回调未退出时，撤权只能保持 waiting/timed_out；不能虚构强停。timeout 约束完成等待，不承诺全局状态锁、大范围校验或 L1全历史ticket扫描的硬实时上界。L1优化不在本轮实施。

### M1：进程内共享的线程上下文与直接嵌套

_DISPATCH_CONTEXT为模块级threading.local，所有Coordinator使用同一上下文，但每个线程有自己的栈。它不是一个全局布尔标志，也不串行化独立线程。栈元素为实际RLock屏障，避免不同实例使用相同task UUID时误判当前线程的屏障所有权或遗留无人完成的更新。

- 当前线程不持有屏障的根调用仍可阻塞取目标屏障。
- 已持有任一屏障时，只能取得立即可用的目标屏障；允许同任务RLock重入及空闲跨实例嵌套。目标忙时明确NestedDispatchBlocked，不进入回调、不将ticket改为running，已有预算预留仍按原规则保留。
- 不支持跨实例嵌套阻塞等待，不实现全局等待图。调用方必须退出外层后再调度重试，不能在回调中忙等或join依赖该屏障的线程。
- 回调A更新忙碌B的权限时，先发送停止信号，再返回DispatchUpdatePending(waiting)；B的所有者退出时自动完成。空闲B则可立即完成，不强制制造pending。
- finally按实际持有的屏障出栈/释放；更新完成只跳过当前线程仍持有的目标屏障，不会因为其他Coordinator中的相同UUID而误跳过。
- 同一业务任务仍须唯一权威Coordinator；屏障对象身份防御不是允许复制业务任务重置授权。COM拥有线程规则和逐次execute_read门禁不变。

### L2：平台timeout上限与无副作用拒绝

_check_timeout同时用于set_permissions、mark_proposal_reviewed、activate_revision与DispatchUpdate.wait。None有效；其他值必须是原生int/float、非负、有限且不超过threading.TIMEOUT_MAX。先检查范围再isfinite，超大整数也不会在转换时触发OverflowError。

非法参数明确ValueError，更新入口不修改权限/版本、审阅、head、票据状态、stop Event或dispatch_update，不关闭派发入口。对已有pending句柄传非法wait参数，也不改变其既有状态或回滚此前有效撤权。0、正有限数和平台上限有效；合法超时仍是timed_out未完成，None仍等待派发退出。本轮没有把等待timeout改成全局锁/整个API的硬实时期限。

## 采集接口和证据边界

read_cell(ref, stop_event) 必须在访问 Value/Formula 之前核对实际目标元数据，并返回 (workbook, sheet, plain_context)。本轮只实现读取前权威门禁及同步回调接口，**未将原 Selection-based Controller/ExcelConnection 接入，也未做真实 Excel 新协议验收**。旧 CLI 仍是独立原型，不能直接宣称受新门禁保护。

Mapper 仅映射已有普通 DTO；单格保留类型、值、公式、错误、原始值、显示文本，不展开或补造多格。请求多格仅有单格观测为 partial，没有观测为 unsupported。Coordinator.execute_read 对多格请求直接 unsupported，不调用读取回调。

| completeness | 含义 |
|---|---|
| complete | 唯一观测覆盖全部 request.cells，只证明结构覆盖 |
| partial | 严格非空请求子集，必须有 reason |
| unsupported | 没有观测，必须有 reason |

has_full_task_coverage 只计算 task_monitoring + complete + 完整已确认范围覆盖；不表示真实来源、新鲜度、业务正确性或提醒资格。建议阶段或任务子集不满足该属性。

EvidenceManager 仅由受控 execute_read 凭进程内私有能力登记 snapshot 内容摘要回执；assess_evidence 分类：

- external_dto：外部/普通 Mapper 数据，或已登记快照改值后内容不匹配。
- controlled_unverified：经过权威门禁的普通回调结果，仍未证明 Excel 来源。
- controlled_simulation：显式模拟回调结果，也不是 Excel 来源证明。

所有分类的 trusted_excel_source 固定 False，没有 source="excel" 升级入口。回执只证明此进程的受控调用关联，不防有私有状态访问能力的恶意 Python。相同已登记快照 JSON 往返可被本管理器识别；新进程无回执。simulation 参数只标注测试模式，不授予信任。本版本没有真实 Excel 证明后端。

已删除 formal_error_alert 和 can_trigger_formal_error；旧输入字段被 extra=forbid 拒绝。未来 AnalysisResult 须独立关联检测规则和证据快照；本轮未实现业务检测或提醒。

## 独立授权与导出

Excel 写入始终拒绝；屏幕/项目记忆只有独立授权字段，无实际操作。

cloud_payload(snapshot, permissions, coordinator=co) 查询权威状态：请求仍当前、传入权限完全匹配当前版本、独立 cloud_transfer 为 True，才返回 JSON。授权变化后旧请求快照不再可导出。没有网络传输。

## 验证

本次M1/L2修改前实际154 passed。修复后完整pytest200 passed：原回归23、协议/Mapper53、Coordinator30、第四轮19、H1原29、M1新增11、L2新增35。M1/L2/H1组合连续20轮×75=1500通过，0失败/0跳过。原154项测试文件未改；unittest23、CLI帮助、AST20文件及git diff --check通过。全部合成数据，无真实Excel验收；实际命令见开发日志。
