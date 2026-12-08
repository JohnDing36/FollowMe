def handler_class(owner):
    """Build a workbook-only event handler. Never subscribe to the application."""
    class WorkbookEvents:
        def __init__(self):
            self.owner = owner

        def OnSheetSelectionChange(self, Sh, Target):
            if self.owner is not None:
                self.owner.capture("SheetSelectionChange", Sh)

        def OnSheetChange(self, Sh, Target):
            if self.owner is not None:
                self.owner.capture("SheetChange", Sh, Target)

        def OnSheetCalculate(self, Sh):
            if self.owner is not None:
                self.owner.capture("SheetCalculate", Sh)

        def OnDeactivate(self):
            if self.owner is not None:
                self.owner.pause()

        def OnActivate(self):
            if self.owner is not None:
                self.owner.resume()

        def OnBeforeClose(self, Cancel):
            if self.owner is not None:
                self.owner.request_stop("workbook_before_close")
            # Preserve the incoming by-reference cancellation decision.
            return Cancel

    return WorkbookEvents
