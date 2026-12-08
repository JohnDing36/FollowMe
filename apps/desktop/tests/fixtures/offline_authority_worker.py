"""Explicit TEST-ONLY IPC fixture. No product launcher selects this worker."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"src"),str(ROOT/"vendor/baseline/FollowMe/src"),str(ROOT/"tools"),str(ROOT/"tests")]
from local_authority_worker import serve
from followme_local.service import LocalTaskService
from test_local_authority import FakeCells
from test_model_analysis import ModelFixture


class TestCells(FakeCells):
    def foreground(self): return False


if __name__=="__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    fixture=ModelFixture()
    serve(LocalTaskService(TestCells(),model=fixture.model),sys.stdin,sys.stdout)
