"""Author test: offscreen Qt + real private pipe + explicit offline fixtures.

Never touches the Windows desktop, COM, Excel, live credentials or a provider.
"""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QElapsedTimer,QCoreApplication,QEvent
from PySide6.QtTest import QTest
from PySide6.QtGui import QFontDatabase,QFont
from followme_ui.local_setup import TaskSetupWindow
from followme_ui.application.task_client import LocalTaskClient


def main():
    out=ROOT/"evidence/e6-offline-ui"
    out.mkdir(parents=True,exist_ok=True)
    app=QApplication([])
    assert app.platformName()=="offscreen"
    font_id=QFontDatabase.addApplicationFont("C:/Windows/Fonts/msyh.ttc")
    assert font_id>=0,"Installed CJK font required for the author preview"
    app.setFont(QFont(QFontDatabase.applicationFontFamilies(font_id)[0],10))
    app.setQuitOnLastWindowClosed(False)
    client=LocalTaskClient(sys.executable,ROOT)
    client._transport.worker=ROOT/"tests/fixtures/offline_authority_worker.py"
    window=TaskSetupWindow(client,ROOT)
    window.show()
    checks=[]
    def wait(predicate):
        timer=QElapsedTimer(); timer.start()
        while not predicate() and timer.elapsed()<10000: QTest.qWait(10)
        assert predicate(),window.status.text()
    def check(name,passed):
        checks.append(dict(name=name,passed=bool(passed)))
        assert passed,name
    pid=None
    try:
        wait(lambda:not window._busy)
        window._sample()
        window.buttons["propose"].click(); wait(lambda:not window._busy)
        window.buttons["confirm"].click(); wait(lambda:not window._busy)
        window.buttons["read"].click(); wait(lambda:not window._busy)
        check("read_does_not_grant_cloud",not window._state["cloud_allowed"] and window.table.rowCount()==4)
        window.cloud_consent.setChecked(True)
        window.buttons["grant_cloud"].click(); wait(lambda:not window._busy)
        check("cloud_permission_invalidates_old_observations",window._state["cloud_allowed"] and window.table.rowCount()==0)
        window.buttons["read"].click(); wait(lambda:not window._busy)
        window.buttons["analyze"].click(); wait(lambda:window._advice is not None)
        check("offline_source_explicit",window._advice["analysis_source"]=="OFFLINE_TEST" and "离线测试" in window.ai_panel.toPlainText())
        window.buttons["hint"].click()
        check("hint_has_no_overlay",not window.guide.active and "离线测试" in window.ai_panel.toPlainText())
        window.buttons["next_step"].click()
        check("guide_binds_to_selected_evidence",window.guide.active and window.guide._address=="B5" and "离线测试" in window.ai_panel.toPlainText())
        window.grab().save(str(out/"e6-offline-ai-wiring.png"))
        check("gui_import_boundary",not {"followme","followme_local","pythoncom","win32com"}.intersection(sys.modules))
        window.buttons["revoke_cloud"].click(); wait(lambda:not window._busy)
        check("revoke_clears_advice_and_overlay",not window._state["cloud_allowed"] and not window.guide.active and window._advice is None)
        pid=client._transport._process
    finally:
        window.close(); wait(lambda:window._closed)
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    check("owned_worker_exit_confirmed",pid is not None and pid.poll()==0)
    result=dict(author_only=True,platform=app.platformName(),model_calls=0,excel_reads=0,
        fixture_HTTP_responses=True,production_worker=False,checks=checks,completed=True)
    (out/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result))


if __name__=="__main__": main()
