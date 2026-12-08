# 新电脑准备与离线演示检查

安装入口在 E8-R1 开发，沿用于 E13 本地候选；本轮未修改安装器。开发基底为已上传的 `8aeedb5`，当前后续候选尚未提交或推送。
本入口准备桌面运行环境，不开通 MaaS，不读取密钥，不打开工作簿。

## 前置条件

- Windows x64，已安装 CPython 3.11 x64。CMD 首次安装要求 Python 的 `py` 启动器；
  安装后按下列命令将 `--check` 放在首参数，会优先使用本副本解释器，不再依赖启动器。
- 真实表格演示还需要桌面版 Microsoft Excel，由用户自行安装和启动。
- 仓库源码须完整，包括 `apps/desktop/vendor/baseline/FollowMe`。

这次的安装入口与旧 `Setup-Local-Env.cmd` 分开。旧入口保留供原本机借用已安装依赖使用；
新入口不依赖 `ICT/FollowMe` 或 `FollowMe-UI-Prototype`，不使用系统 site-packages。
Python 和 Excel 都不会由本脚本自动安装。

## 在线准备

在仓库根目录的终端执行：

```powershell
.\Install-FollowMe.cmd --download
.\Install-FollowMe.cmd --check
.\Start-FollowMe.cmd
```

`--download` 是明确的下载选择。默认不带参数只显示说明，不联网。
下载仅使用官方 PyPI，安装 9 个带版本和 SHA-256 锁定的 Windows/Python 3.11 运行时 wheel，
初次下载约 93 MB，实际安装还需磁盘空间。不安装 WebEngine 或测试工具。
安装器清除继承的 `PIP_*`，设置 `PIP_CONFIG_FILE=NUL` 并使用 `--isolated`。
当前验证的 pip 24.0 会跳过全局、用户及环境配置文件；锁定的包 hash 仍须匹配。
这不隔离操作系统代理、证书或管理员修改的解释器；脚本不更改这些系统设置。
安装过程可能需要几分钟；底层下载错误文本不直接回显，避免代理返回内容泄露凭据。

如果没有 `py`，也可用已安装的 Python 3.11 x64 的完整路径直接运行：

```powershell
& '<Python 3.11 x64 的 python.exe 完整路径>' -I -B apps/desktop/tools/setup_clean_environment.py --download
```

脚本只在当前副本的 `apps/desktop/.venv` 创建环境，不向全局 Python 安装包。
现有 `.venv` 一律拒绝覆盖，失败时保留新建的未完成目录。不要从其他电脑复制 `.venv`。

## 使用离线依赖包

提前取得与 `apps/desktop/requirements-runtime-windows.lock` 对应的 `wheelhouse` 文件夹，带到演示电脑。
在仓库根目录执行，替换为实际目录：

```powershell
.\Install-FollowMe.cmd --wheelhouse 'D:\FollowMe-Offline\wheelhouse'
.\Install-FollowMe.cmd --check
.\Start-FollowMe.cmd
```

离线安装使用 `--no-index`；缺包或 hash 不符就失败，不会转为在线下载。
安装后检查依赖一致性，并在独立后台进程验证 `comtypes.client` 导入。功能区、菜单和对话框的定位效果由真实 Excel 演练核验。

## 失败与恢复

安装失败后，不会自动清理、修复或覆盖任何 `.venv`。完整或残缺的旧环境也不会被安装进程修改。
关闭使用该目录的 FollowMe 进程，再人工把该 `.venv` 改名备份，之后重试。
存在 `.followme-install-incomplete` 标记时，`--check` 不会把环境报告为准备完成。
安装超时、下载不可用或缺包可改用完整离线 wheelhouse；脚本不更改系统代理配置。

## 每台演示电脑的验收

1. `--check` 返回 0，只表示本副本的 GUI/后台导入准备完成，不会尝试连接 Excel。
2. 复制随仓库提供的合成工作簿，在 Excel 打开副本。
3. 启动本地任务窗口，确认范围后读取 B2:B5；检查值、公式和工作表。
4. 选择 B5，显示高亮框与箭头。继续使用单屏、普通未冻结视图。
5. 停止指引，人工改公式，重新读取；验证暂停、恢复和撤销。
6. 正常关闭 FollowMe；如出现 `CLEANUP_UNCONFIRMED`，不把这次关闭算作通过。

MaaS 保持未配置、未调用；没有真实分析结果时不展示 AI 建议。
本机创建全新环境的验证与换一台物理电脑的 Excel/显示缩放验证分别记账，不相互替代。

## 开发人员说明

运行时清单是 `apps/desktop/requirements-runtime-windows.lock`，针对 Windows x64 / CPython 3.11。
现有 `requirements.lock` / `requirements-windows.txt` 保留原开发环境清单，不作为这个入口的安装源。
源码通过新环境内部的 `.pth` 指向当前副本两处源码目录，因此移动整个副本后需要重建环境。
`.pth` 使用 ASCII 转义的 Python 路径字面量，避免 Python 3.11 在中文 Windows 区域设置下
以本机编码解读 UTF-8 路径；不要求启用全局 UTF-8 模式。
安装器没有自动修复现有环境、自动升级依赖或部署云服务的职责。

如需运行开发回归，可在准备完成的环境另装 `apps/desktop/requirements-test-windows.lock` 中的测试工具。
离线例子（在 `apps/desktop` 执行，wheelhouse 还需含测试锁文件中的 7 个开发依赖）：

```powershell
.\.venv\Scripts\python.exe -I -B -m pip --isolated --disable-pip-version-check install --no-index --no-deps --require-hashes --only-binary=:all: --find-links '<wheelhouse完整路径>' -r requirements-test-windows.lock
.\.venv\Scripts\python.exe -I -B -m pytest tests -q
```

演示运行不需要这些测试工具。完整桌面回归必须由当前副本自身的解释器启动，
否则测试子进程可能正确触发“源码不属于当前目录”的保护，不能据此改弱源码校验。
