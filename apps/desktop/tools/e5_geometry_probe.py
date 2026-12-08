"""Author diagnostic only: never part of the product IPC or a value fallback."""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"src"),str(ROOT/"vendor/baseline/FollowMe/src"),str(ROOT/"tools")]
from local_excel_connector import LocalExcelConnector
from followme_local.service import LocalTaskService

target=Path(sys.argv[1]).resolve()
assert target.is_relative_to(ROOT/"evidence") and target.name=="E5-Synthetic-Test.xlsx"
reader=LocalExcelConnector()
service=LocalTaskService(reader)
result={}
try:
    draft=service.propose(goal="合成坐标核验",requirements="B5",expected="精确定位",workbook=str(target),sheet="销售明细",area="B5",result="B5",persist=False)
    service.confirm(draft["draft"]["token"])
    source=service.read()["snapshots"][0]["id"]
    try:
        result["location"]=service.locate(source)
    except Exception as error:
        result["error"]=str(error)
    result["geometry_debug"]=getattr(reader,"_geometry_debug",None)
finally:
    service.close()
print(json.dumps(result,ensure_ascii=True))
