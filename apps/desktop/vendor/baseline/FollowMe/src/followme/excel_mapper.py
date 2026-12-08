"""Map already collected plain v0.1 adapter data; never access COM here.

This is an opt-in protocol boundary, not a replacement for the legacy CLI.
"""
from .contracts import CellData, CellRef, ExcelEvent, ExcelSnapshot, ReadRequest, _plain


class ExcelMapper:
    @staticmethod
    def snapshot(request: ReadRequest, *, workbook: str | None = None,
                 sheet: str | None = None, context: dict | None = None,
                 reason: str | None = None) -> ExcelSnapshot:
        return ExcelMapper._snapshot_from_request(ReadRequest.model_validate(request),
            workbook=workbook, sheet=sheet, context=context, reason=reason)

    @staticmethod
    def _snapshot_from_request(request: ReadRequest, *, workbook=None, sheet=None,
                               context=None, reason=None) -> ExcelSnapshot:
        # The coordinator already checked its issued request; the snapshot
        # constructor still validates the nested request and the actual cells.
        _plain(context)
        cells = ()
        if context is not None:
            # Range addresses are explicitly unsupported, never split or fabricated.
            if ":" in context.get("address", "") or "," in context.get("address", ""):
                reason = "Adapter v0.1 does not support multi-cell reads"
            else:
                ref = CellRef(workbook=workbook, sheet=sheet, address=context["address"])
                cells = (CellData(ref=ref, **{k: v for k, v in context.items()
                                            if k != "address"}),)
        complete = {cell.ref for cell in cells} == set(request.cells)
        status = "complete" if complete else "partial" if cells else "unsupported"
        return ExcelSnapshot(request=request, cells=cells, completeness=status,
                             reason=None if complete else reason or
                             "Adapter v0.1 supplies at most one observed cell; remaining cells unread")

    @classmethod
    def event(cls, raw: dict, request: ReadRequest) -> ExcelEvent:
        _plain(raw)
        request = ReadRequest.model_validate(request)
        snapshot = None
        if raw.get("context") is not None or raw["event"] == "Skipped":
            snapshot = cls.snapshot(request, workbook=raw.get("workbook_name"),
                                    sheet=raw.get("sheet_name"), context=raw.get("context"),
                                    reason=raw.get("reason"))
        return ExcelEvent(request=request, session_id=raw["session_id"], sequence=raw["sequence"],
                          captured_at=raw["captured_at"], event=raw["event"],
                          state=raw["state"], context_role=raw.get("context_role"),
                          snapshot=snapshot, source_event=raw.get("source_event"),
                          reason=raw.get("reason"), previous_value=raw.get("previous_value"),
                          value_changed=raw.get("value_changed"),
                          workbook_name=raw.get("workbook_name"),
                          cleanup_succeeded=raw.get("cleanup_succeeded"),
                          details=raw.get("details"))

    @staticmethod
    def start_monitoring(request: ReadRequest, start, *, coordinator):
        """Schedule a monitor through authority; callback(request, stop_event).

        Callback must return promptly. Every later read requires a fresh issued
        request and coordinator.execute_read(), never a direct legacy COM read.
        """
        return coordinator.start_monitoring(request, start)
