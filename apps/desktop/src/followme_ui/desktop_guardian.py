"""Full-desktop proactive guardian state machine (pure UI side, zero Win32 imports).

Coordinates foreground window awareness across ANY Windows desktop software,
error auto-popups, and respectful prolonged-inactivity care popups with strict
anti-spam deduplication and explicit user opt-in/off control.
"""
import json
import os
from pathlib import Path
import stat
import time
from uuid import uuid4

IDLE_PRESETS = (
    (10, "10 秒（现场演示档）"),
    (30, "30 秒（默认推荐）"),
    (60, "60 秒（宽松）"),
    (0, "关闭无操作提醒"),
)
VALID_IDLE = {sec for sec, _ in IDLE_PRESETS}


def _prefs_path(root):
    root = Path(root)
    path = root / "guardian-preferences.local.json"
    for target in (root, path):
        if target.exists() or target.is_symlink():
            info = target.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError("Linked preferences are not supported")
    return path


def load_guardian_prefs(root, *, default_enabled=False):
    try:
        path = _prefs_path(root)
        if path.stat().st_size > 4096:
            raise ValueError()
        data = json.loads(path.read_text(encoding="utf-8"))
        if type(data) is not dict:
            raise ValueError()
        enabled = bool(data.get("enabled", default_enabled))
        idle_sec = int(data.get("idle_seconds", 30))
        if idle_sec not in VALID_IDLE:
            idle_sec = 30
        return dict(enabled=enabled, idle_seconds=idle_sec)
    except (OSError, ValueError, TypeError):
        return dict(enabled=bool(default_enabled), idle_seconds=30)


def save_guardian_prefs(root, enabled, idle_seconds):
    idle_sec = int(idle_seconds)
    if idle_sec not in VALID_IDLE:
        raise ValueError("Invalid idle threshold")
    path = _prefs_path(root)
    temp = path.with_name("guardian-preferences-" + uuid4().hex + ".local.json")
    try:
        with temp.open("x", encoding="utf-8") as handle:
            json.dump({"enabled": bool(enabled), "idle_seconds": idle_sec}, handle)
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


_WORK_CATEGORIES = frozenset({"excel", "word", "ppt", "code", "design", "editor"})
_LEISURE_CATEGORIES = frozenset({"media", "game", "chat", "social", "shopping"})
_LEISURE_TITLE_HINTS = (
    "抖音", "douyin", "tiktok", "快手", "kuaishou", "哔哩哔哩", "bilibili", "b站",
    "youtube", "爱奇艺", "iqiyi", "腾讯视频", "优酷", "youku", "芒果tv", "netflix",
    "twitch", "斗鱼", "虎牙", "小红书", "微博", "weibo", "贴吧", "豆瓣",
    "淘宝", "天猫", "京东", "拼多多", "闲鱼", "网易云音乐", "qq音乐", "酷狗", "spotify",
    "steam", "原神", "英雄联盟", "王者荣耀", "视频号", "电影", "电视剧", "番剧", "短剧", "漫画", "小说",
)
_LEISURE_CONTROL_HINTS = (
    "弹幕", "发弹幕", "点赞", "收藏", "投币", "转发", "下一集", "倍速", "清晰度",
    "加入购物车", "立即购买", "直播间", "送礼物", "关注作者", "发评论",
)
_WORK_BROWSER_TITLE_HINTS = (
    "飞书文档", "腾讯文档", "金山文档", "语雀", "notion", "google docs", "google sheets",
    "github", "gitlab", "gitee", "huawei", "华为云", "modelarts", "codearts", "码道",
    "jira", "confluence", "figma", "管理后台", "控制台", "console", "dashboard",
    "oa", "erp", "crm", "报销", "审批", "申报", "表单", "论文", "知网", "localhost", "127.0.0.1",
)


def classify_window_scene(win, controls=(), server_scene=None):
    """Determine whether foreground context is work vs leisure/passive (pure UI-side guard)."""
    if isinstance(server_scene, dict) and isinstance(server_scene.get("should_bubble"), bool):
        return dict(server_scene)
    if not isinstance(win, dict):
        return dict(scene="unknown", should_bubble=False, reason="无有效前台窗口")
    if bool(win.get("is_fullscreen")):
        return dict(scene="fullscreen", should_bubble=False, reason="全屏沉浸观看或演示中")
    cat = str(win.get("category") or "").strip().lower()
    proc = str(win.get("process") or "").strip().lower()
    title_low = str(win.get("title") or "").casefold()
    ctrl_joined = " ".join(
        str(c.get("name") or "") for c in (controls or ()) if isinstance(c, dict)
    ).casefold()
    if cat in _LEISURE_CATEGORIES:
        return dict(scene="leisure", should_bubble=False, reason="休闲娱乐或沟通软件")
    if any(k in title_low or k in proc for k in _LEISURE_TITLE_HINTS):
        return dict(scene="leisure", should_bubble=False, reason="影音/娱乐/购物场景")
    if sum(1 for k in _LEISURE_CONTROL_HINTS if k in ctrl_joined) >= 2:
        return dict(scene="leisure", should_bubble=False, reason="影音/互动信息流界面")
    if cat in _WORK_CATEGORIES:
        return dict(scene="work", should_bubble=True, reason="办公/开发软件")
    if cat == "browser" and any(k in title_low for k in _WORK_BROWSER_TITLE_HINTS):
        return dict(scene="work", should_bubble=True, reason="在线办公/研发平台")
    return dict(scene="ambiguous", should_bubble=False, reason="非明确工作场景，默认安静")


class DesktopGuardian:
    """Evaluates foreground app snapshots & Excel errors into calm, non-spammy corner popups."""

    def __init__(self, *, enabled=False, idle_threshold=30):
        self.enabled = bool(enabled)
        self.idle_threshold = idle_threshold if idle_threshold in VALID_IDLE else 30
        self.last_window = None
        self.last_controls = []
        self.last_error_signal = None
        self.last_idle_seconds = 0.0
        self.last_scene = None
        self._dismissed_keys = set()
        self._notified_idle_keys = set()
        self._muted_windows = set()
        self._last_popup_at = 0.0
        self._last_popup_key = None
        self._last_now = 0.0
        self._last_idle_dismiss_at = -1e9

    def configure(self, *, enabled=None, idle_threshold=None):
        if enabled is not None:
            self.enabled = bool(enabled)
        if idle_threshold is not None and int(idle_threshold) in VALID_IDLE:
            self.idle_threshold = int(idle_threshold)
        if not self.enabled:
            self.last_error_signal = None

    def dismiss(self, key=None, *, now=None):
        target = key or self._last_popup_key
        if target:
            self._dismissed_keys.add(target)
            if str(target).startswith("idle:"):
                ts = float(now) if now is not None else (self._last_now or self._last_popup_at or time.monotonic())
                self._last_idle_dismiss_at = ts

    def mute_window(self, hwnd):
        """Silence proactive idle reminders for a specific window HWND in this session."""
        if hwnd:
            self._muted_windows.add(int(hwnd))

    def reset_for_activity(self):
        """Clear stale idle notifications once the user actively resumes interacting."""
        self._dismissed_keys = {k for k in self._dismissed_keys if not str(k).startswith("idle:")}
        self._notified_idle_keys.clear()

    def ingest_foreground(self, payload, *, guidance_active=False, popup_visible=False, now=None):
        """Process a WATCH_FOREGROUND worker snapshot; optionally return a corner popup spec."""
        if not isinstance(payload, dict):
            return None
        now = time.monotonic() if now is None else float(now)
        self._last_now = now
        idle_sec = float(payload.get("idle_seconds") or 0.0)
        self.last_idle_seconds = idle_sec
        if idle_sec < 3.0 and (now - self._last_idle_dismiss_at) >= 5.0:
            self.reset_for_activity()

        if payload.get("is_self") or payload.get("is_desktop"):
            return None

        win = payload.get("window")
        if isinstance(win, dict) and win.get("hwnd"):
            self.last_window = win
            self.last_controls = list(payload.get("quick_controls") or [])
            self.last_error_signal = payload.get("error_signal")
            self.last_scene = classify_window_scene(
                win, self.last_controls, server_scene=payload.get("activity_scene")
            )

        if not self.enabled or guidance_active or popup_visible:
            return None

        hwnd = int((self.last_window or {}).get("hwnd") or 0)
        if hwnd and hwnd in self._muted_windows:
            return None

        scene = self.last_scene or (
            classify_window_scene(self.last_window, self.last_controls)
            if self.last_window is not None
            else dict(scene="unknown", should_bubble=False, reason="")
        )
        scene_kind = str(scene.get("scene") or "unknown").lower()
        is_dialog = bool((self.last_window or {}).get("is_dialog"))

        # 1. Real error / warning popup detected on foreground desktop software
        #    Never fire non-dialog text-matched alerts on leisure, chat, or fullscreen windows.
        err = payload.get("error_signal")
        if isinstance(err, dict) and err.get("key"):
            if not is_dialog and scene_kind in ("leisure", "fullscreen", "communication", "reading"):
                err = None
        if isinstance(err, dict) and err.get("key"):
            key = f"fg_err:{err['key']}"
            if key not in self._dismissed_keys and (now - self._last_popup_at >= 2.0 or key != self._last_popup_key):
                self._last_popup_at = now
                self._last_popup_key = key
                return dict(
                    kind="error",
                    key=key,
                    title=str(err.get("title") or "检测到异常提示"),
                    message=str(err.get("message") or ""),
                    can_guide=True,
                    target_control=err.get("target_control"),
                    target_rect=err.get("target_rect"),
                    window=self.last_window,
                )

        # 2. Prolonged inactivity / stall care prompt ONLY on genuine work scenes
        #    Never nag during leisure/video/game/fullscreen/ambiguous browsing, and never
        #    re-pop during the same idle episode once already notified (even if window title ticks).
        if self.idle_threshold > 0 and idle_sec >= self.idle_threshold and self.last_window is not None:
            if not scene.get("should_bubble"):
                return None
            app_label = str(self.last_window.get("category_label") or "当前软件")
            key = f"idle:{hwnd}"
            if (
                key not in self._dismissed_keys
                and key not in self._notified_idle_keys
                and (now - self._last_popup_at >= 6.0)
            ):
                self._last_popup_at = now
                self._last_popup_key = key
                self._notified_idle_keys.add(key)
                return dict(
                    kind="idle",
                    key=key,
                    hwnd=hwnd,
                    title=f"在「{app_label}」停留了一会儿",
                    message=f"已 {int(idle_sec)} 秒没有操作，遇到卡点了吗？点「引导」直接标出下一步，或展开图标告诉我你想做什么。",
                    can_guide=True,
                    target_control=None,
                    target_rect=None,
                    window=self.last_window,
                )
        return None

    def ingest_excel_error(self, address, error_text, detail_text="", *, guidance_active=False, popup_visible=False, now=None):
        """Trigger a calm corner auto-popup when a new Excel formula error/omission surfaces."""
        if not self.enabled or guidance_active or popup_visible or not address:
            return None
        now = time.monotonic() if now is None else float(now)
        key = f"excel_err:{address}:{error_text}"
        if key in self._dismissed_keys:
            return None
        if key == self._last_popup_key and now - self._last_popup_at < 8.0:
            return None
        self._last_popup_at = now
        self._last_popup_key = key
        msg = detail_text or f"单元格 {address} 当前显示 {error_text or '公式异常'}，需要我标出位置带你修正吗？"
        return dict(
            kind="error",
            key=key,
            title=f"发现 {address} 异常",
            message=msg,
            can_guide=True,
            target_control=None,
            target_rect=None,
            window=None,
        )
