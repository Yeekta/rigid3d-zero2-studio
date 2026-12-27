"""Yazici durumu ve Marlin 1.1.9.1 cikti ayristiricisi."""
from dataclasses import dataclass, field
import re
from typing import Any, Dict, List

RE_TEMP = re.compile(
    r"T\d*:(-?\d+(?:\.\d+)?)\s*/\s*(-?\d+(?:\.\d+)?)"
    r"(?:.*?B:(-?\d+(?:\.\d+)?)\s*/\s*(-?\d+(?:\.\d+)?))?"
)
RE_TPWM = re.compile(r"(?<!B)@:(\d+)")
RE_BPWM = re.compile(r"B@:(\d+)")
RE_POS = re.compile(
    r"\bX:(-?\d+(?:\.\d+)?)\s+Y:(-?\d+(?:\.\d+)?)\s+Z:(-?\d+(?:\.\d+)?)\s+E:(-?\d+(?:\.\d+)?)"
)
RE_ENDSTOP = re.compile(
    r"^\s*(x_min|x_max|y_min|y_max|z_min|z_max):\s*(open|TRIGGERED)\s*$",
    re.IGNORECASE,
)
RE_XYZESET = re.compile(
    r"\b(M92|M201|M203)\b\s+X(-?\d+(?:\.\d+)?)\s+Y(-?\d+(?:\.\d+)?)"
    r"\s+Z(-?\d+(?:\.\d+)?)\s+E(-?\d+(?:\.\d+)?)"
)
RE_M204 = re.compile(
    r"\bM204\b.*?P(-?\d+(?:\.\d+)?)\s+R(-?\d+(?:\.\d+)?)\s+T(-?\d+(?:\.\d+)?)"
)
RE_M205 = re.compile(
    r"\bM205\b.*?X(-?\d+(?:\.\d+)?)\s+Y(-?\d+(?:\.\d+)?)"
    r"\s+Z(-?\d+(?:\.\d+)?)\s+E(-?\d+(?:\.\d+)?)"
)
RE_PID = re.compile(
    r"\b(M301|M304)\b.*?P(-?\d+(?:\.\d+)?)\s+I(-?\d+(?:\.\d+)?)\s+D(-?\d+(?:\.\d+)?)"
)
RE_CAP = re.compile(r"^Cap:([A-Z0-9_]+):(\d)")
RE_FW = re.compile(r"FIRMWARE_NAME:([^\n]*?)(?:\s+SOURCE_CODE_URL:|$)")
RE_MACH = re.compile(r"MACHINE_TYPE:([^\n]*?)(?:\s+EXTRUDER_COUNT:|$)")

FATAL_MARKERS = (
    "mintemp",
    "maxtemp",
    "thermal runaway",
    "heating failed",
    "printer halted",
    "kill() called",
)
NON_FATAL_ERRORS = (
    "line number",
    "checksum mismatch",
    "no checksum",
    "unknown command",
)
DIAG_PREFIXES = (
    "FIRMWARE_NAME",
    "Cap:",
    "Reporting endstop",
    "x_min:",
    "y_min:",
    "z_min:",
    "echo:  M92",
    "echo:  M201",
    "echo:  M203",
    "echo:  M204",
    "echo:  M205",
    "echo:  M206",
    "echo:  M301",
    "echo:  M304",
)


@dataclass
class PrinterState:
    connected: bool = False
    busy: bool = False
    busy_label: str = ""
    halted: bool = False
    printing: bool = False
    paused: bool = False
    t_cur: float = 0.0
    t_tgt: float = 0.0
    t_pwm: int = 0
    b_cur: float = 0.0
    b_tgt: float = 0.0
    b_pwm: int = 0
    pos: Dict[str, float] = field(default_factory=lambda: {"X": 0.0, "Y": 0.0, "Z": 0.0, "E": 0.0})
    homed: Dict[str, bool] = field(default_factory=lambda: {"X": False, "Y": False, "Z": False})
    endstops: Dict[str, str] = field(default_factory=lambda: {"x_min": "?", "y_min": "?", "z_min": "?"})
    caps: Dict[str, bool] = field(default_factory=dict)
    firmware_name: str = "-"
    machine_type: str = "Rigid3D Zero2"
    m92: Dict[str, float] = field(default_factory=lambda: {"X": 100.0, "Y": 100.0, "Z": 400.0, "E": 100.0})
    m201: Dict[str, float] = field(default_factory=lambda: {"X": 1000.0, "Y": 1000.0, "Z": 100.0, "E": 10000.0})
    m203: Dict[str, float] = field(default_factory=lambda: {"X": 100.0, "Y": 100.0, "Z": 3.0, "E": 3.0})
    m204: Dict[str, float] = field(default_factory=lambda: {"P": 1000.0, "R": 3000.0, "T": 1000.0})
    m205: Dict[str, float] = field(default_factory=lambda: {"X": 20.0, "Y": 20.0, "Z": 0.4, "E": 5.0})
    m301: Dict[str, float] = field(default_factory=lambda: {"P": 16.41, "I": 0.94, "D": 71.79})
    m304: Dict[str, float] = field(default_factory=lambda: {"P": 0.0, "I": 0.0, "D": 0.0})
    diag_log: List[str] = field(default_factory=list)


def is_fatal_line(line: str) -> bool:
    low = line.lower()
    if any(m in low for m in FATAL_MARKERS):
        return True
    return False


def parse_line(state: PrinterState, line: str) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "is_temp": False,
        "is_ok": line == "ok" or line.startswith("ok "),
        "is_error": False,
        "is_fatal": False,
        "updated": set(),
    }

    low = line.lower()
    if is_fatal_line(line):
        info["is_fatal"] = True
        info["is_error"] = True
        state.halted = True
    elif line.startswith("Error:") and not any(k in low for k in NON_FATAL_ERRORS):
        info["is_error"] = True

    if any(line.startswith(p) or (p in line and p.startswith("echo:")) for p in DIAG_PREFIXES):
        state.diag_log.append(line)
        if len(state.diag_log) > 180:
            state.diag_log = state.diag_log[-180:]

    m_cap = RE_CAP.match(line)
    if m_cap:
        state.caps[m_cap.group(1)] = (m_cap.group(2) == "1")
        info["updated"].add("caps")

    if "FIRMWARE_NAME:" in line:
        m_fw = RE_FW.search(line)
        m_mc = RE_MACH.search(line)
        if m_fw:
            state.firmware_name = m_fw.group(1).strip()
        if m_mc:
            state.machine_type = m_mc.group(1).strip()
        info["updated"].add("caps")

    m_temp = RE_TEMP.search(line)
    if m_temp:
        info["is_temp"] = True
        state.t_cur = float(m_temp.group(1))
        state.t_tgt = float(m_temp.group(2))
        if m_temp.group(3) is not None:
            state.b_cur = float(m_temp.group(3))
            state.b_tgt = float(m_temp.group(4))
        mt = RE_TPWM.search(line)
        mb = RE_BPWM.search(line)
        if mt:
            state.t_pwm = min(100, int(round(min(int(mt.group(1)), 127) / 127.0 * 100)))
        if mb:
            state.b_pwm = min(100, int(round(min(int(mb.group(1)), 127) / 127.0 * 100)))
        info["updated"].add("temp")

    m_pos = RE_POS.search(line)
    if m_pos:
        for axis, val in zip(("X", "Y", "Z", "E"), m_pos.groups()):
            state.pos[axis] = float(val)
        info["updated"].add("pos")

    m_es = RE_ENDSTOP.match(line)
    if m_es:
        state.endstops[m_es.group(1).lower()] = m_es.group(2).upper()
        info["updated"].add("endstop")

    m_xyz = RE_XYZESET.search(line)
    if m_xyz:
        target = getattr(state, m_xyz.group(1).lower())
        for axis, val in zip(("X", "Y", "Z", "E"), m_xyz.groups()[1:]):
            target[axis] = float(val)
        info["updated"].add("motion")

    m_204 = RE_M204.search(line)
    if m_204:
        for k, v in zip(("P", "R", "T"), m_204.groups()):
            state.m204[k] = float(v)
        info["updated"].add("motion")

    m_205 = RE_M205.search(line)
    if m_205:
        for k, v in zip(("X", "Y", "Z", "E"), m_205.groups()):
            state.m205[k] = float(v)
        info["updated"].add("motion")

    m_pid = RE_PID.search(line)
    if m_pid:
        target = state.m301 if m_pid.group(1) == "M301" else state.m304
        for k, v in zip(("P", "I", "D"), m_pid.groups()[1:]):
            target[k] = float(v)
        info["updated"].add("motion")

    return info
