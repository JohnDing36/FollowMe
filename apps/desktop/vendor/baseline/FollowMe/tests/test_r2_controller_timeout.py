"""Controller session validation must finish before any lifecycle side effect."""
import math
from threading import Event, TIMEOUT_MAX
from unittest.mock import Mock, patch

import pytest

from followme import cli
from followme.controller import Controller
from followme.excel_client import ExcelConnection
from followme.models import State
from followme.task_coordinator import _check_timeout
from support import Runtime
from test_r1_timeout import authority_state
from test_task_coordinator import system, issue, read


HOOKS = []


def forbidden(name):
    def hook(*args):
        HOOKS.append(name)
        raise AssertionError("Caller hook executed: " + name)
    return hook


class HostileNumber:
    __eq__ = forbidden("eq")
    __lt__ = forbidden("lt")
    __le__ = forbidden("le")
    __gt__ = forbidden("gt")
    __ge__ = forbidden("ge")
    __float__ = forbidden("float")
    __int__ = forbidden("int")
    __index__ = forbidden("index")
    __bool__ = forbidden("bool")


class IntMask(type):
    def __eq__(cls, other):
        HOOKS.append("int metaclass eq")
        return other is int


class FloatMask(type):
    def __eq__(cls, other):
        HOOKS.append("float metaclass eq")
        return other is float


class MaskedInt(int, metaclass=IntMask):
    pass


class MaskedFloat(float, metaclass=FloatMask):
    pass


class IntSubclass(int):
    __int__ = forbidden("int subclass conversion")


class FloatSubclass(float):
    __float__ = forbidden("float subclass conversion")


INVALID = [
    pytest.param(True, id="true"), pytest.param(False, id="false"),
    pytest.param(None, id="none"), pytest.param(0, id="zero-int"),
    pytest.param(0.0, id="zero-float"), pytest.param(-0.0, id="negative-zero"),
    pytest.param(-1, id="negative-int"), pytest.param(-0.01, id="negative-float"),
    pytest.param(math.nan, id="nan"), pytest.param(math.inf, id="positive-infinity"),
    pytest.param(-math.inf, id="negative-infinity"),
    pytest.param(math.nextafter(TIMEOUT_MAX, math.inf), id="above-float"),
    pytest.param(int(TIMEOUT_MAX) + 1, id="above-int"),
    pytest.param(10**10000, id="huge-int"),
    pytest.param(IntSubclass(1), id="int-subclass"),
    pytest.param(FloatSubclass(1), id="float-subclass"),
    pytest.param(MaskedInt(1), id="masked-int"),
    pytest.param(MaskedFloat(1), id="masked-float"),
    pytest.param(HostileNumber(), id="hostile-hooks"),
    pytest.param("1", id="text"),
]


@pytest.mark.parametrize("timeout", INVALID)
@pytest.mark.parametrize("initial_state", [State.IDLE, State.LISTENING, State.PAUSED])
def test_r2_invalid_session_timeout_has_zero_side_effects(timeout, initial_state):
    runtime = Runtime()
    connection = ExcelConnection(runtime)
    output = Mock()
    controller = Controller(connection, output)
    controller.state = initial_state
    sentinel = object()
    controller.cache["existing"] = sentinel
    controller.current_context = sentinel
    co, tid, *_ = system()
    q = issue(co, tid)
    event = co.stop_event(q)
    if initial_state == State.PAUSED:
        event.set()  # Existing cancellation must not be cleared either.
    before_authority = authority_state(co, tid)
    before_controller = (dict(vars(controller)), tuple(controller.cache.items()))
    before_connection = dict(vars(connection))
    before_runtime = dict(vars(runtime))
    HOOKS.clear()
    with patch.object(connection, "open") as opened, \
         patch.object(connection, "subscribe") as subscribed, \
         patch.object(connection, "read_context") as captured, \
         patch.object(connection, "pump") as pumped, \
         patch.object(connection, "close") as closed, \
         patch("followme.excel_client.PyWin32Runtime") as com_factory, \
         patch("followme.cli.ExcelConnection") as connection_factory, \
         patch("followme.controller.time.monotonic") as clock, \
         patch("followme.controller.time.sleep") as slept, \
         patch("followme.task_coordinator.Event") as event_factory:
        with pytest.raises(ValueError):
            controller.run("TestBook", timeout=timeout)
        for spy in [opened, subscribed, captured, pumped, closed, com_factory,
                    connection_factory, clock, slept, event_factory, output]:
            spy.assert_not_called()
    assert HOOKS == []
    assert (dict(vars(controller)), tuple(controller.cache.items())) == before_controller
    assert vars(connection) == before_connection
    assert vars(runtime) == before_runtime
    assert authority_state(co, tid) == before_authority
    assert event.is_set() == (initial_state == State.PAUSED)
    if initial_state != State.PAUSED:
        assert co.execute_read(q, read).cells  # Gate and ticket still usable.


@pytest.mark.parametrize("timeout", INVALID)
def test_r2_invalid_timeout_does_not_even_access_controller_attributes(timeout):
    class Untouchable:
        def __getattribute__(self, name):
            raise AssertionError("Controller accessed before timeout rejection: " + name)
    HOOKS.clear()
    with pytest.raises(ValueError):
        Controller.run(Untouchable(), "TestBook", timeout)
    assert HOOKS == []


@pytest.mark.parametrize("timeout", [1, 0.01, math.nextafter(0.0, math.inf), int(TIMEOUT_MAX), TIMEOUT_MAX])
def test_r2_valid_timeout_preserves_real_controller_connection_lifecycle(timeout):
    runtime = Runtime()
    events = []
    controller = Controller(ExcelConnection(runtime), events.append)
    # Deterministic time: first check remains before the positive deadline.
    # Fake runtime then reports message-loop quit, never sleeps or attaches COM.
    with patch("followme.controller.time.monotonic", return_value=0), \
         patch("followme.controller.time.sleep") as slept:
        assert controller.run("TestBook", timeout) == 0
    slept.assert_not_called()
    assert controller.state == State.STOPPED
    assert (runtime.inits, runtime.attaches, runtime.subscribes, runtime.closes, runtime.uninits) == (1, 1, 1, 1, 1)
    assert [e["event"] for e in events] == ["Started", "InitialSelection", "StopRequested", "Stopped"]
    assert events[1]["context"]["address"] == "$C$1"
    assert controller.cleanup_succeeded


@pytest.mark.parametrize("seconds", [None, "1", "0.25", "3600"])
def test_r2_cli_legal_arguments_use_unchanged_controller(seconds):
    runtime = Runtime()
    connection = ExcelConnection(runtime)
    args = ["--workbook", "TestBook"]
    if seconds is not None:
        args += ["--seconds", seconds]
    with patch("followme.cli.ExcelConnection", return_value=connection) as factory, \
         patch("followme.controller.time.monotonic", return_value=0), \
         patch("builtins.print"):
        assert cli.main(args) == 0
    factory.assert_called_once_with()
    assert runtime.inits == runtime.uninits == runtime.closes == 1


@pytest.mark.parametrize("seconds", ["nan", "inf", "-inf", "0", "-1", "3600.01"])
def test_r2_cli_rejects_before_connection_or_controller_construction(seconds):
    with patch("followme.cli.ExcelConnection") as connection, \
         patch("followme.cli.Controller") as controller:
        with pytest.raises(SystemExit) as error:
            cli.main(["--workbook", "TestBook", "--seconds=" + seconds])
        assert error.value.code == 2
    connection.assert_not_called()
    controller.assert_not_called()


def test_r2_run_delegates_to_same_r1_validator_and_does_not_change_wait_policy():
    controller = Controller(Mock(), Mock())
    with patch("followme.controller._check_timeout", wraps=_check_timeout) as validator:
        with pytest.raises(ValueError):
            controller.run("TestBook", None)
        validator.assert_called_once_with(None)
    assert _check_timeout(None) is None
    assert _check_timeout(0) is None
