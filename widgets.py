"""Ozel Tkinter Canvas bilesenleri: TempGraph ve BedPreview2D (X-Y + dikey Z gostergesi)."""
from collections import deque
import csv
from datetime import datetime
from pathlib import Path
import time
import tkinter as tk
from typing import Optional, Tuple

from .gcode import GCodeProgram

FONT_UI = ("DejaVu Sans", 9)
FONT_BOLD = ("DejaVu Sans", 10, "bold")
FONT_SM = ("DejaVu Sans", 8)
FONT_MONO_SM = ("DejaVu Sans Mono", 8, "bold")


class TempGraph(tk.Canvas):
    """Pencere filtreli, hover tooltip'li ve CSV disa aktarimli sicaklik grafigi."""

    def __init__(self, master, **kwargs):
        super().__init__(
            master,
            bg="#1a1a1a",
            highlightthickness=1,
            highlightbackground="#333333",
            **kwargs,
        )
        self.samples = deque(maxlen=2400)
        self.window_sec = 300
        self.show_nozzle = True
        self.show_bed = True
        self.show_targets = True
        self._hover_x: Optional[int] = None

        self.bind("<Configure>", lambda _e: self.redraw())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)

    def add_sample(self, t_cur: float, t_tgt: float, b_cur: float, b_tgt: float) -> None:
        self.samples.append((time.time(), t_cur, t_tgt, b_cur, b_tgt))
        self.redraw()

    def clear_data(self) -> None:
        self.samples.clear()
        self.redraw()

    def set_window(self, seconds: int) -> None:
        self.window_sec = max(30, int(seconds))
        self.redraw()

    def export_csv(self, path: Path) -> int:
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["zaman", "nozul_c", "nozul_hedef_c", "tabla_c", "tabla_hedef_c"])
            for ts, tc, tt, bc, bt in self.samples:
                t_str = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
                w.writerow([t_str, f"{tc:.2f}", f"{tt:.1f}", f"{bc:.2f}", f"{bt:.1f}"])
        return len(self.samples)

    def _on_motion(self, event) -> None:
        self._hover_x = event.x
        self.redraw()

    def _on_leave(self, _event) -> None:
        self._hover_x = None
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 160 or h < 110:
            return

        pad_l, pad_r, pad_t, pad_b = 48, 16, 30, 26
        pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
        now = time.time()
        cutoff = now - self.window_sec
        vis = [s for s in self.samples if s[0] >= cutoff]

        vals = []
        for _ts, tc, tt, bc, bt in vis:
            if self.show_nozzle:
                vals.append(tc)
                if self.show_targets:
                    vals.append(tt)
            if self.show_bed:
                vals.append(bc)
                if self.show_targets:
                    vals.append(bt)
        peak = max(vals) if vals else 60.0
        y_max = max(60.0, ((int(peak) + 25) // 25) * 25.0)

        self.create_text(pad_l, 14, anchor="w", text="Canli Sicaklik Grafigi", fill="#e5e7eb", font=FONT_BOLD)
        self.create_text(
            w - pad_r, 14, anchor="e",
            text=f"Pencere: {self.window_sec // 60} dk  |  Nozul (Kirmizi)  Tabla (Mavi)",
            fill="#9ca3af", font=FONT_SM,
        )

        for i in range(6):
            frac = i / 5.0
            y = pad_t + ph - frac * ph
            self.create_line(pad_l, y, w - pad_r, y, fill="#222a36")
            self.create_text(pad_l - 7, y, anchor="e", text=f"{int(y_max * frac)}°", fill="#9ca3af", font=FONT_SM)

        for i in range(5):
            frac = i / 4.0
            x = pad_l + frac * pw
            self.create_line(x, pad_t, x, pad_t + ph, fill="#1c2330")
            ago = int(self.window_sec * (1.0 - frac))
            lbl = "simdi" if ago == 0 else f"-{ago // 60}:{ago % 60:02d}"
            self.create_text(x, pad_t + ph + 12, text=lbl, fill="#6b7280", font=FONT_SM)

        self.create_rectangle(pad_l, pad_t, w - pad_r, pad_t + ph, outline="#374151")

        def to_xy(ts: float, val: float) -> Tuple[float, float]:
            clamped = max(0.0, min(y_max, val))
            x = pad_l + ((ts - cutoff) / self.window_sec) * pw
            y = pad_t + ph - (clamped / y_max) * ph
            return x, y

        def draw_line(idx: int, color: str, dashed: bool = False, width: int = 2) -> None:
            if not vis:
                return
            pts = []
            for s in vis:
                pts.extend(to_xy(s[0], s[idx]))
            if len(vis) == 1:
                x0, y0 = pts
                self.create_oval(x0 - 2, y0 - 2, x0 + 2, y0 + 2, fill=color, outline=color)
            else:
                opts = {"fill": color, "width": width}
                if dashed:
                    opts["dash"] = (4, 4)
                self.create_line(*pts, **opts)

        if self.show_nozzle and self.show_targets:
            draw_line(2, "#f87171", dashed=True, width=1)
        if self.show_bed and self.show_targets:
            draw_line(4, "#7dd3fc", dashed=True, width=1)
        if self.show_bed:
            draw_line(3, "#38bdf8", dashed=False, width=2)
        if self.show_nozzle:
            draw_line(1, "#ef4444", dashed=False, width=2)

        if self._hover_x is not None and pad_l <= self._hover_x <= w - pad_r and vis:
            target_ts = cutoff + ((self._hover_x - pad_l) / pw) * self.window_sec
            nearest = min(vis, key=lambda s: abs(s[0] - target_ts))
            hx, _ = to_xy(nearest[0], 0)
            self.create_line(hx, pad_t, hx, pad_t + ph, fill="#6b7280", dash=(2, 2))
            ago = max(0, int(now - nearest[0]))
            tip = f"-{ago // 60}:{ago % 60:02d}  N:{nearest[1]:.1f}/{nearest[2]:.0f}°  B:{nearest[3]:.1f}/{nearest[4]:.0f}°"
            tx = min(max(pad_l + 6, hx + 8), w - pad_r - 220)
            self.create_rectangle(tx - 4, pad_t + 6, tx + 216, pad_t + 26, fill="#0f172a", outline="#475569")
            self.create_text(tx + 2, pad_t + 16, anchor="w", text=tip, fill="#f3f4f6", font=FONT_SM)


class BedPreview2D(tk.Canvas):
    """Rigid3D 2D tabla izgarasi (X-Y), G-code katman onizleme ve yaninda canli dikey Z ekseni gostergesi."""

    def __init__(
        self,
        master,
        bed_x: float = 200.0,
        bed_y: float = 200.0,
        bed_z: float = 200.0,
        **kwargs,
    ):
        super().__init__(
            master,
            bg="#1a1a1a",
            highlightthickness=1,
            highlightbackground="#333333",
            **kwargs,
        )
        self.bed_x = max(50.0, bed_x)
        self.bed_y = max(50.0, bed_y)
        self.bed_z = max(20.0, bed_z)
        self.program: Optional[GCodeProgram] = None
        self.layer_idx: Optional[int] = None
        self.toolhead: Tuple[float, float, float] = (0.0, 0.0, 0.0)
        self.preview_z: Optional[float] = None
        self._geom: Optional[Tuple[float, float, float, float, float, float, float, float, float]] = None
        self.bind("<Configure>", lambda _e: self.redraw())

    def set_bed_size(self, bx: float, by: float, bz: Optional[float] = None) -> None:
        self.bed_x = max(50.0, bx)
        self.bed_y = max(50.0, by)
        if bz is not None:
            self.bed_z = max(20.0, bz)
        self.redraw()

    def set_program(self, prog: Optional[GCodeProgram]) -> None:
        self.program = prog
        self.layer_idx = None
        self.preview_z = None
        self.redraw()

    def set_layer(self, idx: Optional[int]) -> None:
        self.layer_idx = idx
        self.redraw()

    def set_preview_z(self, z: Optional[float]) -> None:
        self.preview_z = z
        self._draw_overlay()

    def set_toolhead(self, x: float, y: float, z: Optional[float] = None) -> None:
        nz = self.toolhead[2] if z is None else z
        self.toolhead = (x, y, nz)
        self._draw_overlay()

    def redraw(self) -> None:
        self.delete("all")
        self._geom = None
        w, h = self.winfo_width(), self.winfo_height()
        if w < 180 or h < 140:
            return

        pad_l, pad_r, pad_t, pad_b = 18, 16, 36, 26
        gap = 20
        z_panel_w = 92 if w >= 380 else 78

        xy_avail_w = max(80.0, w - pad_l - pad_r - gap - z_panel_w)
        xy_avail_h = max(80.0, h - pad_t - pad_b)
        scale = min(xy_avail_w / self.bed_x, xy_avail_h / self.bed_y)
        bw, bh = self.bed_x * scale, self.bed_y * scale

        total_w = bw + gap + z_panel_w
        ox = pad_l + (w - pad_l - pad_r - total_w) / 2.0
        oy = pad_t + (xy_avail_h + bh) / 2.0

        def map_pt(x: float, y: float) -> Tuple[float, float]:
            return ox + x * scale, oy - y * scale

        # --- X-Y TABLA ---
        self.create_rectangle(ox, oy - bh, ox + bw, oy, fill="#262626", outline="#4b5563", width=2)

        step = 20 if max(self.bed_x, self.bed_y) <= 220 else 25
        v = 0.0
        while v <= self.bed_x + 0.1:
            x0, _ = map_pt(v, 0)
            col = "#2b3545" if (int(round(v)) % 50 == 0) else "#1f2735"
            self.create_line(x0, oy - bh, x0, oy, fill=col)
            v += step
        v = 0.0
        while v <= self.bed_y + 0.1:
            _, y0 = map_pt(0, v)
            col = "#2b3545" if (int(round(v)) % 50 == 0) else "#1f2735"
            self.create_line(ox, y0, ox + bw, y0, fill=col)
            v += step

        # Merkez arti isareti (silik referans)
        mcx, mcy = map_pt(self.bed_x / 2.0, self.bed_y / 2.0)
        self.create_line(mcx - 7, mcy, mcx + 7, mcy, fill="#334155")
        self.create_line(mcx, mcy - 7, mcx, mcy + 7, fill="#334155")

        self.create_text(ox + 2, oy + 12, anchor="w", text="0,0", fill="#6b7280", font=FONT_SM)
        self.create_text(ox + bw, oy + 12, anchor="e", text=f"X{int(self.bed_x)}", fill="#9ca3af", font=FONT_SM)
        self.create_text(ox + 2, oy - bh - 11, anchor="w", text=f"Y{int(self.bed_y)}", fill="#9ca3af", font=FONT_SM)

        # Toolpath
        if self.program and self.program.layers:
            if self.layer_idx is None:
                for x0, y0, x1, y1, _ext in self.program.preview_all:
                    sx0, sy0 = map_pt(x0, y0)
                    sx1, sy1 = map_pt(x1, y1)
                    self.create_line(sx0, sy0, sx1, sy1, fill="#38bdf8", width=1)
            else:
                li = max(0, min(self.layer_idx, len(self.program.layers) - 1))
                if li > 0:
                    for x0, y0, x1, y1, is_ext in self.program.layers[li - 1]:
                        if is_ext:
                            sx0, sy0 = map_pt(x0, y0)
                            sx1, sy1 = map_pt(x1, y1)
                            self.create_line(sx0, sy0, sx1, sy1, fill="#334155", width=1)
                for x0, y0, x1, y1, is_ext in self.program.layers[li]:
                    sx0, sy0 = map_pt(x0, y0)
                    sx1, sy1 = map_pt(x1, y1)
                    if is_ext:
                        self.create_line(sx0, sy0, sx1, sy1, fill="#fbbf24", width=2)
                    else:
                        self.create_line(sx0, sy0, sx1, sy1, fill="#475569", width=1, dash=(2, 2))

        # --- DIKEY Z EKSENI RAYI (0 = Ust/Nozul, bed_z = Alt) ---
        z_x0 = ox + bw + gap + 12
        z_x1 = z_x0 + 26
        z_top = oy - bh
        z_h = bh
        z_mid = (z_x0 + z_x1) / 2.0

        # Ray cercevesi
        self.create_rectangle(z_x0, z_top, z_x1, oy, fill="#262626", outline="#4b5563", width=2)

        # Ustte nozul ucu simgesi (Z=0 noktasi)
        self.create_polygon(
            z_mid - 6, z_top - 10,
            z_mid + 6, z_top - 10,
            z_mid, z_top - 2,
            fill="#f59e0b", outline="#fbbf24",
        )

        # Olcek cizgileri (4 aralik)
        for i in range(5):
            frac = i / 4.0
            ty = z_top + frac * z_h
            val = self.bed_z * frac
            self.create_line(z_x0, ty, z_x0 + 5, ty, fill="#475569")
            self.create_line(z_x1, ty, z_x1 + 5, ty, fill="#64748b")
            self.create_text(z_x1 + 8, ty, anchor="w", text=f"{int(round(val))}", fill="#9ca3af", font=FONT_SM)

        self.create_text(z_mid + 6, oy + 12, text="Alt (Z+)", fill="#6b7280", font=FONT_SM)

        self._geom = (ox, oy, bw, bh, scale, z_x0, z_x1, z_top, z_h)
        self._draw_overlay()

    def _draw_overlay(self) -> None:
        self.delete("overlay")
        if self._geom is None:
            return
        ox, oy, bw, bh, scale, z_x0, z_x1, z_top, z_h = self._geom
        x, y, z = self.toolhead

        # X-Y Nozul nisangahi
        tx = max(ox - 6, min(ox + bw + 6, ox + x * scale))
        ty = max(oy - bh - 6, min(oy + 6, oy - y * scale))
        self.create_line(tx - 8, ty, tx + 8, ty, fill="#ef4444", width=2, tags="overlay")
        self.create_line(tx, ty - 8, tx, ty + 8, fill="#ef4444", width=2, tags="overlay")
        self.create_oval(tx - 4, ty - 4, tx + 4, ty + 4, outline="#fca5a5", width=2, tags="overlay")

        # Katman onizleme Z cizgisi (varsa)
        if self.preview_z is not None:
            pzc = max(0.0, min(self.bed_z, self.preview_z))
            pzy = z_top + (pzc / self.bed_z) * z_h
            self.create_line(z_x0 - 4, pzy, z_x1 + 4, pzy, fill="#fbbf24", width=2, dash=(3, 2), tags="overlay")

        # Z konum gostergesi (Rigid3D hareketli tabla: 0=ust, bed_z=alt)
        out_z = (z < -0.05) or (z > self.bed_z + 0.05)
        bar_col = "#f87171" if out_z else "#38bdf8"
        clamped_z = max(0.0, min(self.bed_z, z))
        zy = z_top + (clamped_z / self.bed_z) * z_h

        # Nozul ile tabla arasi bosluk golgesi
        if zy > z_top + 1:
            self.create_rectangle(z_x0 + 2, z_top + 1, z_x1 - 2, zy, fill="#15263a", outline="", tags="overlay")

        # Tabla platform cubugu
        py0 = max(z_top, min(oy - 5, zy - 3))
        py1 = py0 + 5
        self.create_rectangle(z_x0 + 2, py0, z_x1 - 2, py1, fill=bar_col, outline="#e0f2fe", width=1, tags="overlay")

        # Sol isaretci ucgen
        pm = (py0 + py1) / 2.0
        self.create_polygon(
            z_x0 - 9, pm - 5,
            z_x0 - 9, pm + 5,
            z_x0 - 2, pm,
            fill=bar_col, outline=bar_col, tags="overlay",
        )

        # Ust baslikta canli Z degeri
        z_mid = (z_x0 + z_x1) / 2.0 + 6
        self.create_text(z_mid, z_top - 23, text=f"Z: {z:.1f} mm", fill=bar_col, font=FONT_MONO_SM, tags="overlay")
        # X-Y ustunde kisa canli XY ozeti
        self.create_text(
            ox + bw, oy - bh - 11, anchor="e",
            text=f"X:{x:.1f} Y:{y:.1f}", fill="#e5e7eb", font=FONT_MONO_SM, tags="overlay",
        )


class JogPad(tk.Canvas):
    """Yuvarlak X-Y hareket paneli; ortadaki dugme X-Y home yapar."""

    SIZE = 152

    def __init__(self, master, on_jog, on_home, **kwargs):
        super().__init__(master, width=self.SIZE, height=self.SIZE, highlightthickness=0, **kwargs)
        c, r = self.SIZE / 2, self.SIZE / 2 - 4
        for start, label, dx, dy, axis, sign in (
            (45, "Y+", 0, -1, "Y", 1), (135, "X-", -1, 0, "X", -1),
            (225, "Y-", 0, 1, "Y", -1), (315, "X+", 1, 0, "X", 1),
        ):
            tag = f"jog_{label}"
            arc = self.create_arc(c - r, c - r, c + r, c + r, start=start, extent=90,
                                  fill="#2f3237", outline="#121212", width=3, tags=tag)
            self.create_text(c + dx * r * 0.68, c + dy * r * 0.68, text=label,
                             fill="#e5e7eb", font=FONT_BOLD, tags=tag)
            self._bind_button(tag, arc, "#2f3237", lambda a=axis, s=sign: on_jog(a, s))
        home = self.create_oval(c - 28, c - 28, c + 28, c + 28, fill="#1565c0",
                                outline="#121212", width=3, tags="home")
        self.create_text(c, c, text="\u2302 XY", fill="#ffffff", font=FONT_BOLD, tags="home")
        self._bind_button("home", home, "#1565c0", on_home)

    def _bind_button(self, tag, item, color, action) -> None:
        def paint(fill):
            if str(self.cget("state")) != "disabled":
                self.itemconfigure(item, fill=fill)

        def click(_event):
            if str(self.cget("state")) != "disabled":
                action()

        self.tag_bind(tag, "<Enter>", lambda _e: paint("#1976d2"))
        self.tag_bind(tag, "<Leave>", lambda _e: paint(color))
        self.tag_bind(tag, "<Button-1>", click)
