"""Read and press the controls of one program's window through Windows UI Automation.

Nothing here moves the mouse, sends a key, or brings a window to the front. Measured on 2026-12-24 on a page in Chrome,
which TradingView's desktop program is built on:

- A press returns once the request is handed over. That does not prove the page acted on it, and a busy page acts on it
  seconds later, even when the call itself timed out. So a press is sent once and its effect is looked for.
- A window that is covered or minimised answers from an old copy of its page. wake() makes it bring that copy up to
  date a few milliseconds later. answers() proves that the page is alive and that the next reading is current.
- A control kept from an earlier look can have become another button since. So everything is read again before a press.
"""

from __future__ import annotations

import ctypes
import re
import sys
import time
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass, field
from functools import cache, cached_property
from pathlib import PureWindowsPath

if "comtypes" not in sys.modules:
    sys.coinit_flags = 0  # a multithreaded COM apartment for the thread that imports this
import comtypes.client
from comtypes import COMError

# One call to a window that hangs gives up after this many milliseconds. Windows waits 20 seconds by itself.
TIME_LIMIT = 1000

ROLES = {
    50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "edit", 50006: "image", 50007: "listitem", 50008: "list", 50011: "menuitem", 50013: "radio",
    50018: "tablist", 50019: "tab", 50020: "text", 50021: "toolbar", 50026: "group", 50028: "grid", 50029: "cell", 50030: "document", 50032: "window",
    50036: "table",
}
_NUMBERS = {name: number for number, name in ROLES.items()}
# What to look for in a window: its role, and its name or its id when they matter.
Part = tuple[str, str | None, str | None]

# UI Automation's numbers (UIAutomationClient.h).
_DESCENDANTS, _SUBTREE = 4, 7
_TYPE, _NAME, _ENABLED, _ID, _CLASS, _HIDDEN = 30003, 30005, 30010, 30011, 30012, 30022
_IS_CONTROL, _CAN_SELECT, _CAN_TOGGLE, _HAS_VALUE, _VALUE, _READ_ONLY, _SELECTED, _TOGGLED = 30016, 30036, 30041, 30043, 30045, 30046, 30079, 30086
_READ = (_TYPE, _NAME, _ENABLED, _ID, _CLASS, _HIDDEN, _IS_CONTROL, _CAN_SELECT, _CAN_TOGGLE, _HAS_VALUE, _VALUE, _READ_ONLY, _SELECTED, _TOGGLED)
_PATTERNS = {"Invoke": 10000, "Value": 10002, "ExpandCollapse": 10005, "SelectionItem": 10010, "Text": 10014, "Toggle": 10015, "ScrollItem": 10017}
_ACTS = {"Invoke": "Invoke", "Toggle": "Toggle", "SelectionItem": "Select", "ExpandCollapse": "Expand"}
_SWITCHED_OFF, _REPLACED, _TIMED_OUT, _NOT_NOW = 0x80040200, 0x80040201, 0x80131505, 0x80131509


class WindowError(Exception):
    """The window did not do what was asked. Nothing was changed by the step that failed, unless it is Unconfirmed."""


class Unconfirmed(WindowError):
    """It was sent and may still be carried out. Never send it again."""


def plain(text: str | None) -> str:
    """Text with ordinary spaces and minus signs: TradingView writes non-breaking ones."""
    return re.sub(r"\s+", " ", (text or "").replace("\u2212", "-")).strip()


def number(text: str | None) -> float | None:
    """'28,184.00' is 28184.0. None when it is not a number."""
    try:
        return float(re.sub(r"[,\s]", "", plain(text)))
    except ValueError:
        return None


@dataclass(frozen=True)
class Control:
    """One control as it stood when it was read."""

    role: str
    name: str = ""
    id: str = ""
    css: str = ""
    enabled: bool = True
    hidden: bool = False
    value: str | None = None  # None: it holds no text
    read_only: bool = False
    on: bool | None = None  # a switch; None: it is not one
    selected: bool | None = None  # a tab or one of several choices; None: it is not one
    inner: bool = False  # a piece of a control, such as the words inside a button, which are part of its name as well
    depth: int = 0
    element: object = field(default=None, repr=False, compare=False)

    @cached_property
    def words(self) -> set[str]:
        """Its class names without the code each build of the page puts after them."""
        return {word.rsplit("-", 1)[0] for word in self.css.split()}

    @classmethod
    def read(cls, element, depth: int) -> Control:
        get = element.GetCachedPropertyValue
        typed = bool(get(_HAS_VALUE))
        return cls(
            role=ROLES.get(element.CachedControlType, str(element.CachedControlType)), name=plain(element.CachedName), id=element.CachedAutomationId or "",
            css=element.CachedClassName or "", enabled=bool(element.CachedIsEnabled), hidden=bool(element.CachedIsOffscreen),
            value=(get(_VALUE) or "") if typed else None, read_only=typed and bool(get(_READ_ONLY)),
            on=get(_TOGGLED) == 1 if get(_CAN_TOGGLE) else None, selected=bool(get(_SELECTED)) if get(_CAN_SELECT) else None,
            inner=not get(_IS_CONTROL), depth=depth, element=element,
        )


class _Client:
    def __init__(self) -> None:
        self.api = comtypes.client.GetModule("UIAutomationCore.dll")
        self.core = comtypes.client.CreateObject(self.api.CUIAutomation8, interface=self.api.IUIAutomation2)
        self.core.AutoSetFocus = False
        self.core.ConnectionTimeout = self.core.TransactionTimeout = TIME_LIMIT
        self.request = self.core.CreateCacheRequest()
        self.request.TreeScope, self.request.TreeFilter = _SUBTREE, self.core.RawViewCondition
        for name in _READ:
            self.request.AddProperty(name)

    def like(self, part: Part):
        """What a control has to be to be this part."""
        role, name, id_ = part
        wanted = self.core.CreatePropertyCondition(_TYPE, _NUMBERS[role])
        for property_, value in ((_NAME, name), (_ID, id_)):
            if value is not None:
                wanted = self.core.CreateAndCondition(wanted, self.core.CreatePropertyCondition(property_, value))
        return wanted

    def pattern(self, element, name: str):
        unknown = element.GetCurrentPattern(_PATTERNS[name])
        return unknown.QueryInterface(getattr(self.api, f"IUIAutomation{name}Pattern")) if unknown else None


_client = cache(_Client)


def _ask(call: Callable):
    """One call to the window, with its error in words."""
    try:
        return call()
    except COMError as exc:
        code = exc.hresult & 0xFFFFFFFF
        words = {_TIMED_OUT: "The window did not answer in time.", _SWITCHED_OFF: "The control is switched off.", _NOT_NOW: "The control does not take this now."}
        raise WindowError(words.get(code, f"The control or its window is gone ({code:#010x}).")) from exc


_user = ctypes.WinDLL("user32", use_last_error=True)
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_EACH = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user.EnumWindows.argtypes = [_EACH, wintypes.LPARAM]
_user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user.IsWindowVisible.argtypes = _user.IsIconic.argtypes = [wintypes.HWND]
_user.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
_user.GetForegroundWindow.restype = wintypes.HWND
_kernel.OpenProcess.restype = wintypes.HANDLE
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]


def _program(handle: int) -> str:
    """The file name of the program a window belongs to."""
    number_ = wintypes.DWORD()
    _user.GetWindowThreadProcessId(handle, ctypes.byref(number_))
    process = _kernel.OpenProcess(0x1000, False, number_.value)
    if not process:
        return ""
    try:
        size = wintypes.DWORD(1024)
        path = ctypes.create_unicode_buffer(size.value)
        return PureWindowsPath(path.value).name if _kernel.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)) else ""
    finally:
        _kernel.CloseHandle(process)


def windows(program: str, title: Callable[[str], bool]) -> list[AppWindow]:
    """The windows of a program whose title passes the test."""
    found: list[AppWindow] = []

    def look(handle, _):
        if _user.IsWindowVisible(handle) and title(AppWindow(handle).title) and _program(handle).lower() == program.lower():
            found.append(AppWindow(handle))
        return True

    _user.EnumWindows(_EACH(look), 0)
    return found


class AppWindow:
    """One window of another program."""

    def __init__(self, handle: int):
        self.handle = handle
        self._page = None  # the web page inside, known after the first reading
        self._kept: dict[str, list] = {}  # what texts() has found

    @property
    def title(self) -> str:
        """Takes a microsecond and never waits for the window. Empty once the window is closed."""
        text = ctypes.create_unicode_buffer(512)
        _user.GetWindowTextW(self.handle, text, 512)
        return text.value

    @property
    def minimised(self) -> bool:
        return bool(_user.IsIconic(self.handle))

    @property
    def in_front(self) -> bool:
        return _user.GetForegroundWindow() == self.handle

    def restore(self) -> None:
        """Open a minimised window again without making it the one in use. Does not wait for a window that hangs."""
        _user.ShowWindowAsync(self.handle, 4)

    def read(self, *parts: Part) -> list[list[Control]]:
        """For each part, the first control like it with everything inside it, top to bottom, or an empty list. All of them
        come from one walk through the window: looking for each by itself takes as long every time (20 to 60 ms). A part that
        the page replaces in the middle of the walk ends it with a WindowError."""
        return _ask(lambda: self._read(parts))

    def _read(self, parts: tuple[Part, ...]) -> list[list[Control]]:
        client = _client()
        likes = [client.like(part) for part in parts]
        wanted = likes[0]
        for like in likes[1:]:
            wanted = client.core.CreateOrCondition(wanted, like)
        tops = client.core.ElementFromHandle(self.handle).FindAllBuildCache(_DESCENDANTS, wanted, client.request)
        found: list[list[Control]] = [[] for _ in parts]
        for place in range(tops.Length if tops else 0):
            top = tops.GetElement(place)
            first = Control.read(top, 0)
            rows = next((
                rows for rows, (role, name, id_) in zip(found, parts)
                if not rows and first.role == role and name in (None, first.name) and id_ in (None, first.id)
            ), None)
            if rows is not None:
                self._add(top, 0, rows)
            if self._page is None:
                self._page = self._around(top)
        return found

    def _add(self, element, depth: int, rows: list[Control]) -> None:
        rows.append(Control.read(element, depth))
        inside = element.GetCachedChildren()
        for place in range(inside.Length if inside else 0):
            self._add(inside.GetElement(place), depth + 1, rows)

    def texts(self, id_: str) -> list[str]:
        """The words in each control that has this in its id, top to bottom. Finding them takes 60 ms and reading them again
        one, so they are kept until one of them is gone."""
        known = bool(self._kept.get(id_))
        try:
            return _ask(lambda: [self._words(element) for element in self._find(id_)])
        except WindowError:
            self._kept.pop(id_, None)
            return self.texts(id_) if known else []

    def _find(self, id_: str) -> list:
        if not self._kept.get(id_):
            client = _client()
            like = client.core.CreatePropertyConditionEx(_ID, id_, 2)  # 2: the id may go on before and after it
            found = client.core.ElementFromHandle(self.handle).FindAllBuildCache(_DESCENDANTS, like, client.request)
            self._kept[id_] = [found.GetElement(place) for place in range(found.Length if found else 0)]
        if self._page is None and self._kept[id_]:
            self._page = self._around(self._kept[id_][0])
        return self._kept[id_]

    def _words(self, element) -> str:
        rows: list[Control] = []
        self._add(element.BuildUpdatedCache(_client().request), 0, rows)
        return "".join(row.name for row, after in zip(rows, [*rows[1:], rows[0]]) if after.depth <= row.depth)  # those with nothing inside

    @staticmethod
    def _around(element):
        """The web page an element is on."""
        walker = _client().core.ControlViewWalker
        while element and element.CurrentControlType != _NUMBERS["document"]:
            element = walker.GetParentElement(element)
        return element or None

    def act(self, control: Control, first: str = "Invoke", by: float | None = None) -> None:
        """Press a button, turn a switch, choose a tab, or open a section, once. Chrome makes each of these a real click.
        Nothing is pressed when the window answers only after this time."""
        for name in dict.fromkeys((first, *_ACTS)):
            pattern = _ask(lambda name=name: _client().pattern(control.element, name))
            if pattern:
                break
        else:
            raise WindowError(f"{control.name or 'The control'} cannot be pressed.")
        if by is not None and time.monotonic() > by:
            raise WindowError("The window did not answer in time.")
        try:
            getattr(pattern, _ACTS[name])()
        except COMError as exc:
            code = exc.hresult & 0xFFFFFFFF
            if code in (_SWITCHED_OFF, _REPLACED):
                raise WindowError(f"{control.name or 'The control'} was {'switched off' if code == _SWITCHED_OFF else 'replaced'} before it could be pressed.") from exc
            raise Unconfirmed(f"Pressing {control.name or 'the control'} ended with error {code:#010x}.") from exc

    def put(self, control: Control, text: str) -> None:
        """Set the text of a field, as if it was typed. The page hears about it."""
        pattern = _ask(lambda: _client().pattern(control.element, "Value"))
        if pattern is None:
            raise WindowError("The field does not take text.")
        _ask(lambda: pattern.SetValue(text))

    def wake(self) -> bool:
        """Ask the page to bring itself into view. Nothing moves, and the page brings its copy up to date. False when no
        page is known yet: read something first."""
        if self._page is None:
            return False
        try:
            _ask(lambda: _client().pattern(self._page, "ScrollItem").ScrollIntoView())
        except (WindowError, AttributeError):
            self._page = None  # it was loaded anew
        return self._page is not None

    def answers(self, field_: Control, limit: float = 0.5) -> bool:
        """True when the page acts on something now: it selects the text of a field, or clears that selection. Everything
        that changed on the page before that is in the next reading."""
        text = _ask(lambda: _client().pattern(field_.element, "Text"))
        if text is None or not field_.value:
            return False

        def selected() -> str:
            parts = text.GetSelection()
            return parts.GetElement(0).GetText(-1) if parts and parts.Length else ""

        whole = _ask(lambda: text.DocumentRange)
        want = "" if _ask(selected) else field_.value
        if not want:
            _ask(lambda: whole.MoveEndpointByRange(1, whole, 0))
        _ask(whole.Select)
        end = time.perf_counter() + limit
        while time.perf_counter() < end:
            self.wake()
            if bool(_ask(selected)) == bool(want):
                return True
            time.sleep(0.003)
        return False
