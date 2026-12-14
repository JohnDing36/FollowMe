---
name: followme-cloud-deploy
description: 将 FollowMe 云端控制面（纯 Python 标准库 apps/server，端口 80/8080）一键部署到华为云 Flexus L / ECS，使用 systemd 托管、校验 600 权限环境变量文件，并完成 /healthz 与脱敏拦截回归验收。当用户需要部署/更新 FollowMe 云端控制面或做公网验收时使用。
---


# FollowMe 云端控制面一键部署技能

面向 FollowMe v2（Windows 全桌面只读 AI 办公伴侣，华为云西南-贵阳一 Flexus L + ModelArts MaaS 架构）的云端控制面部署能力。控制面为纯 Python 标准库实现的 apps/server，默认监听 8080 提供 API、80 提供公网入口；本技能负责在华为云 Flexus L / ECS 上完成幂等一键部署、systemd 托管、环境变量文件 600 权限校验，以及 /healthz + 脱敏拦截回归验收。

## 1. 触发条件

命中以下任一场景时启用本技能：


用户要求将 FollowMe apps/server 控制面部署到华为云 Flexus L 或 ECS；

用户要求生成 / 更新 followme.service、followme-port80.service systemd 单元；

用户要求校验 /etc/followme/env 权限必须为 600；

用户要求执行 /healthz 健康检查与脱敏拦截回归验收；

用户需要对已部署的控制面做公网探活与交付验收。


## 2. 输入参数




参数
必填
默认值
说明




app_dir
否
/opt/followme
控制面安装目录


env_file
否
/etc/followme/env
环境变量文件路径，权限必须为 600


service_user
否
followme
systemd 服务运行用户


api_port
否
8080
控制面 API 端口


public_port
否
80
公网入口端口


host
否
127.0.0.1
验收探活主机


dry_run
否
true
演练模式，仅打印部署计划，不写系统文件、不启动服务



## 3. 安全约束


600 权限强校验：/etc/followme/env 必须为 600 权限；权限过宽（如 644）立即中止部署并报错退出。

禁止明文密钥入库/入仓：环境变量文件禁止提交到版本库，禁止将明文密钥写入脚本或 systemd unit 文件；敏感值只存在于 600 权限的 env 文件中。

systemd 最小权限：服务单元启用 NoNewPrivileges=true、ProtectSystem=strict、PrivateTmp=true。

脱敏回归：/healthz 期望返回 200 且 body 含 ok；任何响应中出现明文手机号/身份证/邮箱/银行卡，视为脱敏拦截失败，必须阻断发布。

默认演练 + 幂等：默认 --dry-run；真实部署需二次确认，脚本可重复执行（幂等），不产生重复副作用。


## 4. 执行步骤


校验 env_file 是否存在且权限为 600（权限非 600 立即中止；dry-run 下文件缺失则告警并仅演示校验逻辑）。

渲染 / 生成 followme.service（监听 8080）与 followme-port80.service（监听 80），dry-run 时仅打印内容。

真实部署时写入 /etc/systemd/system/，执行 systemctl daemon-reload 与 systemctl enable --now。

探活 GET /healthz，期望 HTTP 200 且响应体包含 ok。

脱敏探活：请求含 PII 的接口，断言响应中不含明文手机号/身份证/邮箱/银行卡。

输出部署结果与公网验收报告（单元状态、healthz 结果、脱敏拦截结果）。
