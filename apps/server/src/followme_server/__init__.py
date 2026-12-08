"""FollowMe 云端服务：MaaS 代理 + 会话/任务持久化。

桌面端不保存任何密钥，模型调用统一走这里；同一份镜像可在本机、Flexus
实例与容器里运行。
"""

__all__ = ["api", "config", "maas", "server", "store", "web"]
__version__ = "1.0.0"
