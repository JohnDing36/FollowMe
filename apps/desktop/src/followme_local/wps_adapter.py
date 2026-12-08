"""WPS Office (WPS 文字 / WPS 表格 / WPS 演示) adapter & Writer inspection.

Lives strictly inside followme_local (worker side). Never imported by followme_ui.
Combines UIA inspection (`inspect_window_controls`) with read-only
`KWPS.Application` / `WPS.Application` COM metadata when available, and falls
back gracefully to UIA-only inspection when COM is unavailable.
"""
from __future__ import annotations

import os
from typing import Any, Callable

_WPS_PROCESSES: dict[str, tuple[str, str]] = {
    "et.exe": ("wps_et", "WPS 表格"),
    "wps.exe": ("wps_writer", "WPS 文字"),
    "wpp.exe": ("wps_wpp", "WPS 演示"),
}

_WRITER_HINT_RULES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (
        ("输出为pdf", "导出为pdf", "pdf", "导出"),
        "导出 PDF",
        "可通过「文件 → 输出为 PDF」或工具栏快捷按钮生成 PDF 文件。",
    ),
    (
        ("自动目录", "目录", "引用"),
        "更新/插入目录",
        "在「引用 → 目录 / 自动目录」可一键生成或更新章节页码。",
    ),
    (
        ("修订", "批注", "审阅"),
        "审阅修订与批注",
        "在「审阅」选项卡可切换修订跟踪、查看或关闭批注。",
    ),
    (
        ("字数统计", "字数"),
        "核对字数统计",
        "在「审阅 → 字数统计」或底部状态栏可核验正文与标点字数。",
    ),
)


def classify_wps_app(window_info: dict[str, Any] | None) -> str | None:
    if not isinstance(window_info, dict):
        return None
    proc = str(window_info.get("process") or "").strip().lower()
    if proc in _WPS_PROCESSES:
        return _WPS_PROCESSES[proc][0]
    title = str(window_info.get("title") or "").strip().lower()
    if "wps 表格" in title or "wps spreadsheets" in title:
        return "wps_et"
    if "wps 文字" in title or "wps writer" in title or "wps 办公" in title:
        return "wps_writer"
    if "wps 演示" in title or "wps presentation" in title:
        return "wps_wpp"
    return None


def is_wps_window(window_info: dict[str, Any] | None) -> bool:
    return classify_wps_app(window_info) is not None


def _default_writer_com_getter() -> tuple[Any, str] | None:
    try:
        import win32com.client
    except Exception:
        return None

    for progid in ("KWPS.Application", "WPS.Application"):
        try:
            app = win32com.client.GetActiveObject(progid)
            if app is not None:
                return app, progid
        except Exception:
            continue
    return None


def _extract_writer_com_metadata(app: Any, progid: str) -> dict[str, Any]:
    if app is None:
        return {"com_available": False, "com_progid": ""}
    doc = getattr(app, "ActiveDocument", None)
    if doc is None:
        return {
            "com_available": True,
            "com_progid": progid,
            "has_active_document": False,
            "document_name": "",
            "saved": None,
            "read_only": None,
            "page_count": None,
            "word_count": None,
        }

    raw_name = ""
    try:
        raw_name = str(getattr(doc, "Name", "") or "")
    except Exception:
        raw_name = ""
    if not raw_name:
        try:
            full = str(getattr(doc, "FullName", "") or "")
            raw_name = os.path.basename(full) if full else ""
        except Exception:
            raw_name = ""

    saved = None
    try:
        val = getattr(doc, "Saved", None)
        if isinstance(val, bool):
            saved = val
    except Exception:
        saved = None

    read_only = None
    try:
        val = getattr(doc, "ReadOnly", None)
        if isinstance(val, bool):
            read_only = val
    except Exception:
        read_only = None

    page_count = None
    word_count = None
    try:
        # ComputeStatistics(2)=wdStatisticPages, ComputeStatistics(0)=wdStatisticWords
        comp = getattr(doc, "ComputeStatistics", None)
        if callable(comp):
            page_count = int(comp(2))
            word_count = int(comp(0))
    except Exception:
        pass

    return {
        "com_available": True,
        "com_progid": progid,
        "has_active_document": True,
        "document_name": raw_name[:120],
        "saved": saved,
        "read_only": read_only,
        "page_count": page_count,
        "word_count": word_count,
    }


def _norm_label(text: str) -> str:
    return "".join(str(text or "").casefold().split())


def _build_writer_hints(controls: list[dict[str, Any]], com_meta: dict[str, Any]) -> list[dict[str, str]]:
    hints: list[dict[str, str]] = []
    names = [str(c.get("name") or "") for c in controls if isinstance(c, dict)]
    lowered = [(n, _norm_label(n)) for n in names if n]

    for keywords, title, text in _WRITER_HINT_RULES:
        norm_kws = tuple(_norm_label(kw) for kw in keywords)
        matched_ctrl = next(
            (orig for orig, low in lowered if any(kw in low for kw in norm_kws)),
            None,
        )
        if matched_ctrl is not None:
            hints.append(
                {
                    "title": title,
                    "instruction": text,
                    "target_control": matched_ctrl,
                }
            )

    if com_meta.get("read_only") is True:
        hints.insert(
            0,
            {
                "title": "文档当前为只读",
                "instruction": "WPS 文档处于只读模式，如需修改请先另存为本地可写副本。",
                "target_control": "",
            },
        )
    elif com_meta.get("saved") is False:
        hints.append(
            {
                "title": "存在未保存更改",
                "instruction": "当前文档有未保存修改，导出或提交前请先手动保存（Ctrl+S）。",
                "target_control": next((orig for orig, low in lowered if "保存" in low or "save" in low), ""),
            }
        )

    if not hints:
        hints.append(
            {
                "title": "WPS 文字操作提示",
                "instruction": "已连接 WPS 文字窗口，可在上方输入「输出为PDF」「自动目录」或「修订」获取精准高亮指引。",
                "target_control": names[0] if names else "",
            }
        )
    return hints[:5]


class WpsWriterAdapter:
    """Read-only inspector & guidance adapter for WPS Writer (`wps.exe`)."""

    @staticmethod
    def is_wps_window(window_info: dict[str, Any] | None) -> bool:
        return is_wps_window(window_info)

    @staticmethod
    def classify_app(window_info: dict[str, Any] | None) -> str | None:
        return classify_wps_app(window_info)

    def inspect_writer(
        self,
        hwnd: int,
        *,
        com_getter: Callable[[], tuple[Any, str] | None] | None = None,
        uia_inspector: Callable[[int], dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if uia_inspector is None:
            from .universal_guide import inspect_window_controls
            uia_inspector = inspect_window_controls

        inspected = uia_inspector(int(hwnd))
        window_info = dict(inspected.get("window") or {})
        controls = list(inspected.get("controls") or [])

        com_meta: dict[str, Any] = {"com_available": False, "com_progid": ""}
        if com_getter is None:
            pythoncom = None
            initialized = False
            try:
                import pythoncom as _pythoncom

                pythoncom = _pythoncom
                try:
                    pythoncom.CoInitialize()
                    initialized = True
                except Exception:
                    initialized = False
            except Exception:
                pythoncom = None

            acquired = None
            app = None
            try:
                acquired = _default_writer_com_getter()
                if isinstance(acquired, tuple) and len(acquired) == 2:
                    app, progid = acquired
                    com_meta = _extract_writer_com_metadata(app, str(progid or ""))
                elif acquired is not None:
                    com_meta = _extract_writer_com_metadata(acquired, "KWPS.Application")
            except Exception:
                com_meta = {"com_available": False, "com_progid": ""}
            finally:
                acquired = None
                app = None
                if initialized and pythoncom is not None:
                    try:
                        pythoncom.CoUninitialize()
                    except Exception:
                        pass
        else:
            try:
                acquired = com_getter()
                if isinstance(acquired, tuple) and len(acquired) == 2:
                    app, progid = acquired
                    com_meta = _extract_writer_com_metadata(app, str(progid or ""))
                elif acquired is not None:
                    com_meta = _extract_writer_com_metadata(acquired, "KWPS.Application")
            except Exception:
                com_meta = {"com_available": False, "com_progid": ""}

        wps_app = classify_wps_app(window_info) or ("wps_writer" if com_meta.get("com_available") else "unknown")
        source = "COM_AND_UIA" if com_meta.get("com_available") else "UIA_ONLY"
        hints = _build_writer_hints(controls, com_meta)

        return {
            "hwnd": int(window_info.get("hwnd") or hwnd),
            "wps_app": wps_app,
            "is_wps": is_wps_window(window_info) or bool(com_meta.get("com_available")),
            "source": source,
            "window": window_info,
            "controls": controls,
            "com_metadata": com_meta,
            "hints": hints,
            "note": inspected.get("note") or "",
        }


def inspect_wps_writer(
    hwnd: int,
    *,
    com_getter: Callable[[], tuple[Any, str] | None] | None = None,
    uia_inspector: Callable[[int], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return WpsWriterAdapter().inspect_writer(
        hwnd,
        com_getter=com_getter,
        uia_inspector=uia_inspector,
    )
