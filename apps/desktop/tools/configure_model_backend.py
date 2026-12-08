"""User-run local backend setup. No network calls; secret never goes to GUI/CLI."""
import getpass
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from followme_local.model_port import ModelSettings


def main():
    target=Path.home()/".followme/server.env"
    if target.exists():
        print("已有后端配置；为保护现有内容不覆盖。请自行编辑："+str(target))
        return 2
    print("仅创建本机开发后端配置，不开通服务、不请求模型。请先自行在MaaS完成开通。")
    print("API Key不会回显。不要把配置文件、密钥发到聊天或提交Git。")
    print("每次显式发送只请求一次，不自动重试收费调用；MAAS_MAX_RETRIES仅兼容旧配置，不启用重试。")
    values={"MAAS_BASE_URL":input("API base URL（按控制台复制）：").strip(),
        "MAAS_MODEL":input("model参数（按控制台复制）：").strip(),
        "MAAS_MODEL_FAST":"", "MAAS_TIMEOUT":"30", "MAAS_MAX_RETRIES":"0",
        "MAAS_REASONING_EFFORT":input("reasoning_effort（可留空；仅按所选模型文档支持值填写）：").strip(),
        "MAAS_API_KEY":getpass.getpass("API Key（不回显）：").strip()}
    try:
        ModelSettings.from_mapping(values)
        target.parent.mkdir(parents=True,exist_ok=True)
        # Exclusive create. This file stays outside all project/source packages.
        with target.open("x",encoding="utf-8") as stream:
            stream.write("# FollowMe local development BACKEND ONLY; never upload\n")
            stream.write("\n".join(k+"="+v for k,v in values.items())+"\n")
    except Exception:
        print("配置未完成，请检查输入和文件权限；不会显示输入内容。")
        return 1
    print("后端配置已创建。仅本机受信开发用途；正式部署请改为服务器凭据管理。")
    print("现在可运行Start-AI-Task.cmd；不会自动调用，仍需界面单独授权。")
    return 0


if __name__=="__main__": raise SystemExit(main())
