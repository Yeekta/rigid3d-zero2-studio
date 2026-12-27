"""G-code temizleme, sure tahmini ve 2D katman ayristirma."""
from dataclasses import dataclass, field
import math
from pathlib import Path
import re
from typing import List, Optional, Tuple

RE_PARAM = re.compile(r"([XYZEFS])\s*(-?\d+(?:\.\d+)?)")
RE_LINE_NO = re.compile(r"^N\d+\s+")
RE_CHECKSUM = re.compile(r"\*\d+\s*$")

Segment = Tuple[float, float, float, float, bool]


@dataclass
class GCodeProgram:
    path: Path
    lines: List[str] = field(default_factory=list)
    layers: List[List[Segment]] = field(default_factory=list)
    layer_z: List[float] = field(default_factory=list)
    line_to_layer: List[int] = field(default_factory=list)
    preview_all: List[Segment] = field(default_factory=list)
    min_x: float = 0.0
    max_x: float = 0.0
    min_y: float = 0.0
    max_y: float = 0.0
    max_z: float = 0.0
    filament_mm: float = 0.0
    est_seconds: float = 0.0
    target_nozzle: Optional[int] = None
    target_bed: Optional[int] = None
    out_of_bounds: bool = False


def clean_gcode_line(raw: str) -> str:
    line = raw.split(";", 1)[0].strip()
    if not line:
        return ""
    line = RE_LINE_NO.sub("", line)
    line = RE_CHECKSUM.sub("", line).strip()
    return line


def load_gcode(path: Path, bed_x: float, bed_y: float, bed_z: float) -> GCodeProgram:
    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    prog = GCodeProgram(path=path)

    abs_xyz = True
    abs_e = True
    x = y = z = e = 0.0
    feed = 1200.0
    has_extrusion_bounds = False
    last_ext_z = -1.0
    current_layer = 0
    prog.layers.append([])
    prog.layer_z.append(0.0)

    total_time = 0.0
    total_ext = 0.0

    for raw in raw_lines:
        cmd_line = clean_gcode_line(raw)
        if not cmd_line:
            continue
        prog.lines.append(cmd_line)
        prog.line_to_layer.append(current_layer)

        head = cmd_line.split()[0].upper()
        params = {k: float(v) for k, v in RE_PARAM.findall(cmd_line.upper())}

        if head == "G90":
            abs_xyz = True
            continue
        if head == "G91":
            abs_xyz = False
            continue
        if head == "M82":
            abs_e = True
            continue
        if head == "M83":
            abs_e = False
            continue
        if head == "G28":
            x = y = z = 0.0
            continue
        if head == "G92":
            if "X" in params:
                x = params["X"]
            if "Y" in params:
                y = params["Y"]
            if "Z" in params:
                z = params["Z"]
            if "E" in params:
                e = params["E"]
            continue
        if head in ("M104", "M109") and params.get("S", 0) > 0 and prog.target_nozzle is None:
            prog.target_nozzle = int(round(params["S"]))
            continue
        if head in ("M140", "M190") and params.get("S", 0) > 0 and prog.target_bed is None:
            prog.target_bed = int(round(params["S"]))
            continue

        if head in ("G0", "G1"):
            if "F" in params and params["F"] > 0:
                feed = params["F"]
            nx = (params["X"] if abs_xyz else x + params["X"]) if "X" in params else x
            ny = (params["Y"] if abs_xyz else y + params["Y"]) if "Y" in params else y
            nz = (params["Z"] if abs_xyz else z + params["Z"]) if "Z" in params else z
            if "E" in params:
                de = (params["E"] - e) if abs_e else params["E"]
                ne = params["E"] if abs_e else e + params["E"]
            else:
                de = 0.0
                ne = e

            dx, dy, dz = nx - x, ny - y, nz - z
            dist = math.sqrt(dx * dx + dy * dy + dz * dz)
            if dist > 0:
                total_time += dist / (max(feed, 60.0) / 60.0)

            is_ext = de > 1e-6 and (abs(dx) > 1e-5 or abs(dy) > 1e-5)
            if de > 0:
                total_ext += de

            if is_ext:
                if nz > last_ext_z + 0.04:
                    if prog.layers[current_layer]:
                        current_layer += 1
                        prog.layers.append([])
                        prog.layer_z.append(round(nz, 3))
                    else:
                        prog.layer_z[current_layer] = round(nz, 3)
                    last_ext_z = nz
                    prog.line_to_layer[-1] = current_layer

                if not has_extrusion_bounds:
                    prog.min_x = min(x, nx)
                    prog.max_x = max(x, nx)
                    prog.min_y = min(y, ny)
                    prog.max_y = max(y, ny)
                    has_extrusion_bounds = True
                else:
                    prog.min_x = min(prog.min_x, x, nx)
                    prog.max_x = max(prog.max_x, x, nx)
                    prog.min_y = min(prog.min_y, y, ny)
                    prog.max_y = max(prog.max_y, y, ny)
                prog.max_z = max(prog.max_z, nz)

            if abs(dx) > 1e-4 or abs(dy) > 1e-4:
                seg = (x, y, nx, ny, is_ext)
                prog.layers[current_layer].append(seg)

            x, y, z, e = nx, ny, nz, ne

    # Bos sondaki katmani temizle
    while len(prog.layers) > 1 and not prog.layers[-1]:
        prog.layers.pop()
        prog.layer_z.pop()

    # Tum katmanlar gorunumu icin seyreltilmis segment listesi (akici Canvas)
    ext_total = sum(len(lyr) for lyr in prog.layers)
    stride = max(1, ext_total // 14000)
    idx = 0
    for lyr in prog.layers:
        for seg in lyr:
            if seg[4] and (idx % stride == 0):
                prog.preview_all.append(seg)
            idx += 1

    prog.filament_mm = total_ext
    prog.est_seconds = total_time * 1.18  # ivme/jerk payi
    if has_extrusion_bounds:
        prog.out_of_bounds = (
            prog.min_x < -2.0
            or prog.min_y < -2.0
            or prog.max_x > bed_x + 2.0
            or prog.max_y > bed_y + 2.0
            or prog.max_z > bed_z + 2.0
        )
    return prog
