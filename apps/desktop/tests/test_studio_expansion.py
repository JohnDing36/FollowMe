"""Regression & feature tests for UI polish, bug fixes, and multi-app/document expansion."""
from concurrent.futures import Future
import json
from pathlib import Path
import zipfile

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from followme_local.document_studio import ask_document, inspect_document, review_document
from followme_local.model_client import CHAT_SYSTEM
from followme_local.service import LocalTaskService
from followme_local.universal_guide import ask_universal, plan_universal_guidance
from followme_ui.e18_ui import apply_theme, toggle_theme
from followme_ui.local_setup import TaskSetupWindow
from test_e19_follow_along import E19Client, finish
from test_local_authority import FakeCells
from test_local_setup_gui import wait
from test_model_analysis import service_with_model
from tools.local_authority_worker import dispatch


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def _make_docx(path: Path, paragraphs: list[str]):
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", xml)


def _make_pptx(path: Path, slides: list[list[str]]):
    with zipfile.ZipFile(path, "w") as zf:
        for idx, texts in enumerate(slides, 1):
            runs = "".join(f"<a:t>{t}</a:t>" for t in texts)
            xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
                ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                f"<p:cSld><p:spTree>{runs}</p:spTree></p:cSld></p:sld>"
            )
            zf.writestr(f"ppt/slides/slide{idx}.xml", xml)


def test_chat_system_prompt_requires_verbatim_uuid_evidence_ids():
    assert "UUID" in CHAT_SYSTEM
    assert "严禁填写单元格地址" in CHAT_SYSTEM


def test_document_studio_inspects_docx_pptx_csv_json_markdown_and_python(tmp_path):
    docx_file = tmp_path / "report.docx"
    _make_docx(docx_file, ["项目背景", "本方案 TODO 待补充数据来源"])
    docx_res = inspect_document(docx_file)
    assert docx_res["kind"] == "word"
    assert any("占位符" in f["issue"] for f in docx_res["findings"])

    pptx_file = tmp_path / "deck.pptx"
    _make_pptx(pptx_file, [["华为 ICT 创新赛答辩", "FollowMe 全场景工作伙伴"], []])
    pptx_res = inspect_document(pptx_file)
    assert pptx_res["kind"] == "ppt"
    assert len(pptx_res["outline"]) == 2
    assert any("未检测到文字" in f["issue"] for f in pptx_res["findings"])

    csv_file = tmp_path / "sales.csv"
    csv_file.write_text("月份,销售额\n1月,12000\n2月,9800,多余列\n", encoding="utf-8")
    csv_res = inspect_document(csv_file)
    assert csv_res["kind"] == "csv"
    assert any("列数与表头不一致" in f["issue"] for f in csv_res["findings"])

    bad_json = tmp_path / "broken.json"
    bad_json.write_text('{"a": 1, }', encoding="utf-8")
    json_res = inspect_document(bad_json)
    assert any("JSON 语法错误" in f["issue"] for f in json_res["findings"])

    py_file = tmp_path / "sample.py"
    py_file.write_text("def run():\n    try:\n        return 1\n    except:\n        pass  # TODO fix\n", encoding="utf-8")
    py_res = inspect_document(py_file)
    assert any("def run()" in o for o in py_res["outline"])
    assert any("裸 except" in f["issue"] for f in py_res["findings"])

    review = review_document(py_file, "检查代码隐患", allow_cloud=False)
    assert review["source"] == "LOCAL" and review["steps"]
    ans = ask_document(py_file, "检查代码", "TODO", allow_cloud=False)
    assert "TODO" in ans["answer"]


def test_universal_guide_local_planner_matches_bilingual_controls():
    win = dict(hwnd=101, title="文档1 - Word", process="WINWORD.EXE", category="word", category_label="Word 文档")
    controls = [
        dict(name="文件", control_type="TabItem", control_type_zh="选项卡", rect=[0, 0, 50, 30], enabled=True),
        dict(name="插入", control_type="TabItem", control_type_zh="选项卡", rect=[50, 0, 100, 30], enabled=True),
        dict(name="导出", control_type="MenuItem", control_type_zh="菜单项", rect=[10, 80, 90, 110], enabled=True),
    ]
    plan = plan_universal_guidance("帮我导出成 PDF 文件", win, controls, allow_cloud=False)
    assert plan["source"] == "LOCAL"
    assert any(step["target_control"] == "导出" for step in plan["steps"])
    qa = ask_universal("导出 PDF", win, controls, "哪里可以导出？", allow_cloud=False)
    assert "导出" in qa["answer"]


def test_worker_dispatch_supports_document_studio_ops(tmp_path):
    md_file = tmp_path / "notes.md"
    md_file.write_text("# 标题\n\n这里有空链接 []() 和 TODO\n", encoding="utf-8")
    service = LocalTaskService(FakeCells())
    inspected = dispatch(service, "INSPECT_DOCUMENT", {"path": str(md_file)})
    assert inspected["kind"] == "markdown"
    assert any("空 Markdown 链接" in f["issue"] for f in inspected["findings"])
    reviewed = dispatch(service, "REVIEW_DOCUMENT", {"path": str(md_file), "goal": "检查文档问题", "allow_cloud": False})
    assert reviewed["steps"]


def test_ui_theme_switch_smooth_navigation_and_studio_pages(app, tmp_path):
    md_file = tmp_path / "demo.md"
    md_file.write_text("# FollowMe 演示\n\n- TODO 补充总结\n", encoding="utf-8")
    service = LocalTaskService(FakeCells())

    class StudioClient(E19Client):
        def request(self, op, params=None):
            if op == "LIST_WINDOWS":
                f = Future()
                f.set_result({"windows": [
                    dict(hwnd=999, title="示例浏览器 - Edge", process="msedge.exe",
                         category="browser", category_label="浏览器", minimized=False, rect=[0, 0, 800, 600])
                ]})
                return f
            if op in ("INSPECT_DOCUMENT", "REVIEW_DOCUMENT", "ASK_DOCUMENT"):
                f = Future()
                f.set_result(dispatch(self.service, op, params))
                return f
            return super().request(op, params)

    window = TaskSetupWindow(StudioClient(service, tmp_path / "book.xlsx"), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        # Theme switching propagates cleanly to dialogs and floating companion
        window.show_floating()
        window.show_chat()
        window.show_settings()
        toggle_theme(window)
        assert window._ui_theme == "dark"
        assert window._floating._theme == "dark"
        apply_theme(window, "light")
        assert window._ui_theme == "light"
        window._chat.close()
        window._settings.close()
        window._floating.hide()

        # Navigate seamlessly to Universal Desktop Guide & Document Studio
        window.fields["goal"].setText("帮我检查这份 Markdown 文档")
        window.e18_mode_buttons["universal"].click()
        wait(lambda: window.universal_guide_page.window_list.count() == 1)
        assert window.e18_stack.currentWidget() is window.universal_guide_page
        assert "Markdown" in window.universal_guide_page.goal_input.toPlainText()

        window.e18_nav["document"].click()
        QTest.qWait(40)
        assert window.e18_stack.currentWidget() is window.document_studio_page
        window.document_studio_page._file_path = str(md_file)
        window.document_studio_page.read_consent.setChecked(True)
        window.document_studio_page.review_btn.click()
        wait(lambda: not window.document_studio_page._busy and "本地结构巡检" in window.document_studio_page.plan_view.toPlainText())
        assert "待办标记" in window.document_studio_page.findings_view.toPlainText()
    finally:
        finish(window)


def test_queued_question_during_background_read_sends_after_read(app, tmp_path):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    from test_local_setup_gui import FakeClient
    window = TaskSetupWindow(FakeClient(service), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window._call("READ")
        wait(lambda: not window._busy)
        window._e19_follow = True
        window._background_read = True
        assert window.submit_question("B5 公式对吗？") is True
        assert window._queued_question == "B5 公式对吗？"
        assert len(fixture.calls) == 0
        window._after_observation({})
        wait(lambda: not window._busy and len(fixture.calls) == 1)
        assert window._queued_question is None
        assert any("B5 公式对吗" in m for m in window._chat_messages)
    finally:
        finish(window)
