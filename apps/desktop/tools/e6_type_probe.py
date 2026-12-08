"""Author-only type probe in an owned process, matching the product boundary."""
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"src"), str(ROOT/"vendor/baseline/FollowMe/src"), str(ROOT/"tools")]
from followme.contracts import ExcelSnapshot
from followme_local.service import LocalTaskService
from local_authority_worker import dispatch
from local_excel_connector import LocalExcelConnector


def main():
    target = Path(sys.argv[1]).resolve()
    assert target.is_relative_to(ROOT/"evidence") and target.name == "E6-Synthetic-Test.xlsx"
    service = LocalTaskService(LocalExcelConnector())
    try:
        draft = service.propose(goal="核验六类值", requirements="保持真实类型", expected="原值保留",
            workbook=str(target), sheet="类型核验", area="A1:A6", result="A1", persist=False)
        assert not draft["excel_allowed"]
        service.confirm(draft["draft"]["token"])
        wire = dispatch(service, "READ", {})
        proofs = []
        for item, original in zip(wire["snapshots"], service._snapshots, strict=True):
            restored = ExcelSnapshot.model_validate(dict(item, request={**wire["request_context"], **item["request"]}))
            assessment = service.co.assess_evidence(restored)
            proofs.append(dict(snapshot_id=str(original.id), request_id=str(original.request.id),
                original_digest=sha256(original.model_dump_json().encode()).hexdigest(),
                restored_digest=sha256(restored.model_dump_json().encode()).hexdigest(),
                bytes_equal=restored.model_dump_json() == original.model_dump_json(),
                origin=assessment.origin, trusted_excel_source=assessment.trusted_excel_source,
                serialized=item["cells"][0]))
        print(json.dumps(dict(before_confirm_excel_allowed=False, snapshots=proofs), ensure_ascii=True))
    finally:
        service.close()


if __name__ == "__main__":
    main()
