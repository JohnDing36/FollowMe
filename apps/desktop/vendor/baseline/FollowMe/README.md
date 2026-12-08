# FollowMe

Windows 桌面 Excel 的只读上下文采集原型。Excel Adapter v0.1 保留已验收的 0.1.0 原型代码，版本节点使用 `excel-adapter-v0.1` 标签；不包含 AI、悬浮窗或 Windows 前台应用检测。

## 环境与依赖

- 真实采集需要 Windows、已运行的桌面 Excel，以及用户明确指定的新测试工作簿。
- `pyproject.toml` 声明 Python `>=3.11`，Windows 依赖 `pywin32==312`。已有验证环境为 Python 3.11.18 64 位、pywin32 312、Excel 2021；不将其推广为其他组合的兼容性保证。
- 测试使用标准库 `unittest` 和模拟 COM，不连接真实 Excel，无需另装测试框架。
- 如已有 `followme` 环境，先执行 `conda activate followme`。团队成员新建环境时可运行 `conda create -n followme python=3.11`，激活后运行 `python -m pip install "pywin32==312"`；这是使用说明，迁移本身未安装依赖。
- 本阶段不安装 PySide6、FastAPI、数据库或屏幕捕获工具。

当前采用源码直接运行方式。`pyproject.toml` 的安装/构建配置仍待完善，不以 `pip install .` 或根目录直接运行 `python -m followme` 作为受支持流程。

## 运行

在仓库根目录执行以下命令。先在 Excel 中手动新建并激活空白测试工作簿，将示例名称替换为它的准确名称，不打开个人工作簿用于测试。

```powershell
conda activate followme
python -B run_followme.py --help
python -B run_followme.py --workbook "工作簿1" --seconds 300
```

`--workbook` 必填且不能为空；`--seconds` 默认 300，须大于 0 且不超过 3600。输出为逐行 JSON，状态提示写入 stderr。Ctrl+C、超时、消息循环退出或绑定工作簿的关闭请求会停止监听。一般正常停止返回 0，采集/输出/清理错误返回 1；命令参数错误返回 2。

采集器只用 `GetActiveObject` 连接现有 Excel，不启动 Excel，不打开、修改、保存、关闭或主动重算工作簿；不会更改 EnableEvents。连接失败或活动工作簿不匹配时报告错误，不自动重试或改接其他对象。默认只输出终端，不落盘日志；请勿把真实数据输出提交到仓库。

## 离线回归

在仓库根目录执行：

```powershell
python -B -m unittest discover -s tests -v
```

基线为 `Ran 23 tests`、`OK`、退出码 0，包含 6 项读取测试、13 项控制器测试和 4 项范围/线程测试。应同时核对测试身份和断言，不能只比较总数。

覆盖类型区分、日期字段、错误与普通负数区分、多格跳过、修改目标与选区分离、当前选区重算、有限缓存、暂停/恢复、BeforeClose、错误清理、Ctrl+C、超时、输出异常、新会话、范围阻断及跨线程读取拒绝。这是模拟 COM 回归，不证明真实 Excel 的所有事件、退出组合或压力场景可靠。

## 真实 Excel 复验

仅操作新建的合成测试工作簿。以下步骤会由操作者修改测试数据，采集器本身仍只读。

1. 在 Sheet1 填入 A1=1、B1=2、C1 公式 `=A1+B1`、D1 公式 `=RAND()`。选中 C1，再启动监听；检查 Started 和 InitialSelection，结果应为 3。
2. 将 A1 改为 5 并按 Enter；核对 SheetChange 的 changed_cell 为 A1，后续 current_selection 独立指向选区。选回 C1，应读到 7，previous_value=3、value_changed=true。
3. 选中 D1，按 F9 重算；检查 SheetCalculate 刷新当前单格结果。不是监测全部公式。
4. 选择 A1:C1；检查 Skipped，不读取范围值或公式。
5. 手动新建第二个空白工作簿并输入合成值 999；检查绑定工作簿 ScopePaused，暂停期间没有该工作簿的单元格采集。返回原工作簿，检查 ScopeResumed；仍是多格选区时应跳过，选中单格后恢复读取。
6. 对绑定工作簿发出关闭请求；检查 StopRequested、Stopped、cleanup_succeeded=true 和进程结束。保存提示可取消，监听也不会自动恢复；无需保存测试数据。实际最终关闭与清理是不同事实，分别记录。

记录本轮真实事件及未执行步骤，不能要求日志条数恰好为 17，也不能将历史 17 条事件当作本轮结果。Ctrl+C、超时、其他类型和复杂操作未在本轮真实 Excel 中执行时，应如实注明。

## 模块与约束

```text
run_followme.py             无安装启动入口
pyproject.toml              Python 与依赖元数据
src/followme/
  __init__.py / __main__.py 包信息与模块入口
  models.py                状态、普通上下文数据、读取跳过异常
  cell_reader.py           单格读取及类型标准化
  excel_client.py          COM 连接、范围检查、消息泵和释放
  excel_events.py          绑定工作簿事件适配
  controller.py            会话、缓存、状态及采集调度
  cli.py                   参数、JSON 输出和停止处理
tests/
  support.py               模拟运行时与合成数据
  test_cell_reader.py
  test_controller.py
```

- COM 初始化、连接、订阅、消息泵、读取、取消订阅和释放留在同一拥有线程。当前使用 `CoInitialize()`；未来 UI 集成须使用经过验证的 STA worker，只传普通 Python 数据，不跨线程传 COM 代理。本版未实现或验收 Qt 集成。
- 生命周期为 IDLE、LISTENING、PAUSED、STOPPED、ERROR；每次手动启动新建 Controller 和会话。BeforeClose 保留 Cancel，停止请求后不再采集，不自动重连；清理失败不会误报成功。
- 当前仅绑定一个工作簿，以工作簿名、工作表名进行范围核验。重命名会停止，同名、多 Excel 实例、另存为及关闭后重开不属于完整支持范围。
- 多单元格选区和多格修改范围跳过；SheetCalculate 仅刷新当前单格选区，不扫描工作簿或任务区域。
- Workbook Deactivate/Activate 是工作簿事件，不是 Windows 前台应用焦点检测，不能据此承诺切换到其他应用后暂停采集。
- `value_changed` 比较类型、结果值及错误文本，不比较公式文本。公式不同但结果相同可以为 false。
- 默认最多缓存 64 个单元格的本会话最近观测，停止后清空。首次观测或淘汰后 value_changed=null；它不是完整编辑历史。

## 证据、版本管理与回退

[模块结构与接口](docs/模块结构与接口.md)保留历史设计，并列出实际接口差异。[整合验收结果](docs/整合验收结果.md)区分历史 17 条真实事件、23 项模拟回归与本次迁移验证。

本次来源归档共 14 个文件；正式代码、测试及依赖元数据保持来源内容，README 经整理，另迁入两份文档。未迁入历史脚本、个人表格、绝对路径配置、密钥、归档本体或生成物。

沿用单一 `main` 和 Private 仓库约定。禁止提交真实密钥、令牌、`.env`、个人 Excel 文件或私人截图；真实数据留在仓库外。提交前逐项查看差异，`.gitignore` 不能代替审查。不新增开源许可证。环境与历史仓库操作说明见 [SETUP](docs/SETUP.md)。

迁移基点为 `0974143d34eb8221a2e87b44de2eda01178ee02c`。未提交时仅按迁移清单撤销本次新增文件并恢复 README，保留其他工作；提交后按从新到旧顺序 revert 本次迁移提交，检查后再推送，不强制推送、不覆盖仓库外原型。验收通过并取得相应授权后才提交/推送，正式仓库验收后才建立 `excel-adapter-v0.1` 标签。
