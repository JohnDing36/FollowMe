# 环境与仓库准备指南

## 1. 检查已安装 Excel

1. 打开 Excel 桌面程序，进入空白工作簿，不打开个人文件。
2. 点击 **文件（File）→ 账户（Account）**。
3. 在“产品信息”区域记录产品名称，如 Microsoft 365 或 Office 2021。
4. 点击 **关于 Excel（About Excel）**，记录弹窗顶部的版本号、Build，以及 **32 位或 64 位**。
5. 如果没有“账户”，尝试 **文件 → 帮助 → 关于 Microsoft Excel**。

只报告这些文字。不要提供产品密钥、产品 ID、账户邮箱或私人截图。
Windows 的位数不能代替 Excel 的位数。此步骤不更改 Office 设置。

待确认的信息：

- Excel 产品名称、版本、Build、位数。
- GitHub 用户名、仓库归属（个人或指定组织）。
- GitHub Desktop 是否已安装、是否已登录。
- 提交作者姓名及邮箱是否符合隐私偏好；可使用 GitHub 设置中提供的 noreply 邮箱，不能猜测其地址。

不要把个人账户细节写入本文件或其他受版本管理的文件。

## 2. 导入现有本地仓库

本地已初始化后，在 GitHub Desktop 选择 **File → Add local repository**，选择 `FollowMe` 文件夹。
不要在其内部再次创建同名仓库。确认 **Current branch** 为 `main`，并在 History 查看初始提交。
需要安装 Desktop 时，使用 https://desktop.github.com/ 的官方安装程序；用户自行完成登录，不分享密码或令牌。
在 **File → Options → Git** 核对以后提交使用的姓名与邮箱；修改此设置不会自动改写已有提交。
如果初始提交身份需调整，应在首次发布前处理并重新检查。

## 3. 首次发布前确认

远端创建与推送必须先得到用户明确确认。确认内容应包含：

- 仓库归属：用户指定的账户或组织。
- 名称：`FollowMe`。
- 可见性：**Private**。
- 唯一分支：`main`。
- 上传内容：仅 `.gitignore`、`.gitattributes`、`README.md`、`docs/SETUP.md` 及初始提交的作者元数据。

得到确认后，使用 Desktop 的 **Publish repository**，检查归属和名称，务必勾选
**Keep this code private** 后发布。若组织策略阻止私人仓库创建，停止并请用户决定。
如果该归属下已经存在 `FollowMe`，停止核对，不覆盖、不复用、不改名猜测。
发布后在 GitHub 网页核对 **Private** 标记、默认分支 `main`、文件清单和初始提交。

不要另行在网页初始化 README 或 `.gitignore`，以免产生不一致的两份初始历史。

## 4. 每一步如何 Commit / Push

1. 开工前选择 `FollowMe` 和 `main`，点击 **Fetch origin**；有远端更新时先 **Pull origin**。
2. 完成一个小步骤并保存文件。
3. 在 **Changes** 中逐项查看文件和差异，确认没有密钥、`.env`、个人表格或私人截图。
4. 勾选本步应提交的文件，填写具体 Summary，点击 **Commit to main**。Commit 只保存本地版本。
5. 再点击 **Push origin**，将提交备份到私人 GitHub 仓库。未 Push 的提交只在本机。

`.gitignore` 不会移除已跟踪的文件，也不能识别写在代码或 Markdown 里的密钥。
不要使用强制添加被忽略的文件。新格式的截图或个人数据也必须手动排除。

## 5. 如何回退

已提交的某一步出现问题：

1. 先保存当前工作，确认 Changes 中没有未处理的修改。
2. 打开 **History**，找到要撤销的那条提交（不是想保留的旧版本）。
3. 右键选择 **Revert Changes in Commit**。
4. 查看生成的反向提交，核对结果，再 **Push origin**。

Revert 会增加一条撤销提交，原记录仍保留。撤销多个步骤时，从最新一条向前逐条撤销。
若出现冲突，先处理冲突并验证再推送。日常回退优先使用 Revert，不使用强制推送。
尚未提交的修改不受提交历史保护；不要随意点击 Discard Changes，以免丢失工作。

## 官方参考

- [Microsoft：查看 Office 版本和位数](https://support.microsoft.com/en-gb/office/lifecycle/lc-account/about-office-what-version-of-office-am-i-using)
- [GitHub Desktop：首次创建与发布仓库](https://docs.github.com/en/desktop/overview/creating-your-first-repository-using-github-desktop)
- [GitHub Desktop：查看差异和提交](https://docs.github.com/en/desktop/making-changes-in-a-branch/committing-and-reviewing-changes-to-your-project-in-github-desktop)
- [GitHub Desktop：Revert 提交](https://docs.github.com/en/desktop/managing-commits/reverting-a-commit-in-github-desktop)
