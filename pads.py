"""Reads a controller on Windows using only the standard library.

PlayStation pads are read as raw HID, Xbox pads through XInput. Both keep working
while the game has focus, and both only listen: nothing is sent to the pad or game.
"""
import ctypes
import threading
import time
from ctypes import wintypes as w

from engine import Sample

SONY = 0x054C
DUALSENSE = {0x0CE6: "DualSense", 0x0DF2: "DualSense Edge"}
DUALSHOCK = {0x05C4: "DualShock 4", 0x09CC: "DualShock 4"}

PS_NAMES = {"south": "Cross", "east": "Circle", "west": "Square", "north": "Triangle",
            "l1": "L1", "r1": "R1", "l2": "L2", "r2": "R2", "l3": "L3", "r3": "R3",
            "up": "D-pad up", "down": "D-pad down", "left": "D-pad left", "right": "D-pad right"}
XBOX_NAMES = {**PS_NAMES, "south": "A", "east": "B", "west": "X", "north": "Y",
              "l1": "LB", "r1": "RB", "l2": "LT", "r2": "RT", "l3": "LS", "r3": "RS"}

HAT = [("up",), ("up", "right"), ("right",), ("right", "down"), ("down",),
       ("down", "left"), ("left",), ("left", "up")]


def _axis(v):
    return max(-1.0, min(1.0, (v - 128) / 127))


def _ps_buttons(b0, b1, l2, r2):
    out = set(HAT[b0 & 15]) if (b0 & 15) < 8 else set()
    for bit, name in ((0x10, "west"), (0x20, "south"), (0x40, "east"), (0x80, "north")):
        if b0 & bit:
            out.add(name)
    for bit, name in ((1, "l1"), (2, "r1"), (0x40, "l3"), (0x80, "r3")):
        if b1 & bit:
            out.add(name)
    if l2 > 60:
        out.add("l2")
    if r2 > 60:
        out.add("r2")
    return frozenset(out)


def parse_ps(data, pid, report_len):
    """Returns (x, y, buttons) from one HID report, or None if it isn't an input report."""
    rid = data[0]
    if pid in DUALSENSE and (rid == 0x31 or (rid == 0x01 and report_len == 64)):
        o = 2 if rid == 0x31 else 1          # Bluetooth full reports have one extra byte
        lx, ly, l2, r2, b0, b1 = (data[o + i] for i in (0, 1, 4, 5, 7, 8))
    elif rid in (0x01, 0x11):                # DualShock 4, or a DualSense in simple Bluetooth mode
        o = 3 if rid == 0x11 else 1
        lx, ly, b0, b1, l2, r2 = (data[o + i] for i in (0, 1, 4, 5, 7, 8))
    else:
        return None
    return _axis(lx), -_axis(ly), _ps_buttons(b0, b1, l2, r2)


# --- raw HID -----------------------------------------------------------------

class GUID(ctypes.Structure):
    _fields_ = [("a", w.DWORD), ("b", w.WORD), ("c", w.WORD), ("d", ctypes.c_ubyte * 8)]


class IfaceData(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("guid", GUID), ("flags", w.DWORD),
                ("reserved", ctypes.c_size_t)]


class Attributes(ctypes.Structure):
    _fields_ = [("size", w.ULONG), ("vid", w.USHORT), ("pid", w.USHORT), ("ver", w.USHORT)]


k32 = ctypes.WinDLL("kernel32", use_last_error=True)
hid = ctypes.WinDLL("hid")
setup = ctypes.WinDLL("setupapi", use_last_error=True)

k32.CreateFileW.restype = w.HANDLE
k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
k32.ReadFile.argtypes = [w.HANDLE, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD), w.LPVOID]
k32.CloseHandle.argtypes = [w.HANDLE]
hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
hid.HidD_GetAttributes.argtypes = [w.HANDLE, ctypes.POINTER(Attributes)]
hid.HidD_GetPreparsedData.argtypes = [w.HANDLE, ctypes.POINTER(w.LPVOID)]
hid.HidD_FreePreparsedData.argtypes = [w.LPVOID]
hid.HidP_GetCaps.argtypes = [w.LPVOID, w.LPVOID]
setup.SetupDiGetClassDevsW.restype = w.HANDLE
setup.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), w.LPCWSTR, w.HWND, w.DWORD]
setup.SetupDiEnumDeviceInterfaces.argtypes = [w.HANDLE, w.LPVOID, ctypes.POINTER(GUID), w.DWORD,
                                              ctypes.POINTER(IfaceData)]
setup.SetupDiGetDeviceInterfaceDetailW.argtypes = [w.HANDLE, ctypes.POINTER(IfaceData), w.LPVOID,
                                                   w.DWORD, ctypes.POINTER(w.DWORD), w.LPVOID]
setup.SetupDiDestroyDeviceInfoList.argtypes = [w.HANDLE]
INVALID = w.HANDLE(-1).value


def _open(path, access):
    h = k32.CreateFileW(path, access, 3, None, 3, 0, None)  # shared read/write, existing
    return None if h in (None, INVALID) else h


def _hid_paths():
    guid = GUID()
    hid.HidD_GetHidGuid(ctypes.byref(guid))
    devs = setup.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, 0x12)
    if devs in (None, INVALID):
        return
    try:
        i = 0
        while True:
            data = IfaceData(cbSize=ctypes.sizeof(IfaceData))
            if not setup.SetupDiEnumDeviceInterfaces(devs, None, ctypes.byref(guid), i,
                                                     ctypes.byref(data)):
                return
            i += 1
            need = w.DWORD()
            setup.SetupDiGetDeviceInterfaceDetailW(devs, ctypes.byref(data), None, 0,
                                                   ctypes.byref(need), None)
            buf = ctypes.create_string_buffer(max(need.value, 8))
            size = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            ctypes.memmove(buf, ctypes.byref(w.DWORD(size)), 4)
            if setup.SetupDiGetDeviceInterfaceDetailW(devs, ctypes.byref(data), buf, need,
                                                      None, None):
                yield ctypes.wstring_at(ctypes.addressof(buf) + 4)
    finally:
        setup.SetupDiDestroyDeviceInfoList(devs)


def find_ps():
    """Returns (handle, pid, report_len, name) for the first PlayStation pad, or None."""
    for path in _hid_paths():
        h = _open(path, 0)
        if h is None:
            continue
        attrs = Attributes(size=ctypes.sizeof(Attributes))
        ok = hid.HidD_GetAttributes(h, ctypes.byref(attrs))
        report_len, usage = 0, 0
        name = DUALSENSE.get(attrs.pid) or DUALSHOCK.get(attrs.pid)
        if ok and attrs.vid == SONY and name:
            pre = w.LPVOID()
            if hid.HidD_GetPreparsedData(h, ctypes.byref(pre)):
                caps = (w.USHORT * 64)()
                hid.HidP_GetCaps(pre, caps)
                usage, report_len = caps[0], caps[2]
                hid.HidD_FreePreparsedData(pre)
        k32.CloseHandle(h)
        if usage in (4, 5) and report_len:   # joystick or gamepad
            h = _open(path, 0x80000000)
            if h is not None:
                return h, attrs.pid, report_len, name
    return None


# --- XInput ------------------------------------------------------------------

class XGamepad(ctypes.Structure):
    _fields_ = [("packet", w.DWORD), ("buttons", w.WORD), ("lt", ctypes.c_ubyte),
                ("rt", ctypes.c_ubyte), ("lx", ctypes.c_short), ("ly", ctypes.c_short),
                ("rx", ctypes.c_short), ("ry", ctypes.c_short)]


XBITS = {0x1: "up", 0x2: "down", 0x4: "left", 0x8: "right", 0x40: "l3", 0x80: "r3",
         0x100: "l1", 0x200: "r1", 0x1000: "south", 0x2000: "east", 0x4000: "west",
         0x8000: "north"}
try:
    xinput = ctypes.WinDLL("xinput1_4")
except OSError:
    xinput = None


def read_xinput(index):
    state = XGamepad()
    if xinput is None or xinput.XInputGetState(index, ctypes.byref(state)):
        return None
    buttons = {name for bit, name in XBITS.items() if state.buttons & bit}
    if state.lt > 60:
        buttons.add("l2")
    if state.rt > 60:
        buttons.add("r2")
    return max(-1, state.lx / 32767), max(-1, state.ly / 32767), frozenset(buttons)


class Reader(threading.Thread):
    """Calls on_sample(Sample) for every report and on_status(name or None) on changes."""

    def __init__(self, on_sample, on_status):
        super().__init__(daemon=True)
        self.on_sample, self.on_status = on_sample, on_status

    def run(self):
        while True:
            found = find_ps()
            if found:
                self._read_ps(*found)
                self.on_status(None)
                continue
            index = next((i for i in range(4) if read_xinput(i)), None)
            if index is not None:
                self._read_xbox(index)
                self.on_status(None)
                continue
            time.sleep(1)

    def _read_ps(self, handle, pid, report_len, name):
        self.on_status(name)
        buf, got = (ctypes.c_ubyte * report_len)(), w.DWORD()
        try:
            while k32.ReadFile(handle, buf, report_len, ctypes.byref(got), None):
                parsed = parse_ps(buf, pid, report_len)
                if parsed:
                    self.on_sample(Sample(time.perf_counter(), *parsed))
        finally:
            k32.CloseHandle(handle)

    def _read_xbox(self, index):
        self.on_status("Xbox controller")
        while (state := read_xinput(index)) is not None:
            self.on_sample(Sample(time.perf_counter(), *state))
            time.sleep(0.004)
