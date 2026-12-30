"""Rigid3D Zero2 Studio v2.1 — Ana masaustu uygulamasi."""
import re
from datetime import datetime
from pathlib import Path
import queue
from tkinter import filedialog, messagebox
from typing import Dict, List, Optional

import customtkinter as ctk

from . import __version__
from .config import AppConfig, LOG_DIR, load_config, save_config
from .gcode import GCodeProgram, load_gcode
from .printer_state import PrinterState, parse_line
from .serial_engine import SerialEngine, list_serial_ports, setup_logger, Z_LIMIT
from .widgets import BedPreview2D, JogPad, TempGraph

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("dark-blue")
for _name, _values in (
    ("CTk", {"fg_color": "#121212"}),
    ("CTkFrame", {"fg_color": "#1e1e1e", "top_fg_color": "#1e1e1e"}),
    ("CTkButton", {"fg_color": "#1976d2", "hover_color": "#1259a0", "corner_radius": 6}),
):
    for _key, _value in _values.items():
        ctk.ThemeManager.theme[_name][_key] = [_value, _value] if _key.endswith("color") else _value


def _fmt_dur(seconds: float) -> str:
    sec = max(0, int(seconds))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def _to_float(text: str, default: float) -> float:
    try:
        return float(text.strip().replace(",", "."))
    except ValueError:
        return default


class Rigid3DStudioApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.cfg: AppConfig = load_config()
        self.logger = setup_logger(LOG_DIR)
        self.events: queue.Queue = queue.Queue()
        self.printer = PrinterState()
        self.engine = SerialEngine(self.events, self.logger)

        self.program: Optional[GCodeProgram] = None
        self.autoreport_enabled = False
        self.cmd_history: List[str] = []
        self.history_idx = 0
        self.console_visible = True
        self._closing = False
        self._motion_widgets: List = []
        self._fan_widgets: List = []
        self._fan_after_id: Optional[str] = None
        self._last_sent_fan: Optional[int] = None
        self._nav_buttons: Dict[str, ctk.CTkButton] = {}
        self._pages: Dict[str, ctk.CTkFrame] = {}
        self._endstop_cards: Dict[str, ctk.CTkLabel] = {}
        self._side_es_dots: Dict[str, ctk.CTkLabel] = {}

        self.title(f"Rigid3D Zero2 Studio v{__version__}")
        self.geometry("1340x840")
        self.minsize(1100, 720)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_layout()
        self._refresh_ports()
        self._show_page("kontrol")
        self._sync_ui_locks()

        self.bind("<Control-o>", lambda _e: self._select_gcode())
        self.bind("<Control-k>", lambda _e: self._clear_console())
        self.bind("<Control-d>", lambda _e: self._run_full_diag())

        for key, axis, sign in (("Left", "X", -1), ("Right", "X", 1), ("Up", "Y", 1),
                                ("Down", "Y", -1), ("w", "Z", -1), ("s", "Z", 1)):
            self.bind(f"<Control-{key}>", lambda _e, a=axis, s=sign: self._key_jog(a, s))
        self.bind("<Control-h>", lambda _e: self._key_home())
        self._build_statusbar()

        self.after(50, self._drain_events)
        self.after(2500, self._poll_status)

    def _build_statusbar(self) -> None:
        bar = ctk.CTkFrame(self, corner_radius=0, height=24, fg_color="#111827")
        bar.grid(row=3, column=0, columnspan=2, sticky="ew")
        font = ctk.CTkFont(size=11)
        self.status_left = ctk.CTkLabel(bar, text="", font=font, text_color="#9ca3af", height=22)
        self.status_left.pack(side="left", padx=12)
        ctk.CTkLabel(
            bar, font=font, text_color="#6b7280", height=22,
            text="Ctrl+Oklar: X/Y  |  Ctrl+W/S: Z yukari/asagi  |  Ctrl+H: Home  |  Ctrl+O: Dosya",
        ).pack(side="right", padx=12)
        self._update_statusbar()

    def _update_statusbar(self) -> None:
        parts = ["Bagli" if self.printer.connected else "Bagli degil", f"Z siniri: {Z_LIMIT:.0f} mm"]
        if self.program:
            parts.append(f"Dosya: {self.program.path.name}")
            parts.append(f"Yukseklik: {self.program.max_z:.1f} mm")
            parts.append(f"Tahmini: {self._fmt_duration(self.program.est_seconds)}")
        self.status_left.configure(text="   •   ".join(parts))
        self.after(1000, self._update_statusbar)

    @staticmethod
    def _fmt_duration(seconds: float) -> str:
        minutes = int(round(seconds / 60.0))
        return f"{minutes // 60} sa {minutes % 60} dk"

    def _key_jog(self, axis: str, sign: int) -> None:
        focus = self.focus_get()
        if focus is not None and focus.winfo_class() == "Entry":
            return
        if self.printer.connected and not self.printer.printing and not self.printer.busy:
            self._jog(axis, sign)

    def _key_home(self) -> None:
        focus = self.focus_get()
        if focus is not None and focus.winfo_class() == "Entry":
            return
        if self.printer.connected and not self.printer.printing and not self.printer.busy:
            self._run_exclusive(["G28", "M114"], "G28")

    # === ANA YERLESIM ===
    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=0, minsize=172)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=0)
        self.grid_rowconfigure(1, weight=1)
        self.grid_rowconfigure(2, weight=0)

        top = ctk.CTkFrame(self, corner_radius=8)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", padx=10, pady=(10, 6))

        ctk.CTkLabel(
            top, text=f"Rigid3D Zero2  v{__version__}",
            font=ctk.CTkFont(family="DejaVu Sans", size=16, weight="bold"),
        ).pack(side="left", padx=(14, 14), pady=8)

        self.port_menu = ctk.CTkOptionMenu(top, values=["Port yok"], width=150)
        self.port_menu.pack(side="left", padx=3)
        ctk.CTkButton(top, text="↻", width=32, command=self._refresh_ports).pack(side="left", padx=(0, 6))

        self.baud_menu = ctk.CTkOptionMenu(top, values=["115200", "250000", "57600"], width=94)
        self.baud_menu.set(str(self.cfg.baud))
        self.baud_menu.pack(side="left", padx=3)

        self.btn_connect = ctk.CTkButton(top, text="Baglan", width=106, command=self._toggle_connect)
        self.btn_connect.pack(side="left", padx=6)

        self.state_badge = ctk.CTkLabel(
            top, text="BAGLI DEGIL", fg_color="#374151", corner_radius=6,
            width=128, height=28, font=ctk.CTkFont(size=11, weight="bold"),
        )
        self.state_badge.pack(side="left", padx=6)

        self.btn_estop = ctk.CTkButton(
            top, text="ACIL DUR (M112)", width=136,
            fg_color="#dc2626", hover_color="#991b1b",
            command=self._emergency_stop,
        )
        self.btn_estop.pack(side="right", padx=(6, 12), pady=8)

        self.bed_pill = ctk.CTkLabel(
            top, text="Tabla: --/--° [%0]", fg_color="#1e3a5f",
            corner_radius=6, padx=10, pady=4, font=ctk.CTkFont(size=12, weight="bold"),
        )
        self.bed_pill.pack(side="right", padx=4)

        self.nozzle_pill = ctk.CTkLabel(
            top, text="Nozul: --/--° [%0]", fg_color="#5c1f1f",
            corner_radius=6, padx=10, pady=4, font=ctk.CTkFont(size=12, weight="bold"),
        )
        self.nozzle_pill.pack(side="right", padx=4)

        nav = ctk.CTkFrame(self, corner_radius=8)
        nav.grid(row=1, column=0, sticky="nsew", padx=(10, 5), pady=(0, 6))
        nav.grid_rowconfigure(10, weight=1)

        items = [
            ("kontrol", "Kontrol"),
            ("sicaklik", "Sicaklik"),
            ("kalibrasyon", "Kalibrasyon"),
            ("baski", "Baski"),
            ("teshis", "Teshis"),
            ("ayarlar", "Ayarlar"),
        ]
        for r, (key, title) in enumerate(items):
            btn = ctk.CTkButton(
                nav, text=title, anchor="w", height=38, corner_radius=6,
                fg_color="transparent", hover_color="#2a2a2a",
                font=ctk.CTkFont(size=13, weight="bold"),
                command=lambda k=key: self._show_page(k),
            )
            btn.grid(row=r, column=0, sticky="ew", padx=8, pady=(8 if r == 0 else 2, 2))
            self._nav_buttons[key] = btn

        mini = ctk.CTkFrame(nav, fg_color="#262626", corner_radius=6)
        mini.grid(row=11, column=0, sticky="ew", padx=8, pady=8)
        ctk.CTkLabel(mini, text="Canli Durum", font=ctk.CTkFont(size=11, weight="bold"), text_color="#9ca3af").pack(anchor="w", padx=8, pady=(6, 2))
        self.side_pos = ctk.CTkLabel(
            mini, text="X: 0.0\nY: 0.0\nZ: 0.0", justify="left",
            font=ctk.CTkFont(family="DejaVu Sans Mono", size=11),
        )
        self.side_pos.pack(anchor="w", padx=8, pady=2)
        dot_row = ctk.CTkFrame(mini, fg_color="transparent")
        dot_row.pack(fill="x", padx=6, pady=(4, 8))
        for es in ("x_min", "y_min", "z_min"):
            lbl = ctk.CTkLabel(dot_row, text=es[0].upper(), width=32, height=22, corner_radius=4, fg_color="#374151", font=ctk.CTkFont(size=10, weight="bold"))
            lbl.pack(side="left", expand=True, padx=2)
            self._side_es_dots[es] = lbl

        self.page_host = ctk.CTkFrame(self, fg_color="transparent")
        self.page_host.grid(row=1, column=1, sticky="nsew", padx=(5, 10), pady=(0, 6))
        self.page_host.grid_rowconfigure(0, weight=1)
        self.page_host.grid_columnconfigure(0, weight=1)

        self._pages["kontrol"] = self._build_control_page()
        self._pages["sicaklik"] = self._build_temp_page()
        self._pages["kalibrasyon"] = self._build_calib_page()
        self._pages["baski"] = self._build_print_page()
        self._pages["teshis"] = self._build_diag_page()
        self._pages["ayarlar"] = self._build_settings_page()

        self.console_wrap = ctk.CTkFrame(self, corner_radius=8)
        self.console_wrap.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 10))
        self.console_wrap.grid_columnconfigure(0, weight=1)

        chdr = ctk.CTkFrame(self.console_wrap, fg_color="transparent")
        chdr.grid(row=0, column=0, sticky="ew", padx=10, pady=(6, 4))
        self.btn_toggle_console = ctk.CTkButton(chdr, text="▼ Seri Konsol", width=116, height=26, fg_color="#2a2a2a", command=self._toggle_console)
        self.btn_toggle_console.pack(side="left", padx=(0, 8))

        for mcmd in ("M119", "M114", "M105", "M503", "M120", "M121"):
            ctk.CTkButton(
                chdr, text=mcmd, width=52, height=24, fg_color="#2f3237",
                command=lambda c=mcmd: self._send_console_quick(c),
            ).pack(side="left", padx=2)

        self.hide_temp_var = ctk.BooleanVar(value=self.cfg.hide_temp)
        self.hide_ok_var = ctk.BooleanVar(value=self.cfg.hide_ok)
        self.err_only_var = ctk.BooleanVar(value=self.cfg.errors_only)
        ctk.CTkCheckBox(chdr, text="Sadece Hata", variable=self.err_only_var, width=96).pack(side="right", padx=6)
        ctk.CTkCheckBox(chdr, text="ok gizle", variable=self.hide_ok_var, width=74).pack(side="right", padx=6)
        ctk.CTkCheckBox(chdr, text="Sicaklik gizle", variable=self.hide_temp_var, width=106).pack(side="right", padx=6)
        ctk.CTkButton(chdr, text="Temizle", width=68, height=24, command=self._clear_console).pack(side="right", padx=4)

        self.console_body = ctk.CTkFrame(self.console_wrap, fg_color="transparent")
        self.console_body.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 8))
        self.console_body.grid_columnconfigure(0, weight=1)

        self.console = ctk.CTkTextbox(
            self.console_body, height=136, state="disabled",
            font=ctk.CTkFont(family="DejaVu Sans Mono", size=11),
        )
        self.console.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        tb = self.console._textbox
        tb.tag_configure("tx", foreground="#60a5fa")
        tb.tag_configure("rx", foreground="#d1d5db")
        tb.tag_configure("ok", foreground="#34d399")
        tb.tag_configure("sys", foreground="#fbbf24")
        tb.tag_configure("err", foreground="#f87171")
        tb.tag_configure("busy", foreground="#22d3ee")

        self.cmd_entry = ctk.CTkEntry(self.console_body, placeholder_text="Ham G-code (orn: M119, G1 X10 F600, M117 MERHABA)...")
        self.cmd_entry.grid(row=1, column=0, sticky="ew", padx=(0, 6))
        self.cmd_entry.bind("<Return>", lambda _e: self._send_console_cmd())
        self.cmd_entry.bind("<Up>", self._history_up)
        self.cmd_entry.bind("<Down>", self._history_down)
        ctk.CTkButton(self.console_body, text="Gonder", width=86, command=self._send_console_cmd).grid(row=1, column=1)

    def _show_page(self, key: str) -> None:
        for k, frame in self._pages.items():
            if k == key:
                frame.grid(row=0, column=0, sticky="nsew")
                self._nav_buttons[k].configure(fg_color="#1976d2")
            else:
                frame.grid_forget()
                self._nav_buttons[k].configure(fg_color="transparent")

    def _toggle_console(self) -> None:
        self.console_visible = not self.console_visible
        if self.console_visible:
            self.console_body.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 8))
            self.btn_toggle_console.configure(text="▼ Seri Konsol")
        else:
            self.console_body.grid_forget()
            self.btn_toggle_console.configure(text="▶ Seri Konsol")

    def _reg_motion(self, widget):
        self._motion_widgets.append(widget)
        return widget

    def _reg_fan(self, widget):
        self._fan_widgets.append(widget)
        return widget

    # === SAYFA: KONTROL ===
    def _build_control_page(self) -> ctk.CTkFrame:
        p = ctk.CTkFrame(self.page_host, fg_color="transparent")
        p.grid_columnconfigure(0, weight=1)
        p.grid_columnconfigure(1, weight=1)
        p.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(p, corner_radius=8)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 5))

        self.pos_banner = ctk.CTkLabel(
            left, text="X: 0.00   Y: 0.00   Z: 0.00   E: 0.00",
            font=ctk.CTkFont(family="DejaVu Sans Mono", size=14, weight="bold"),
            fg_color="#262626", corner_radius=6, pady=10,
        )
        self.pos_banner.pack(fill="x", padx=12, pady=(12, 8))

        sf = ctk.CTkFrame(left, fg_color="#262626")
        sf.pack(fill="x", padx=12, pady=4)
        ctk.CTkLabel(sf, text="Adim (mm):").pack(side="left", padx=10, pady=8)
        self.step_seg = ctk.CTkSegmentedButton(sf, values=["0.1", "1", "10", "50"])
        self.step_seg.set(str(int(self.cfg.jog_step)) if self.cfg.jog_step >= 1 else str(self.cfg.jog_step))
        self.step_seg.pack(side="right", padx=10, pady=8)

        ff = ctk.CTkFrame(left, fg_color="#262626")
        ff.pack(fill="x", padx=12, pady=4)
        for lbl, attr, val in (("XY Hiz:", "xy_feed_entry", self.cfg.xy_feed), ("Z Hiz:", "z_feed_entry", self.cfg.z_feed), ("E Hiz:", "e_feed_entry", self.cfg.e_feed)):
            ctk.CTkLabel(ff, text=lbl).pack(side="left", padx=(10, 3), pady=8)
            ent = ctk.CTkEntry(ff, width=62)
            ent.insert(0, str(val))
            ent.pack(side="left", padx=(0, 6))
            setattr(self, attr, ent)

        jg = ctk.CTkFrame(left, fg_color="#262626")
        jg.pack(fill="x", padx=12, pady=4)
        jg.grid_columnconfigure((0, 1), weight=1)

        def home_xy():
            self._run_exclusive(["G28 X Y"], "Home XY")

        pad = JogPad(jg, lambda axis, sign: self._jog(axis, sign), home_xy, bg="#262626")
        self._reg_motion(pad).grid(row=0, column=0, rowspan=3, padx=8, pady=4)
        for row, (text, cmd, color) in enumerate((
            ("\u25b2  Z yukar\u0131", lambda: self._jog("Z", -1), "#2f3237"),
            ("\u2302  Home Z", lambda: self._run_exclusive(["G28 Z"], "Home Z"), "#1565c0"),
            ("\u25bc  Z a\u015fa\u011f\u0131", lambda: self._jog("Z", 1), "#2f3237"),
        )):
            btn = ctk.CTkButton(jg, text=text, width=110, height=40, fg_color=color, command=cmd)
            self._reg_motion(btn).grid(row=row, column=1, padx=8, pady=4)

        ex = ctk.CTkFrame(left, fg_color="#262626")
        ex.pack(fill="x", padx=12, pady=4)
        ctk.CTkLabel(ex, text="Ekstruder (mm):").pack(side="left", padx=10, pady=8)
        self.e_step_entry = ctk.CTkEntry(ex, width=56)
        self.e_step_entry.insert(0, str(self.cfg.e_step))
        self.e_step_entry.pack(side="left", padx=4)
        self._reg_motion(ctk.CTkButton(ex, text="Geri (-E)", width=88, command=lambda: self._jog_e(-1))).pack(side="left", padx=6)
        self._reg_motion(ctk.CTkButton(ex, text="Ileri (+E)", width=88, command=lambda: self._jog_e(1))).pack(side="left", padx=4)

        act = ctk.CTkFrame(left, fg_color="transparent")
        act.pack(fill="x", padx=12, pady=8)
        act.grid_columnconfigure((0, 1, 2), weight=1)
        self._reg_motion(ctk.CTkButton(act, text="Home Tumu (G28)", height=36, command=lambda: self._run_exclusive(["G28"], "Home"))).grid(row=0, column=0, sticky="ew", padx=3, pady=3)
        self._reg_motion(ctk.CTkButton(act, text="Home X", height=36, fg_color="#374151", command=lambda: self._run_exclusive(["G28 X"], "Home X"))).grid(row=0, column=1, sticky="ew", padx=3, pady=3)
        self._reg_motion(ctk.CTkButton(act, text="Home Y", height=36, fg_color="#374151", command=lambda: self._run_exclusive(["G28 Y"], "Home Y"))).grid(row=0, column=2, sticky="ew", padx=3, pady=3)
        self._reg_motion(ctk.CTkButton(act, text="Motor Ac (M17)", height=34, fg_color="#15803d", command=lambda: self._run_exclusive(["M17"], "M17"))).grid(row=1, column=0, sticky="ew", padx=3, pady=3)
        self._reg_motion(ctk.CTkButton(act, text="Motor Kes (M18)", height=34, fg_color="#b45309", command=lambda: self._run_exclusive(["M18"], "M18"))).grid(row=1, column=1, sticky="ew", padx=3, pady=3)
        self._reg_motion(ctk.CTkButton(act, text="Konum (M114)", height=34, fg_color="#374151", command=lambda: self._run_exclusive(["M114"], "M114"))).grid(row=1, column=2, sticky="ew", padx=3, pady=3)
        self._reg_motion(ctk.CTkButton(act, text="Sensorleri Ac (M120)", height=32, fg_color="#0369a1", command=lambda: self._run_exclusive(["M120"], "M120"))).grid(row=2, column=0, sticky="ew", padx=3, pady=3)
        self._reg_motion(ctk.CTkButton(act, text="Sensor Kapat (M121)", height=32, fg_color="#475569", command=lambda: self._run_exclusive(["M121"], "M121"))).grid(row=2, column=1, sticky="ew", padx=3, pady=3)
        self.btn_qstop = ctk.CTkButton(act, text="Hizli Dur (M410)", height=32, fg_color="#991b1b", command=self._quick_stop)
        self.btn_qstop.grid(row=2, column=2, sticky="ew", padx=3, pady=3)

        # Sag: Canli X-Y + Dikey Z Haritasi ve Hizli Konumlar
        right = ctk.CTkFrame(p, corner_radius=8)
        right.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        right.grid_rowconfigure(1, weight=1)
        right.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            right, text="Canli Nozul Konumu (X, Y ve Z)",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 4))

        self.ctrl_bed_view = BedPreview2D(right, self.cfg.bed_x, self.cfg.bed_y, self.cfg.bed_z)
        self.ctrl_bed_view.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 6))

        qcard = ctk.CTkFrame(right, fg_color="#262626", corner_radius=6)
        qcard.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 10))
        for c in range(4):
            qcard.grid_columnconfigure(c, weight=1)

        ctk.CTkLabel(
            qcard, text="Hizli Konumlar",
            font=ctk.CTkFont(size=12, weight="bold"), text_color="#d1d5db",
        ).grid(row=0, column=0, columnspan=4, sticky="w", padx=10, pady=(6, 3))

        self._reg_motion(ctk.CTkButton(qcard, text="Merkez", height=32, fg_color="#0f766e", command=lambda: self._goto_quick("center"))).grid(row=1, column=0, sticky="ew", padx=4, pady=3)
        self._reg_motion(ctk.CTkButton(qcard, text="Park (0,0)", height=32, fg_color="#374151", command=lambda: self._goto_quick("park"))).grid(row=1, column=1, sticky="ew", padx=4, pady=3)
        self._reg_motion(ctk.CTkButton(qcard, text="Bakim (Z50)", height=32, fg_color="#1976d2", command=lambda: self._goto_quick("service"))).grid(row=1, column=2, sticky="ew", padx=4, pady=3)
        self._reg_motion(ctk.CTkButton(qcard, text="Tabla Z100", height=32, fg_color="#1565c0", command=lambda: self._goto_quick("drop100"))).grid(row=1, column=3, sticky="ew", padx=4, pady=3)

        self._reg_motion(ctk.CTkButton(qcard, text="Sol-On", height=30, fg_color="#2f3237", command=lambda: self._goto_quick("FL"))).grid(row=2, column=0, sticky="ew", padx=4, pady=(2, 8))
        self._reg_motion(ctk.CTkButton(qcard, text="Sag-On", height=30, fg_color="#2f3237", command=lambda: self._goto_quick("FR"))).grid(row=2, column=1, sticky="ew", padx=4, pady=(2, 8))
        self._reg_motion(ctk.CTkButton(qcard, text="Sol-Arka", height=30, fg_color="#2f3237", command=lambda: self._goto_quick("BL"))).grid(row=2, column=2, sticky="ew", padx=4, pady=(2, 8))
        self._reg_motion(ctk.CTkButton(qcard, text="Sag-Arka", height=30, fg_color="#2f3237", command=lambda: self._goto_quick("BR"))).grid(row=2, column=3, sticky="ew", padx=4, pady=(2, 8))
        return p

    # === SAYFA: SICAKLIK ===
    def _build_temp_page(self) -> ctk.CTkFrame:
        p = ctk.CTkFrame(self.page_host, corner_radius=8)
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(1, weight=1)

        hdr = ctk.CTkFrame(p, fg_color="transparent")
        hdr.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))
        ctk.CTkLabel(hdr, text="Pencere:", font=ctk.CTkFont(weight="bold")).pack(side="left", padx=(0, 6))
        self.win_seg = ctk.CTkSegmentedButton(hdr, values=["2 dk", "5 dk", "15 dk"], command=self._on_window_change)
        self.win_seg.set(f"{self.cfg.graph_window // 60} dk" if self.cfg.graph_window in (120, 300, 900) else "5 dk")
        self.win_seg.pack(side="left", padx=4)

        self.g_nz_var = ctk.BooleanVar(value=True)
        self.g_bd_var = ctk.BooleanVar(value=True)
        self.g_tg_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(hdr, text="Nozul", variable=self.g_nz_var, command=self._sync_graph_flags, width=70).pack(side="left", padx=10)
        ctk.CTkCheckBox(hdr, text="Tabla", variable=self.g_bd_var, command=self._sync_graph_flags, width=68).pack(side="left", padx=4)
        ctk.CTkCheckBox(hdr, text="Hedef", variable=self.g_tg_var, command=self._sync_graph_flags, width=70).pack(side="left", padx=4)
        ctk.CTkButton(hdr, text="CSV Disa Aktar", width=118, command=self._export_temp_csv).pack(side="right", padx=4)

        self.temp_graph = TempGraph(p)
        self.temp_graph.set_window(self.cfg.graph_window)
        self.temp_graph.grid(row=1, column=0, sticky="nsew", padx=12, pady=6)

        ctrl = ctk.CTkFrame(p, fg_color="#262626", corner_radius=6)
        ctrl.grid(row=2, column=0, sticky="ew", padx=12, pady=(4, 12))
        ctrl.grid_columnconfigure((0, 1, 2), weight=1)

        nz = ctk.CTkFrame(ctrl, fg_color="transparent")
        nz.grid(row=0, column=0, sticky="ew", padx=10, pady=10)
        ctk.CTkLabel(nz, text=f"Nozul (max {self.cfg.max_nozzle}°C)", font=ctk.CTkFont(weight="bold")).pack(anchor="w")
        nr = ctk.CTkFrame(nz, fg_color="transparent")
        nr.pack(fill="x", pady=4)
        self.nz_entry = ctk.CTkEntry(nr, width=76)
        self.nz_entry.insert(0, "200")
        self.nz_entry.bind("<Return>", lambda _e: self._set_nozzle())
        self.nz_entry.pack(side="left", padx=(0, 6))
        self._reg_motion(ctk.CTkButton(nr, text="Ayarla", width=86, fg_color="#b91c1c", command=self._set_nozzle)).pack(side="left", padx=2)
        self._reg_motion(ctk.CTkButton(nr, text="0°", width=46, fg_color="#374151", command=lambda: self._run_safe_raw("M104 S0"))).pack(side="left", padx=2)
        self._reg_motion(ctk.CTkButton(nz, text="Nozul PID AutoTune (200°C)", height=28, fg_color="#475569", command=lambda: self._pid_tune("E0", 200))).pack(fill="x", pady=(4, 0))

        bd = ctk.CTkFrame(ctrl, fg_color="transparent")
        bd.grid(row=0, column=1, sticky="ew", padx=10, pady=10)
        ctk.CTkLabel(bd, text=f"Tabla (max {self.cfg.max_bed}°C)", font=ctk.CTkFont(weight="bold")).pack(anchor="w")
        br = ctk.CTkFrame(bd, fg_color="transparent")
        br.pack(fill="x", pady=4)
        self.bd_entry = ctk.CTkEntry(br, width=76)
        self.bd_entry.insert(0, "60")
        self.bd_entry.bind("<Return>", lambda _e: self._set_bed())
        self.bd_entry.pack(side="left", padx=(0, 6))
        self._reg_motion(ctk.CTkButton(br, text="Ayarla", width=86, fg_color="#0369a1", command=self._set_bed)).pack(side="left", padx=2)
        self._reg_motion(ctk.CTkButton(br, text="0°", width=46, fg_color="#374151", command=lambda: self._run_safe_raw("M140 S0"))).pack(side="left", padx=2)
        self._reg_motion(ctk.CTkButton(bd, text="Tabla PID AutoTune (60°C)", height=28, fg_color="#475569", command=lambda: self._pid_tune("E-1", 60))).pack(fill="x", pady=(4, 0))

        mf = ctk.CTkFrame(ctrl, fg_color="transparent")
        mf.grid(row=0, column=2, sticky="ew", padx=10, pady=10)
        ctk.CTkLabel(mf, text="Onayarlar & Sogutma Fani (Anlik)", font=ctk.CTkFont(weight="bold")).pack(anchor="w")
        pr = ctk.CTkFrame(mf, fg_color="transparent")
        pr.pack(fill="x", pady=4)
        for name, (nt, bt) in self.cfg.presets.items():
            self._reg_motion(ctk.CTkButton(pr, text=name, width=54, height=28, command=lambda n=nt, b=bt: self._apply_preset(n, b))).pack(side="left", padx=2)
        self._reg_motion(ctk.CTkButton(pr, text="Sogut", width=56, height=28, fg_color="#374151", command=lambda: self._apply_preset(0, 0))).pack(side="left", padx=2)

        fr = ctk.CTkFrame(mf, fg_color="transparent")
        fr.pack(fill="x", pady=(4, 0))
        self.fan_lbl = ctk.CTkLabel(fr, text="Fan %0", width=62)
        self.fan_lbl.pack(side="left")
        self.fan_slider = self._reg_fan(
            ctk.CTkSlider(fr, from_=0, to=255, number_of_steps=51, command=self._on_fan_slide)
        )
        self.fan_slider.set(0)
        self.fan_slider.bind("<ButtonRelease-1>", lambda _e: self._flush_fan_cmd())
        self.fan_slider.pack(side="left", fill="x", expand=True, padx=6)
        self._reg_fan(ctk.CTkButton(fr, text="%0", width=38, height=26, fg_color="#374151", command=lambda: self._set_fan_preset(0))).pack(side="left", padx=1)
        self._reg_fan(ctk.CTkButton(fr, text="%50", width=44, height=26, fg_color="#0369a1", command=lambda: self._set_fan_preset(128))).pack(side="left", padx=1)
        self._reg_fan(ctk.CTkButton(fr, text="%100", width=48, height=26, fg_color="#0284c7", command=lambda: self._set_fan_preset(255))).pack(side="left", padx=1)
        return p

    # === SAYFA: KALIBRASYON ===
    def _build_calib_page(self) -> ctk.CTkFrame:
        p = ctk.CTkFrame(self.page_host, fg_color="transparent")
        p.grid_columnconfigure((0, 1), weight=1)
        p.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(p, corner_radius=8)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 5))

        ctk.CTkLabel(left, text="4-Kose Manuel Tabla Ayari", font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=12, pady=(12, 4))
        ctk.CTkLabel(left, text="Once Home (G28) yapin. Kagit testi icin nozulu koseye guvenli goturur.", text_color="#9ca3af", font=ctk.CTkFont(size=11)).pack(anchor="w", padx=12)

        lv_cfg = ctk.CTkFrame(left, fg_color="transparent")
        lv_cfg.pack(fill="x", padx=12, pady=6)
        ctk.CTkLabel(lv_cfg, text="Kenar Boslugu (mm):").pack(side="left")
        self.lv_margin = ctk.CTkEntry(lv_cfg, width=60)
        self.lv_margin.insert(0, str(self.cfg.level_margin))
        self.lv_margin.pack(side="left", padx=(4, 14))
        ctk.CTkLabel(lv_cfg, text="Z Kalkis (mm):").pack(side="left")
        self.lv_zhop = ctk.CTkEntry(lv_cfg, width=56)
        self.lv_zhop.insert(0, str(self.cfg.level_z_hop))
        self.lv_zhop.pack(side="left", padx=4)

        lv_grid = ctk.CTkFrame(left, fg_color="#262626")
        lv_grid.pack(fill="x", padx=12, pady=6)
        lv_grid.grid_columnconfigure((0, 1, 2), weight=1)
        self._reg_motion(ctk.CTkButton(lv_grid, text="Sol-Arka", height=38, command=lambda: self._goto_corner("BL"))).grid(row=0, column=0, sticky="ew", padx=6, pady=6)
        self._reg_motion(ctk.CTkButton(lv_grid, text="Sag-Arka", height=38, command=lambda: self._goto_corner("BR"))).grid(row=0, column=2, sticky="ew", padx=6, pady=6)
        self._reg_motion(ctk.CTkButton(lv_grid, text="Merkez", height=38, fg_color="#0f766e", command=lambda: self._goto_corner("C"))).grid(row=1, column=1, sticky="ew", padx=6, pady=4)
        self._reg_motion(ctk.CTkButton(lv_grid, text="Sol-On", height=38, command=lambda: self._goto_corner("FL"))).grid(row=2, column=0, sticky="ew", padx=6, pady=6)
        self._reg_motion(ctk.CTkButton(lv_grid, text="Sag-On", height=38, command=lambda: self._goto_corner("FR"))).grid(row=2, column=2, sticky="ew", padx=6, pady=6)

        ec = ctk.CTkFrame(left, fg_color="#262626")
        ec.pack(fill="x", padx=12, pady=(14, 12))
        ctk.CTkLabel(ec, text="E-Step Hesaplayici (Extruder Kalibrasyonu)", font=ctk.CTkFont(size=13, weight="bold")).pack(anchor="w", padx=10, pady=(10, 4))
        er = ctk.CTkFrame(ec, fg_color="transparent")
        er.pack(fill="x", padx=10, pady=4)
        self.es_req = ctk.CTkEntry(er, width=74, placeholder_text="100")
        self.es_req.insert(0, "100")
        self.es_rem = ctk.CTkEntry(er, width=74, placeholder_text="Kalan mm")
        self.es_rem.insert(0, "20")
        self.es_cur = ctk.CTkEntry(er, width=74)
        self.es_cur.insert(0, "100")
        for lbl, wid in (("Istenen:", self.es_req), ("Kalan:", self.es_rem), ("Mevcut E:", self.es_cur)):
            ctk.CTkLabel(er, text=lbl, font=ctk.CTkFont(size=11)).pack(side="left", padx=(4, 2))
            wid.pack(side="left", padx=(0, 6))
        self.es_result = ctk.CTkLabel(ec, text="120 mm isaretleyip G1 E100 F100 sonrasi kalan mm'yi girin.", text_color="#9ca3af", font=ctk.CTkFont(size=11))
        self.es_result.pack(anchor="w", padx=10, pady=2)
        eb = ctk.CTkFrame(ec, fg_color="transparent")
        eb.pack(fill="x", padx=10, pady=(4, 10))
        ctk.CTkButton(eb, text="Hesapla", width=110, command=self._calc_esteps).pack(side="left", padx=(0, 6))
        self._reg_motion(ctk.CTkButton(eb, text="Hesaplanan E'yi Kaydet (M500)", fg_color="#15803d", command=self._apply_calc_esteps)).pack(side="left", fill="x", expand=True)

        right = ctk.CTkFrame(p, corner_radius=8)
        right.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        ctk.CTkLabel(right, text="Marlin Hareket & PID Parametreleri (M503)", font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=12, pady=(12, 4))
        self._reg_motion(ctk.CTkButton(right, text="Yazicidan Oku (M503)", height=32, command=lambda: self._run_exclusive(["M503"], "M503"))).pack(fill="x", padx=12, pady=(2, 8))

        self.param_entries: Dict[str, Dict[str, ctk.CTkEntry]] = {}
        sections = [
            ("M92", "Adim / mm (M92)", ("X", "Y", "Z", "E")),
            ("M203", "Max Hiz mm/s (M203)", ("X", "Y", "Z", "E")),
            ("M201", "Max Ivme (M201)", ("X", "Y", "Z", "E")),
            ("M205", "Max Jerk (M205)", ("X", "Y", "Z", "E")),
            ("M301", "Nozul PID (M301)", ("P", "I", "D")),
        ]
        for code, title, keys in sections:
            box = ctk.CTkFrame(right, fg_color="#262626")
            box.pack(fill="x", padx=12, pady=3)
            ctk.CTkLabel(box, text=title, width=155, anchor="w", font=ctk.CTkFont(size=12, weight="bold")).pack(side="left", padx=8, pady=7)
            self.param_entries[code] = {}
            defaults = getattr(self.printer, code.lower())
            for k in keys:
                ctk.CTkLabel(box, text=k, font=ctk.CTkFont(size=11)).pack(side="left", padx=(4, 1))
                ent = ctk.CTkEntry(box, width=56)
                ent.insert(0, f"{defaults[k]:.2f}")
                ent.pack(side="left", padx=(0, 3))
                self.param_entries[code][k] = ent

        self._reg_motion(ctk.CTkButton(right, text="Tumunu Uygula & EEPROM Kaydet (M500)", height=38, fg_color="#15803d", command=self._apply_all_params)).pack(fill="x", padx=12, pady=(12, 10))
        return p

    # === SAYFA: BASKI ===
    def _build_print_page(self) -> ctk.CTkFrame:
        p = ctk.CTkFrame(self.page_host, corner_radius=8)
        p.grid_columnconfigure(0, weight=0, minsize=360)
        p.grid_columnconfigure(1, weight=1)
        p.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(p, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 5))

        ctk.CTkButton(left, text="G-code Dosyasi Sec (Ctrl+O)", height=40, command=self._select_gcode).pack(fill="x", padx=12, pady=(12, 6))
        self.meta_box = ctk.CTkLabel(
            left, text="Dosya secilmedi.", justify="left", anchor="w",
            fg_color="#262626", corner_radius=6, padx=12, pady=10,
            font=ctk.CTkFont(family="DejaVu Sans Mono", size=11),
        )
        self.meta_box.pack(fill="x", padx=12, pady=4)
        self.bounds_warn = ctk.CTkLabel(left, text="", text_color="#f87171", font=ctk.CTkFont(size=11, weight="bold"))
        self.bounds_warn.pack(anchor="w", padx=12)

        self.checksum_var = ctk.BooleanVar(value=self.cfg.use_checksum)
        ctk.CTkCheckBox(left, text="Satir numarasi + XOR Checksum (M110)", variable=self.checksum_var).pack(anchor="w", padx=12, pady=8)

        pr = ctk.CTkFrame(left, fg_color="#262626")
        pr.pack(fill="x", padx=12, pady=6)
        self.progress = ctk.CTkProgressBar(pr)
        self.progress.set(0)
        self.progress.pack(fill="x", padx=10, pady=(12, 6))
        self.print_stats = ctk.CTkLabel(pr, text="%0.0  |  Satir: 0 / 0\nGecen: 00:00  |  Kalan: --:--  |  Katman: -", justify="left")
        self.print_stats.pack(anchor="w", padx=10, pady=(0, 10))

        bc = ctk.CTkFrame(left, fg_color="transparent")
        bc.pack(fill="x", padx=12, pady=8)
        bc.grid_columnconfigure((0, 1, 2), weight=1)
        self.btn_start = self._reg_motion(ctk.CTkButton(bc, text="Baslat", height=42, fg_color="#15803d", command=self._start_print))
        self.btn_start.grid(row=0, column=0, sticky="ew", padx=3)
        self.btn_pause = ctk.CTkButton(bc, text="Duraklat", height=42, fg_color="#b45309", state="disabled", command=self._toggle_pause)
        self.btn_pause.grid(row=0, column=1, sticky="ew", padx=3)
        self.btn_cancel = ctk.CTkButton(bc, text="Iptal", height=42, fg_color="#b91c1c", state="disabled", command=self.engine.cancel_print)
        self.btn_cancel.grid(row=0, column=2, sticky="ew", padx=3)

        right = ctk.CTkFrame(p, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        right.grid_rowconfigure(1, weight=1)
        right.grid_columnconfigure(0, weight=1)

        lh = ctk.CTkFrame(right, fg_color="transparent")
        lh.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))
        self.layer_lbl = ctk.CTkLabel(lh, text="Onizleme: Tum Katmanlar", font=ctk.CTkFont(weight="bold"))
        self.layer_lbl.pack(side="left")
        self.all_layers_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(lh, text="Tum Katmanlar", variable=self.all_layers_var, command=self._on_layer_mode).pack(side="right")

        self.print_bed_view = BedPreview2D(right, self.cfg.bed_x, self.cfg.bed_y, self.cfg.bed_z)
        self.print_bed_view.grid(row=1, column=0, sticky="nsew", padx=12, pady=4)

        self.layer_slider = ctk.CTkSlider(right, from_=1, to=1, number_of_steps=1, command=self._on_layer_slide, state="disabled")
        self.layer_slider.grid(row=2, column=0, sticky="ew", padx=14, pady=(4, 12))
        return p

    # === SAYFA: TESHIS ===
    def _build_diag_page(self) -> ctk.CTkFrame:
        p = ctk.CTkFrame(self.page_host, corner_radius=8)
        p.grid_columnconfigure(0, weight=1)

        es_box = ctk.CTkFrame(p, fg_color="#262626")
        es_box.pack(fill="x", padx=14, pady=(14, 8))
        ctk.CTkLabel(es_box, text="Canli Endstop Durumu (M119)", font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=12, pady=(10, 6))
        grid = ctk.CTkFrame(es_box, fg_color="transparent")
        grid.pack(fill="x", padx=10, pady=(0, 10))
        grid.grid_columnconfigure((0, 1, 2), weight=1)
        for idx, es in enumerate(("x_min", "y_min", "z_min")):
            card = ctk.CTkLabel(
                grid, text=f"{es}\nBILINMIYOR", fg_color="#374151", corner_radius=6,
                height=58, font=ctk.CTkFont(size=13, weight="bold"),
            )
            card.grid(row=0, column=idx, sticky="ew", padx=5)
            self._endstop_cards[es] = card

        btns = ctk.CTkFrame(p, fg_color="transparent")
        btns.pack(fill="x", padx=14, pady=6)
        btns.grid_columnconfigure((0, 1, 2), weight=1)
        self._reg_motion(ctk.CTkButton(btns, text="Tam Teshis (Ctrl+D)", height=40, command=self._run_full_diag)).grid(row=0, column=0, sticky="ew", padx=4, pady=4)
        self._reg_motion(ctk.CTkButton(btns, text="M119 Endstop Oku", height=40, command=lambda: self._run_exclusive(["M119"], "M119"))).grid(row=0, column=1, sticky="ew", padx=4, pady=4)
        ctk.CTkButton(btns, text="Raporu Kopyala", height=40, fg_color="#4f46e5", command=self._copy_diag).grid(row=0, column=2, sticky="ew", padx=4, pady=4)
        self._reg_motion(ctk.CTkButton(btns, text="EEPROM Sifirla+Kaydet\n(M502 + M500)", height=40, fg_color="#b45309", command=lambda: self._run_exclusive(["M502", "M500", "M503"], "EEPROM Reset"))).grid(row=1, column=0, sticky="ew", padx=4, pady=4)
        self._reg_motion(ctk.CTkButton(btns, text="EEPROM Kaydet (M500)", height=40, fg_color="#15803d", command=lambda: self._run_exclusive(["M500"], "M500"))).grid(row=1, column=1, sticky="ew", padx=4, pady=4)
        ctk.CTkButton(btns, text="Raporu Disa Aktar (.txt)", height=40, fg_color="#374151", command=self._save_diag_txt).grid(row=1, column=2, sticky="ew", padx=4, pady=4)

        self.fw_label = ctk.CTkLabel(
            p, text="Firmware: -   |   Makine: Rigid3D Zero2   |   Yetkiler: -",
            justify="left", anchor="w", fg_color="#262626", corner_radius=6, padx=12, pady=10,
            font=ctk.CTkFont(family="DejaVu Sans Mono", size=11),
        )
        self.fw_label.pack(fill="x", padx=14, pady=8)

        lcd = ctk.CTkFrame(p, fg_color="#262626")
        lcd.pack(fill="x", padx=14, pady=6)
        ctk.CTkLabel(lcd, text="2004 LCD Mesaj Testi (M117)", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=12, pady=(8, 4))
        lr = ctk.CTkFrame(lcd, fg_color="transparent")
        lr.pack(fill="x", padx=12, pady=(0, 10))
        self.lcd_entry = ctk.CTkEntry(lr)
        self.lcd_entry.insert(0, "RIGID3D ZERO2 HAZIR")
        self.lcd_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self._reg_motion(ctk.CTkButton(lr, text="Ekrana Yaz", width=108, command=lambda: self._run_safe_raw(f"M117 {self.lcd_entry.get().strip()}"))).pack(side="right")
        return p

    # === SAYFA: AYARLAR ===
    def _build_settings_page(self) -> ctk.CTkFrame:
        p = ctk.CTkFrame(self.page_host, corner_radius=8)
        ctk.CTkLabel(p, text="Uygulama ve Yazici Ayarlari", font=ctk.CTkFont(size=15, weight="bold")).pack(anchor="w", padx=16, pady=(14, 8))

        grid = ctk.CTkFrame(p, fg_color="#262626")
        grid.pack(fill="x", padx=16, pady=6)
        fields = [
            ("Tabla X (mm):", "set_bx", str(self.cfg.bed_x)),
            ("Tabla Y (mm):", "set_by", str(self.cfg.bed_y)),
            ("Tabla Z (mm):", "set_bz", str(self.cfg.bed_z)),
            ("Max Nozul Guvenlik (°C):", "set_mn", str(self.cfg.max_nozzle)),
            ("Max Tabla Guvenlik (°C):", "set_mb", str(self.cfg.max_bed)),
            ("Varsayilan XY Hiz (mm/dk):", "set_xyf", str(self.cfg.xy_feed)),
            ("Varsayilan Z Hiz (mm/dk):", "set_zf", str(self.cfg.z_feed)),
        ]
        for r, (lbl, attr, val) in enumerate(fields):
            ctk.CTkLabel(grid, text=lbl, width=210, anchor="w").grid(row=r, column=0, padx=14, pady=6, sticky="w")
            ent = ctk.CTkEntry(grid, width=120)
            ent.insert(0, val)
            ent.grid(row=r, column=1, padx=14, pady=6, sticky="w")
            setattr(self, attr, ent)

        ctk.CTkButton(p, text="Ayarlari Kaydet (settings.json)", height=38, fg_color="#15803d", command=self._save_settings_ui).pack(anchor="w", padx=16, pady=12)
        ctk.CTkLabel(p, text=f"Log Dosyasi: {LOG_DIR / 'rigid3d_studio.log'}", text_color="#9ca3af", font=ctk.CTkFont(size=11)).pack(anchor="w", padx=16, pady=4)
        return p

    # === PORT & BAGLANTI ===
    def _refresh_ports(self) -> None:
        ports = list_serial_ports()
        devs = [p["device"] for p in ports]
        if not devs:
            self.port_menu.configure(values=["Port yok"])
            self.port_menu.set("Port yok")
        else:
            self.port_menu.configure(values=devs)
            if self.cfg.port in devs:
                self.port_menu.set(self.cfg.port)
            elif "/dev/ttyACM0" in devs:
                self.port_menu.set("/dev/ttyACM0")
            else:
                self.port_menu.set(devs[0])

    def _toggle_connect(self) -> None:
        if self.printer.connected:
            if self.printer.printing and not messagebox.askyesno("Baski Suruyor", "Baski iptal edilip baglanti kesilsin mi?"):
                return
            self.engine.disconnect()
            return

        port = self.port_menu.get()
        if not port or port == "Port yok":
            self._log("[HATA] Gecerli seri port secin.", "err")
            return
        baud = int(self.baud_menu.get())
        self.cfg.port, self.cfg.baud = port, baud
        save_config(self.cfg)
        self.autoreport_enabled = False
        self._last_sent_fan = None
        self.temp_graph.clear_data()
        self.btn_connect.configure(state="disabled", text="Baglaniyor...")
        self.engine.connect_async(port, baud)

    def _sync_ui_locks(self) -> None:
        can_move = self.printer.connected and not self.printer.busy and not self.printer.printing and not self.printer.halted
        m_state = "normal" if can_move else "disabled"
        for w in self._motion_widgets:
            w.configure(state=m_state)

        can_fan = self.printer.connected and not self.printer.halted
        f_state = "normal" if can_fan else "disabled"
        for w in self._fan_widgets:
            w.configure(state=f_state)

        self.btn_estop.configure(state="normal" if self.printer.connected else "disabled")
        self.btn_qstop.configure(state="normal" if (self.printer.connected and not self.printer.halted) else "disabled")

        if not self.printer.connected:
            self.state_badge.configure(text="BAGLI DEGIL", fg_color="#374151")
        elif self.printer.halted:
            self.state_badge.configure(text="KILITLI (HALT)", fg_color="#991b1b")
        elif self.printer.printing:
            txt = "DURAKLATILDI" if self.printer.paused else "BASKIDA"
            col = "#b45309" if self.printer.paused else "#1976d2"
            self.state_badge.configure(text=txt, fg_color=col)
        elif self.printer.busy:
            self.state_badge.configure(text=self.printer.busy_label[:16].upper(), fg_color="#0e7490")
        else:
            self.state_badge.configure(text="HAZIR", fg_color="#15803d")

    # === KONSOL & OLAY KUYRUGU ===
    def _log(self, text: str, tag: str = "rx") -> None:
        tb = self.console._textbox
        self.console.configure(state="normal")
        tb.insert("end", text + "\n", tag)
        lines = int(tb.index("end-1c").split(".")[0])
        if lines > 1600:
            tb.delete("1.0", f"{lines - 1200}.0")
        tb.see("end")
        self.console.configure(state="disabled")

    def _clear_console(self) -> None:
        self.console.configure(state="normal")
        self.console._textbox.delete("1.0", "end")
        self.console.configure(state="disabled")

    def _drain_events(self) -> None:
        if self._closing:
            return
        for _ in range(150):
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break

            if kind == "connected":
                self.printer.connected = True
                self.printer.halted = False
                self.btn_connect.configure(state="normal", text="Baglantiyi Kes", fg_color="#4b5563")
                self._log(f"[SISTEM] Baglandi: {payload}", "ok")
                self._sync_ui_locks()
            elif kind == "disconnected":
                self.printer.connected = False
                self.printer.busy = False
                self.printer.printing = False
                self.printer.paused = False
                self.autoreport_enabled = False
                self._last_sent_fan = None
                self.btn_connect.configure(state="normal", text="Baglan", fg_color="#1f6aa5")
                self.btn_pause.configure(state="disabled", text="Duraklat")
                self.btn_cancel.configure(state="disabled")
                self._sync_ui_locks()
            elif kind == "busy":
                is_b, lbl = payload
                self.printer.busy = is_b
                self.printer.busy_label = lbl
                self._sync_ui_locks()
            elif kind == "homed":
                for ax in payload:
                    self.printer.homed[ax] = True
            elif kind == "sys":
                self._log(f"[SISTEM] {payload}", "sys")
            elif kind == "err":
                self._log(f"[HATA] {payload}", "err")
                self._sync_ui_locks()
            elif kind == "tx":
                self._log(f">> {payload}", "tx")
            elif kind == "rx":
                self._handle_rx(payload)
            elif kind == "print_state":
                self.printer.printing = payload in ("printing", "paused")
                self.printer.paused = (payload == "paused")
                self.btn_pause.configure(
                    state="normal" if self.printer.printing else "disabled",
                    text="Devam Et" if self.printer.paused else "Duraklat",
                )
                self.btn_cancel.configure(state="normal" if self.printer.printing else "disabled")
                self._sync_ui_locks()
            elif kind == "print_progress":
                idx, total, cmd, elapsed, px, py, pz = payload
                pct = idx / total if total > 0 else 0.0
                eta = (elapsed / pct - elapsed) if pct > 0.005 else 0.0
                lyr_txt = "-"
                if self.program and idx - 1 < len(self.program.line_to_layer):
                    li = self.program.line_to_layer[idx - 1]
                    lyr_txt = f"{li + 1}/{len(self.program.layers)}"
                    if not self.all_layers_var.get():
                        self.print_bed_view.set_layer(li)
                self.progress.set(pct)
                self.print_stats.configure(
                    text=f"%{pct * 100:.1f}  |  Satir: {idx} / {total}\nGecen: {_fmt_dur(elapsed)}  |  Kalan: {_fmt_dur(eta) if pct > 0.005 else '--:--'}  |  Katman: {lyr_txt}"
                )
                self.printer.pos["X"], self.printer.pos["Y"], self.printer.pos["Z"] = px, py, pz
                self.pos_banner.configure(text=f"X: {px:.2f}   Y: {py:.2f}   Z: {pz:.2f}   E: {self.printer.pos['E']:.2f}")
                self.side_pos.configure(text=f"X: {px:.1f}\nY: {py:.1f}\nZ: {pz:.1f}")
                self.ctrl_bed_view.set_toolhead(px, py, pz)
                self.print_bed_view.set_toolhead(px, py, pz)
            elif kind == "print_done":
                ok_flag, msg = payload
                self._log(f"[SISTEM] {msg}", "ok" if ok_flag else "err")

        self.after(50, self._drain_events)

    def _handle_rx(self, line: str) -> None:
        info = parse_line(self.printer, line)
        upd = info["updated"]

        if "caps" in upd:
            if self.printer.caps.get("AUTOREPORT_TEMP") and not self.autoreport_enabled:
                self.autoreport_enabled = True
                self.engine.send_raw("M155 S2", log_tx=False)
                self._log("[SISTEM] Otomatik sicaklik bildirimi (M155 S2) acildi.", "sys")
            caps_on = ", ".join(k for k, v in self.printer.caps.items() if v)
            self.fw_label.configure(
                text=f"Firmware: {self.printer.firmware_name}  |  Makine: {self.printer.machine_type}\nYetkiler: {caps_on or '-'}"
            )

        if "temp" in upd:
            self.nozzle_pill.configure(
                text=f"Nozul: {self.printer.t_cur:.1f}/{self.printer.t_tgt:.0f}° [%{self.printer.t_pwm}]",
                fg_color="#b91c1c" if self.printer.t_tgt > 0 else "#5c1f1f",
            )
            self.bed_pill.configure(
                text=f"Tabla: {self.printer.b_cur:.1f}/{self.printer.b_tgt:.0f}° [%{self.printer.b_pwm}]",
                fg_color="#0284c7" if self.printer.b_tgt > 0 else "#1e3a5f",
            )
            self.temp_graph.add_sample(self.printer.t_cur, self.printer.t_tgt, self.printer.b_cur, self.printer.b_tgt)

        if "pos" in upd:
            p = self.printer.pos
            self.pos_banner.configure(text=f"X: {p['X']:.2f}   Y: {p['Y']:.2f}   Z: {p['Z']:.2f}   E: {p['E']:.2f}")
            self.side_pos.configure(text=f"X: {p['X']:.1f}\nY: {p['Y']:.1f}\nZ: {p['Z']:.1f}")
            self.ctrl_bed_view.set_toolhead(p["X"], p["Y"], p["Z"])
            self.print_bed_view.set_toolhead(p["X"], p["Y"], p["Z"])

        if "endstop" in upd:
            for es, val in self.printer.endstops.items():
                col = "#dc2626" if val == "TRIGGERED" else ("#15803d" if val == "OPEN" else "#374151")
                if es in self._endstop_cards:
                    self._endstop_cards[es].configure(text=f"{es}\n{val}", fg_color=col)
                if es in self._side_es_dots:
                    self._side_es_dots[es].configure(fg_color=col)

        if "motion" in upd:
            for code in ("M92", "M203", "M201", "M205", "M301"):
                data = getattr(self.printer, code.lower())
                for k, ent in self.param_entries[code].items():
                    ent.delete(0, "end")
                    ent.insert(0, f"{data[k]:.2f}")
            self.es_cur.delete(0, "end")
            self.es_cur.insert(0, f"{self.printer.m92['E']:.2f}")

        if info["is_fatal"]:
            self._sync_ui_locks()

        if self.err_only_var.get() and not info["is_error"]:
            return
        if self.hide_temp_var.get() and info["is_temp"] and not info["is_error"]:
            return
        if self.hide_ok_var.get() and info["is_ok"] and not info["is_error"]:
            return

        if info["is_error"]:
            self._log(f"<< {line}", "err")
        elif "busy:" in line:
            self._log(f"<< {line}", "busy")
        elif info["is_ok"]:
            self._log(f"<< {line}", "ok")
        else:
            self._log(f"<< {line}", "rx")

    def _poll_status(self) -> None:
        if self._closing:
            return
        if self.printer.connected and not self.printer.busy and not self.printer.printing and not self.printer.halted and not self.autoreport_enabled:
            self.engine.send_raw("M105", log_tx=False)
        self.after(2500, self._poll_status)

    # === EYLEMLER ===
    def _run_exclusive(self, cmds: List[str], label: str) -> None:
        self.engine.send_exclusive(cmds, label)

    def _run_safe_raw(self, cmd: str) -> None:
        if not self.printer.connected:
            self._log("[SISTEM] Once yaziciya baglanin.", "sys")
            return
        if self.printer.printing and not cmd.startswith(("M104 S0", "M140 S0", "M107")):
            self._log("[SISTEM] Baski sirasinda bu komut engellendi.", "sys")
            return
        self.engine.send_raw(cmd, log_tx=True)

    def _send_console_quick(self, cmd: str) -> None:
        if cmd in ("M119", "M114", "M105", "M503"):
            self._run_exclusive([cmd], cmd)
        else:
            self._run_safe_raw(cmd)

    def _send_console_cmd(self) -> None:
        cmd = self.cmd_entry.get().strip()
        if not cmd:
            return
        self.cmd_history.append(cmd)
        self.history_idx = len(self.cmd_history)
        self.cmd_entry.delete(0, "end")
        up = cmd.upper()
        # Mutlak konumda sinirin otesindeki Z istegi sinira cekilir (orn. Z200 -> Z186)
        m = re.match(r"^(G0?[01]\b.*?Z\s*)(\d+(?:\.\d*)?)(.*)$", up)
        if m and self.engine.zguard.absolute and float(m.group(2)) > Z_LIMIT:
            cmd = up = f"{m.group(1)}{Z_LIMIT:.0f}{m.group(3)}"
            self._log(f"[SISTEM] Z istegi {Z_LIMIT:.0f} mm sinirina cekildi.", "sys")
        if up.startswith("M112"):
            self._emergency_stop()
        elif up.startswith("M410"):
            self._quick_stop()
        elif up.startswith(("G28", "G29", "M109", "M190", "M303")):
            self._run_exclusive([cmd], up.split()[0])
        else:
            self._run_safe_raw(cmd)

    def _history_up(self, _e) -> None:
        if self.cmd_history and self.history_idx > 0:
            self.history_idx -= 1
            self.cmd_entry.delete(0, "end")
            self.cmd_entry.insert(0, self.cmd_history[self.history_idx])

    def _history_down(self, _e) -> None:
        if self.cmd_history and self.history_idx < len(self.cmd_history) - 1:
            self.history_idx += 1
            self.cmd_entry.delete(0, "end")
            self.cmd_entry.insert(0, self.cmd_history[self.history_idx])
        else:
            self.history_idx = len(self.cmd_history)
            self.cmd_entry.delete(0, "end")

    def _jog(self, axis: str, sign: int) -> None:
        step = _to_float(self.step_seg.get(), 10.0) * sign
        feed = _to_float(self.z_feed_entry.get(), 150.0) if axis == "Z" else _to_float(self.xy_feed_entry.get(), 600.0)
        self._run_exclusive(["G91", f"G1 {axis}{step:.2f} F{feed:.0f}", "G90", "M114"], f"Jog {axis}")

    def _jog_e(self, sign: int) -> None:
        if self.printer.t_cur < 170.0:
            messagebox.showwarning("Soguk Ekstruder", f"Nozul su an {self.printer.t_cur:.1f}°C (<170°C). Marlin soguk hareketi engelleyecektir.")
            return
        step = _to_float(self.e_step_entry.get(), 5.0) * sign
        feed = _to_float(self.e_feed_entry.get(), 150.0)
        self._run_exclusive(["G91", f"G1 E{step:.2f} F{feed:.0f}", "G90", "M114"], "Jog E")

    def _emergency_stop(self) -> None:
        self.engine.emergency_stop()
        self._sync_ui_locks()

    def _quick_stop(self) -> None:
        self.engine.quick_stop()

    def _set_nozzle(self) -> None:
        val = max(0, min(self.cfg.max_nozzle, int(_to_float(self.nz_entry.get(), 0))))
        self._run_safe_raw(f"M104 S{val}")

    def _set_bed(self) -> None:
        val = max(0, min(self.cfg.max_bed, int(_to_float(self.bd_entry.get(), 0))))
        self._run_safe_raw(f"M140 S{val}")

    def _apply_preset(self, nz: int, bd: int) -> None:
        nz = min(nz, self.cfg.max_nozzle)
        bd = min(bd, self.cfg.max_bed)
        self.nz_entry.delete(0, "end")
        self.nz_entry.insert(0, str(nz))
        self.bd_entry.delete(0, "end")
        self.bd_entry.insert(0, str(bd))
        self._run_exclusive([f"M104 S{nz}", f"M140 S{bd}"], "Onayar")

    # Anlik fan kontrolu (debounce'lu, 'Uygula' gerektirmez)
    def _on_fan_slide(self, value: float) -> None:
        val = int(round(value))
        self.fan_lbl.configure(text=f"Fan %{int(round(val / 255 * 100))}")
        if self._fan_after_id is not None:
            try:
                self.after_cancel(self._fan_after_id)
            except Exception:
                pass
        self._fan_after_id = self.after(120, self._flush_fan_cmd)

    def _set_fan_preset(self, val: int) -> None:
        val = max(0, min(255, int(val)))
        self.fan_slider.set(val)
        self.fan_lbl.configure(text=f"Fan %{int(round(val / 255 * 100))}")
        self._flush_fan_cmd()

    def _flush_fan_cmd(self) -> None:
        if self._fan_after_id is not None:
            try:
                self.after_cancel(self._fan_after_id)
            except Exception:
                pass
            self._fan_after_id = None
        if not self.printer.connected or self.printer.halted:
            return
        if self.printer.busy and not self.printer.printing:
            self._fan_after_id = self.after(200, self._flush_fan_cmd)
            return
        val = int(round(self.fan_slider.get()))
        if self._last_sent_fan == val:
            return
        self._last_sent_fan = val
        cmd = "M107" if val == 0 else f"M106 S{val}"
        self.engine.queue_live_cmd(cmd)

    def _pid_tune(self, heater: str, temp: int) -> None:
        if messagebox.askyesno("PID AutoTune", f"{heater} isiticisi {temp}°C'de 8 dongu test edilecek. Baslatilsin mi?"):
            self._run_exclusive([f"M303 {heater} S{temp} C8"], "PID Tune")

    def _on_window_change(self, val: str) -> None:
        secs = {"2 dk": 120, "5 dk": 300, "15 dk": 900}.get(val, 300)
        self.cfg.graph_window = secs
        self.temp_graph.set_window(secs)

    def _sync_graph_flags(self) -> None:
        self.temp_graph.show_nozzle = self.g_nz_var.get()
        self.temp_graph.show_bed = self.g_bd_var.get()
        self.temp_graph.show_targets = self.g_tg_var.get()
        self.temp_graph.redraw()

    def _export_temp_csv(self) -> None:
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        n = self.temp_graph.export_csv(Path(path))
        self._log(f"[SISTEM] {n} sicaklik kaydi CSV olarak disari aktarildi.", "ok")

    def _goto_quick(self, action: str) -> None:
        if not all(self.printer.homed.values()):
            if not messagebox.askyesno("Home Uyarisi", "Tum eksenler henuz Home (G28) yapilmadi. Yine de devam edilsin mi?"):
                return
        bx, by, bz = self.cfg.bed_x, self.cfg.bed_y, self.cfg.bed_z
        cx, cy = bx / 2.0, by / 2.0
        m = _to_float(self.lv_margin.get(), self.cfg.level_margin) if hasattr(self, "lv_margin") else self.cfg.level_margin
        m = max(0.0, min(min(bx, by) / 2.0 - 5.0, m))
        zh = _to_float(self.lv_zhop.get(), self.cfg.level_z_hop) if hasattr(self, "lv_zhop") else self.cfg.level_z_hop
        zh = max(2.0, min(bz, zh))
        cur_z = self.printer.pos["Z"]

        if action == "center":
            cmds = ["G90"]
            if cur_z < zh:
                cmds.append(f"G1 Z{zh:.2f} F240")
            cmds.extend([f"G1 X{cx:.2f} Y{cy:.2f} F2400", "M114"])
            label = "Merkez"
        elif action == "park":
            cmds = ["G90"]
            if cur_z < zh:
                cmds.append(f"G1 Z{zh:.2f} F240")
            cmds.extend(["G1 X0.00 Y0.00 F2400", "M114"])
            label = "Park"
        elif action == "service":
            tz = min(50.0, bz)
            cmds = ["G90", f"G1 Z{max(cur_z, tz):.2f} F240", f"G1 X{cx:.2f} Y{cy:.2f} F2400", "M114"]
            label = f"Bakim Z{tz:.0f}"
        elif action == "drop100":
            tz = min(100.0, bz)
            cmds = ["G90", f"G1 Z{tz:.2f} F240", "M114"]
            label = f"Tabla Z{tz:.0f}"
        elif action in ("FL", "FR", "BL", "BR"):
            coords = {"FL": (m, m), "FR": (bx - m, m), "BL": (m, by - m), "BR": (bx - m, by - m)}
            tx, ty = coords[action]
            cmds = ["G90"]
            if cur_z < zh:
                cmds.append(f"G1 Z{zh:.2f} F240")
            cmds.extend([f"G1 X{tx:.2f} Y{ty:.2f} F2400", "M114"])
            label = f"Kose {action}"
        else:
            return

        self._run_exclusive(cmds, label)

    def _goto_corner(self, corner: str) -> None:
        if not all(self.printer.homed.values()):
            if not messagebox.askyesno("Home Uyarisi", "Tum eksenler henuz Home (G28) yapilmadi. Yine de devam edilsin mi?"):
                return
        m = _to_float(self.lv_margin.get(), self.cfg.level_margin)
        zh = max(1.0, _to_float(self.lv_zhop.get(), self.cfg.level_z_hop))
        bx, by = self.cfg.bed_x, self.cfg.bed_y
        coords = {
            "FL": (m, m), "FR": (bx - m, m),
            "BL": (m, by - m), "BR": (bx - m, by - m),
            "C": (bx / 2.0, by / 2.0),
        }
        tx, ty = coords[corner]
        self._run_exclusive(["G90", f"G1 Z{zh:.2f} F240", f"G1 X{tx:.2f} Y{ty:.2f} F2400", "G1 Z0 F150", "M114"], f"Kose {corner}")

    def _calc_esteps(self) -> None:
        req = _to_float(self.es_req.get(), 100.0)
        rem = _to_float(self.es_rem.get(), 20.0)
        cur = _to_float(self.es_cur.get(), self.printer.m92["E"])
        actual = 120.0 - rem
        if actual <= 1.0:
            self.es_result.configure(text="Hata: Kalan mesafe gecersiz (<1 mm itildi).", text_color="#f87171")
            return
        new_e = cur * (req / actual)
        self._calculated_e = round(new_e, 2)
        self.es_result.configure(
            text=f"Itilen: {actual:.1f} mm  ->  Yeni M92 E degeri: {self._calculated_e:.2f}",
            text_color="#34d399",
        )

    def _apply_calc_esteps(self) -> None:
        val = getattr(self, "_calculated_e", None)
        if val is None:
            self._calc_esteps()
            val = getattr(self, "_calculated_e", None)
        if val is not None:
            self._run_exclusive([f"M92 E{val:.2f}", "M500", "M503"], "E-Step Kayit")

    def _apply_all_params(self) -> None:
        cmds = []
        for code in ("M92", "M203", "M201", "M205", "M301"):
            parts = [code] + [f"{k}{_to_float(e.get(), 0.0):.2f}" for k, e in self.param_entries[code].items()]
            cmds.append(" ".join(parts))
        cmds.extend(["M500", "M503"])
        self._run_exclusive(cmds, "Parametre Kayit")

    def _select_gcode(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("G-code", "*.gcode *.gco *.nc"), ("Tum dosyalar", "*.*")])
        if not path:
            return
        try:
            prog = load_gcode(Path(path), self.cfg.bed_x, self.cfg.bed_y, self.cfg.bed_z)
            if not prog.lines:
                messagebox.showwarning("Bos Dosya", "Gecerli G-code satiri bulunamadi.")
                return
            self.program = prog
            self.print_bed_view.set_program(prog)
            n_layers = len(prog.layers)
            self.layer_slider.configure(from_=1, to=max(1, n_layers), number_of_steps=max(1, n_layers - 1), state="normal" if n_layers > 1 else "disabled")
            self.layer_slider.set(1)
            self.all_layers_var.set(True)
            self.layer_lbl.configure(text=f"Onizleme: Tum Katmanlar ({n_layers})")
            self.meta_box.configure(
                text=(
                    f"Dosya    : {prog.path.name}\n"
                    f"Satir    : {len(prog.lines)}  |  Katman: {n_layers}\n"
                    f"Boyut    : {prog.max_x - prog.min_x:.1f} x {prog.max_y - prog.min_y:.1f} x {prog.max_z:.1f} mm\n"
                    f"Filament : {prog.filament_mm / 1000.0:.2f} m\n"
                    f"Hedef    : N:{prog.target_nozzle or '-'}° / B:{prog.target_bed or '-'}°\n"
                    f"Tahmin   : {_fmt_dur(prog.est_seconds)}"
                )
            )
            self.bounds_warn.configure(text="UYARI: Model tabla sinirlarini asiyor!" if prog.out_of_bounds else "")
            self.progress.set(0)
            self.print_stats.configure(text=f"%0.0  |  Satir: 0 / {len(prog.lines)}\nGecen: 00:00  |  Kalan: {_fmt_dur(prog.est_seconds)}  |  Katman: 1/{n_layers}")
        except Exception as exc:
            messagebox.showerror("G-code Hatasi", str(exc))

    def _on_layer_mode(self) -> None:
        if not self.program:
            return
        if self.all_layers_var.get():
            self.print_bed_view.set_preview_z(None)
            self.print_bed_view.set_layer(None)
            self.layer_lbl.configure(text=f"Onizleme: Tum Katmanlar ({len(self.program.layers)})")
        else:
            li = int(round(self.layer_slider.get())) - 1
            self.print_bed_view.set_preview_z(self.program.layer_z[li])
            self.print_bed_view.set_layer(li)
            self.layer_lbl.configure(text=f"Katman {li + 1}/{len(self.program.layers)}  (Z={self.program.layer_z[li]:.2f} mm)")

    def _on_layer_slide(self, value: float) -> None:
        if not self.program:
            return
        self.all_layers_var.set(False)
        li = max(0, min(int(round(value)) - 1, len(self.program.layers) - 1))
        self.print_bed_view.set_preview_z(self.program.layer_z[li])
        self.print_bed_view.set_layer(li)
        self.layer_lbl.configure(text=f"Katman {li + 1}/{len(self.program.layers)}  (Z={self.program.layer_z[li]:.2f} mm)")

    def _start_print(self) -> None:
        if not self.program:
            self._log("[SISTEM] Once G-code dosyasi secin.", "sys")
            return
        if self.program.out_of_bounds and not messagebox.askyesno("Sinir Uyarisi", "Model tabla sinirlarini asiyor. Yine de baslatilsin mi?"):
            return
        prog = self.program
        summary = (
            f"Dosya: {prog.path.name}\n"
            f"Yukseklik: {prog.max_z:.1f} mm (sinir {Z_LIMIT:.0f} mm)\n"
            f"Katman: {len(prog.layers)}\n"
            f"Filament: {prog.filament_mm / 1000.0:.2f} m\n"
            f"Tahmini sure: {self._fmt_duration(prog.est_seconds)}\n\n"
            "Tabla bos ve temiz mi? Baski baslatilsin mi?"
        )
        if not messagebox.askyesno("Baski Onayi", summary):
            return
        self.engine.start_print(self.program.lines, use_checksum=self.checksum_var.get())

    def _toggle_pause(self) -> None:
        self.engine.set_paused(not self.printer.paused)

    def _run_full_diag(self) -> None:
        self.printer.diag_log.clear()
        self._run_exclusive(["M115", "M119", "M114", "M105", "M503"], "Tam Teshis")

    def _build_diag_text(self) -> str:
        header = f"Rigid3D Zero2 Studio v{__version__} — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        return header + ("\n".join(self.printer.diag_log) if self.printer.diag_log else "Henuz teshis verisi yok.")

    def _copy_diag(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self._build_diag_text())
        self._log("[SISTEM] Teshis raporu panoya kopyalandi.", "ok")

    def _save_diag_txt(self) -> None:
        path = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Metin", "*.txt")])
        if not path:
            return
        Path(path).write_text(self._build_diag_text(), encoding="utf-8")
        self._log(f"[SISTEM] Rapor kaydedildi: {path}", "ok")

    def _save_settings_ui(self) -> None:
        self.cfg.bed_x = max(50.0, _to_float(self.set_bx.get(), 200.0))
        self.cfg.bed_y = max(50.0, _to_float(self.set_by.get(), 200.0))
        self.cfg.bed_z = max(50.0, _to_float(self.set_bz.get(), 200.0))
        self.cfg.max_nozzle = int(max(100, min(300, _to_float(self.set_mn.get(), 260))))
        self.cfg.max_bed = int(max(40, min(130, _to_float(self.set_mb.get(), 110))))
        self.cfg.xy_feed = int(max(60, _to_float(self.set_xyf.get(), 600)))
        self.cfg.z_feed = int(max(30, _to_float(self.set_zf.get(), 150)))
        save_config(self.cfg)
        self.ctrl_bed_view.set_bed_size(self.cfg.bed_x, self.cfg.bed_y, self.cfg.bed_z)
        self.print_bed_view.set_bed_size(self.cfg.bed_x, self.cfg.bed_y, self.cfg.bed_z)
        self._log("[SISTEM] Ayarlar settings.json dosyasina kaydedildi.", "ok")

    def _on_close(self) -> None:
        if self.printer.printing and not messagebox.askyesno("Baski Suruyor", "Baski iptal edilip program kapatilsin mi?"):
            return
        if self._fan_after_id is not None:
            try:
                self.after_cancel(self._fan_after_id)
            except Exception:
                pass
            self._fan_after_id = None
        self.cfg.hide_temp = self.hide_temp_var.get()
        self.cfg.hide_ok = self.hide_ok_var.get()
        self.cfg.errors_only = self.err_only_var.get()
        self.cfg.use_checksum = self.checksum_var.get()
        self.cfg.jog_step = _to_float(self.step_seg.get(), 10.0)
        self.cfg.xy_feed = int(_to_float(self.xy_feed_entry.get(), self.cfg.xy_feed))
        self.cfg.z_feed = int(_to_float(self.z_feed_entry.get(), self.cfg.z_feed))
        self.cfg.e_feed = int(_to_float(self.e_feed_entry.get(), self.cfg.e_feed))
        save_config(self.cfg)
        self._closing = True
        self.engine.disconnect()
        self.destroy()


def main() -> None:
    app = Rigid3DStudioApp()
    app.mainloop()
