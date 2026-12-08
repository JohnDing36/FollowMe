from pathlib import Path
import sys
from types import SimpleNamespace as Obj

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def make_app(name="TestBook"):
    book = Obj(Name=name)
    sheet = Obj(Name="Sheet1", Parent=book)
    app = Obj(ActiveWorkbook=book, ActiveSheet=sheet, EnableEvents=True)
    app.WorksheetFunction = Obj(IsError=lambda cell: cell.is_error)
    app.Selection = cell(sheet, "$C$1", 3.0, "=A1+B1")
    return app


def cell(sheet, address, value, formula=None, error=False, count=1, raw=None):
    return Obj(Parent=sheet, Address=address, CountLarge=count, Value=value,
               Value2=value if raw is None else raw, HasFormula=formula is not None,
               Formula=formula, Text=str(value), is_error=error)


class Runtime:
    def __init__(self, app=None, actions=(), attach_error=None, close_error=None):
        self.app = app if app is not None else make_app()
        self.actions = list(actions)
        self.attach_error = attach_error
        self.close_error = close_error
        self.inits = self.uninits = self.attaches = self.subscribes = self.closes = 0
        self.handler = None

    def initialize(self):
        self.inits += 1

    def uninitialize(self):
        self.uninits += 1

    def get_active(self):
        self.attaches += 1
        if self.attach_error is not None:
            raise self.attach_error
        return self.app

    def with_events(self, book, handlers):
        self.subscribes += 1
        self.handler = handlers()
        def close():
            self.closes += 1
            if self.close_error is not None:
                raise self.close_error
        self.handler.close = close
        return self.handler

    def pump(self):
        if self.actions:
            return self.actions.pop(0)(self.handler, self.app)
        return True
