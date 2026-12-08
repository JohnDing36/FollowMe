"""Standard-library HTTP transport plus the process entry point.

Run it directly (`python -m followme_server`), behind Docker, or under a
systemd unit. There is no ASGI/WSGI dependency to install, which matters on a
freshly provisioned 2-core instance and inside a CodeArts build step.
"""
import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .api import Application, Request, Response, build_application
from .config import ConfigError, load_config
from .maas import MaasClient


class _Handler(BaseHTTPRequestHandler):
    server_version = "followme-cloud"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # The application is injected by the server factory below.
    application: Application

    def _read_body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if length < 0 or length > self.application.config.max_body:
            return None
        return self.rfile.read(length) if length else b""

    def _dispatch(self):
        body = self._read_body()
        if body is None:
            self._write(Response.json(
                {"error": {"code": "PAYLOAD_TOO_LARGE", "message": "请求体过大"}}, status=413))
            return
        parts = urlsplit(self.path)
        query = {key: values[-1] for key, values in parse_qs(parts.query).items()}
        headers = {key.lower(): value for key, value in self.headers.items()}
        request = Request(
            method=self.command,
            path=parts.path,
            query=query,
            headers=headers,
            body=body,
            remote=self.client_address[0] if self.client_address else "",
        )
        self._write(self.application.handle(request))

    def _write(self, response: Response):
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(response.body)))
        for key, value in response.headers.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(response.body)

    do_GET = _dispatch
    do_POST = _dispatch
    do_PUT = _dispatch
    do_DELETE = _dispatch

    def log_message(self, fmt, *args):
        # Deliberately terse: credentials and bodies must never reach the log.
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))


def make_server(config, application=None):
    application = application or build_application(config)
    handler = type("BoundFollowMeHandler", (_Handler,), {"application": application})
    httpd = ThreadingHTTPServer((config.host, config.port), handler)
    httpd.daemon_threads = True
    return httpd


def main(argv=None):
    parser = argparse.ArgumentParser(description="FollowMe 云端服务")
    parser.add_argument("--check-config", action="store_true",
                        help="校验配置并打印公开视图后退出")
    arguments = parser.parse_args(argv)
    try:
        config = load_config()
    except ConfigError as error:
        print(f"配置错误：{error}", file=sys.stderr)
        return 2
    if arguments.check_config:
        print(json.dumps(config.public_view(), ensure_ascii=False, indent=2))
        return 0
    application = Application(config, model=MaasClient(config))
    print(f"FollowMe 云端服务 v{config.version} 监听 http://{config.host}:{config.port}")
    print(f"数据库：{config.db_path}　模型：{config.maas_model}　就绪：{config.model_ready}")
    if not config.model_ready:
        print("提示：未配置 MAAS_BASE_URL / MAAS_API_KEY，/api/chat 将返回 MODEL_NOT_CONFIGURED")
    httpd = make_server(config, application)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("收到中断，正在停止。")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
