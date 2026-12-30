"""Thread-guvenli Marlin seri motoru (busy kilidi + checksum + resend + canli enjeksiyon)."""
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import queue
import re
import threading
import time
from typing import Dict, List, Optional, Tuple

import serial
import serial.tools.list_ports

from .gcode import RE_PARAM
from .printer_state import is_fatal_line

RE_RESEND = re.compile(r"(?:Resend:|rs\s+N?)(\d+)", re.IGNORECASE)
TR_TRANS = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")


Z_LIMIT = 186.0  # olculen guvenli Z yolu (mm)
RE_ZPOS = re.compile(r"^X:\S+\s+Y:\S+\s+Z:(-?\d+(?:\.\d+)?)")


class ZGuard:
    """Gonderilen komutlardan Z konumunu izler, Z_LIMIT'i asani reddeder."""

    def __init__(self):
        self.z = None  # None: konum bilinmiyor
        self.absolute = True

    def copy(self) -> "ZGuard":
        g = ZGuard()
        g.z, g.absolute = self.z, self.absolute
        return g

    def apply(self, text: str) -> Optional[str]:
        """Komutu isler; reddedilirse sebebini dondurur."""
        for line in text.upper().splitlines():
            line = re.sub(r"^\s*N\d+\s*", "", line.split(";")[0].split("*")[0]).strip()
            m = re.match(r"([GM])0*(\d+)", line)
            if not m:
                continue
            code = m.group(1) + m.group(2)
            rest = line[m.end():]
            zm = re.search(r"Z\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+))", rest)
            val = float(zm.group(1)) if zm else None
            if code == "G90":
                self.absolute = True
            elif code == "G91":
                self.absolute = False
            elif code == "G28":
                if "Z" in rest or not re.search(r"[XY]", rest):
                    self.z = 0.0
            elif code in ("G92", "M206") and val is not None and (code == "G92" or val != 0):
                return f"{code} Z koordinati kaydirir, sinir korumasi icin engellendi"
            elif code in ("G0", "G1", "G2", "G3") and val is not None:
                if self.absolute:
                    target = val
                elif self.z is not None:
                    target = self.z + val
                elif val <= 0:
                    continue
                else:
                    return "Z konumu bilinmiyor, once G28 yapin"
                if target > Z_LIMIT + 0.001:
                    return f"Z{target:.2f} siniri asiyor (en fazla Z{Z_LIMIT:.0f})"
                self.z = target
        return None


def setup_logger(log_dir: Path) -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("rigid3d_studio")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = RotatingFileHandler(
            log_dir / "rigid3d_studio.log",
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")
        handler.setFormatter(fmt)
        logger.addHandler(handler)
    return logger


def list_serial_ports() -> List[Dict[str, str]]:
    items = []
    for p in serial.tools.list_ports.comports():
        items.append({"device": p.device, "desc": p.description or "Seri Port"})
    items.sort(key=lambda d: (0 if ("ACM" in d["device"] or "USB" in d["device"]) else 1, d["device"]))
    return items


def to_ascii(cmd: str) -> str:
    return cmd.translate(TR_TRANS).encode("ascii", errors="ignore").decode("ascii")


def make_packet(line_no: int, cmd: str) -> str:
    body = f"N{line_no} {to_ascii(cmd)}"
    cs = 0
    for b in body.encode("ascii"):
        cs ^= b
    return f"{body}*{cs}"


class SerialEngine:
    def __init__(self, event_queue: queue.Queue, logger: logging.Logger):
        self.events = event_queue
        self.log = logger
        self.ser: Optional[serial.Serial] = None
        self._lock = threading.RLock()
        self.zguard = ZGuard()
        self._running = False
        self.connected = False
        self.halted = False
        self.busy = False
        self.busy_label = ""
        self.printing = False

        self._ok_event = threading.Event()
        self._resend_event = threading.Event()
        self._resend_line: Optional[int] = None
        self._last_rx_ts = 0.0
        self._print_stop = threading.Event()
        self._print_pause = threading.Event()
        self._inject_queue: queue.Queue = queue.Queue()

    def _emit(self, kind: str, payload=None) -> None:
        self.events.put((kind, payload))

    def _clear_inject_queue(self) -> None:
        while not self._inject_queue.empty():
            try:
                self._inject_queue.get_nowait()
            except queue.Empty:
                break

    def connect_async(self, port: str, baud: int) -> None:
        def _worker():
            try:
                self._emit("sys", f"{port} baglaniyor ({baud} baud)...")
                self.log.info("Baglanti deneniyor: %s @ %s", port, baud)
                ser = serial.Serial(port, baud, timeout=0.25, write_timeout=2.0)
                with self._lock:
                    self.ser = ser
                    self.connected = True
                    self.halted = False
                    self.zguard = ZGuard()
                    self.busy = False
                    self.busy_label = ""
                    self._running = True
                    self._ok_event.clear()
                    self._resend_event.clear()
                    self._resend_line = None
                self._clear_inject_queue()

                threading.Thread(target=self._read_loop, daemon=True).start()
                time.sleep(2.2)  # Arduino Mega DTR reset suresi
                if self.connected:
                    self._emit("connected", f"{port} ({baud} baud)")
                    self.log.info("Baglandi: %s @ %s", port, baud)
                    self.send_exclusive(["M115", "M119", "M114"], "Baslangic", timeout=20.0)
            except Exception as exc:
                self.connected = False
                self.log.exception("Baglanti hatasi")
                self._emit("err", f"Baglanti basarisiz: {exc}")
                self._emit("disconnected", None)

        threading.Thread(target=_worker, daemon=True).start()

    def disconnect(self) -> None:
        self._print_stop.set()
        self._print_pause.clear()
        self._clear_inject_queue()
        with self._lock:
            self._running = False
            self.connected = False
            self.busy = False
            self.busy_label = ""
            self.printing = False
            ser = self.ser
            self.ser = None
        self._ok_event.set()
        self._resend_event.set()
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass
        self.log.info("Baglanti kapatildi.")
        self._emit("sys", "Baglanti kapatildi.")
        self._emit("disconnected", None)

    def _read_loop(self) -> None:
        while self._running:
            with self._lock:
                ser = self.ser
            if ser is None or not ser.is_open:
                break
            try:
                raw = ser.readline()
            except (serial.SerialException, OSError) as exc:
                if self._running:
                    self.log.error("Seri port hatasi: %s", exc)
                    self._emit("err", f"Seri baglanti koptu: {exc}")
                break
            except Exception:
                continue

            if not raw:
                continue

            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue

            self._last_rx_ts = time.monotonic()
            if is_fatal_line(line):
                self.halted = True
                self.log.error("FATAL: %s", line)
            elif line.startswith("Error:"):
                self.log.warning("MARLIN: %s", line)

            m_rs = RE_RESEND.search(line)
            if m_rs:
                self._resend_line = int(m_rs.group(1))
                self._resend_event.set()

            m_pos = RE_ZPOS.match(line)
            if m_pos and self.zguard.z is not None:
                self.zguard.z = float(m_pos.group(1))

            self._emit("rx", line)

            if line == "ok" or line.startswith("ok "):
                self._ok_event.set()

        if self._running:
            self.disconnect()

    def send_raw(self, cmd: str, log_tx: bool = True) -> bool:
        cmd = to_ascii(cmd.strip())
        if not cmd:
            return False
        with self._lock:
            if not self.connected or self.ser is None or not self.ser.is_open:
                return False
            trial = self.zguard.copy()
            reason = trial.apply(cmd)
            if reason:
                self._emit("err", f"Engellendi ({cmd}): {reason}")
                return False
            try:
                self.ser.write((cmd + "\n").encode("ascii"))
                self.ser.flush()
                self.zguard = trial
            except (serial.SerialException, OSError) as exc:
                self.log.error("Yazma hatasi (%s): %s", cmd, exc)
                self._emit("err", f"Gonderim hatasi ({cmd}): {exc}")
                return False
        if log_tx:
            self.log.info("TX: %s", cmd)
            self._emit("tx", cmd)
        return True

    def queue_live_cmd(self, cmd: str) -> None:
        """Baski sirasinda checksum sirasini bozmadan komut enjekte eder; bostayken dogrudan yollar."""
        clean = to_ascii(cmd.strip())
        if not clean:
            return
        if self.printing:
            self._inject_queue.put(clean)
        else:
            self.send_raw(clean, log_tx=True)

    def emergency_stop(self) -> None:
        self._print_stop.set()
        self._print_pause.clear()
        self._clear_inject_queue()
        self.halted = True
        self.log.critical("ACIL DURDURMA (M112) gonderildi!")
        self.send_raw("M112", log_tx=True)
        self._ok_event.set()
        self._emit("busy", (False, ""))
        self._emit("err", "ACIL DUR (M112) gonderildi! Karti yeniden baslatmadan islem yapilamaz.")

    def quick_stop(self) -> None:
        self.log.warning("Hizli durdurma (M410) gonderildi.")
        self.send_raw("M410", log_tx=True)
        self.zguard.z = None

    def send_exclusive(self, cmds: List[str], label: str, timeout: float = 90.0) -> bool:
        with self._lock:
            if not self.connected:
                self._emit("sys", "Once yaziciya baglanin.")
                return False
            if self.halted:
                self._emit("err", "Yazici kilitli (kill/halt)! Baglantiyi yenileyin veya gucu kapatip acin.")
                return False
            if self.printing:
                self._emit("sys", "Baski sirasinda bu islem engellendi.")
                return False
            if self.busy:
                self._emit("sys", f"Su an '{self.busy_label}' suruyor, bitmesini bekleyin.")
                return False
            trial = self.zguard.copy()
            for c in cmds:
                reason = trial.apply(c)
                if reason:
                    self._emit("err", f"{label} engellendi: {reason}")
                    return False
            self.busy = True
            self.busy_label = label

        self._emit("busy", (True, label))

        def _worker():
            ok_all = True
            homed_done: List[str] = []
            try:
                for cmd in cmds:
                    if not self.connected or self.halted:
                        ok_all = False
                        break
                    self._ok_event.clear()
                    self._last_rx_ts = time.monotonic()
                    if not self.send_raw(cmd, log_tx=True):
                        ok_all = False
                        break

                    up = cmd.strip().upper()
                    is_long = up.startswith(("G28", "G29", "M109", "M190", "M303"))
                    stall_limit = 90.0 if is_long else timeout
                    hard_cap = time.monotonic() + (480.0 if is_long else max(timeout, 60.0))

                    got_ok = False
                    while time.monotonic() < hard_cap:
                        if not self.connected or self.halted:
                            break
                        if self._ok_event.wait(0.1):
                            got_ok = True
                            break
                        if (time.monotonic() - self._last_rx_ts) > stall_limit:
                            break

                    if not got_ok:
                        ok_all = False
                        if self.connected and not self.halted:
                            self._emit("err", f"Komut zaman asimi ({cmd}).")
                        break

                    if up.startswith("G28"):
                        parts = up.split()[1:]
                        if not parts:
                            homed_done.extend(["X", "Y", "Z"])
                        else:
                            for ax in ("X", "Y", "Z"):
                                if any(p.startswith(ax) for p in parts):
                                    homed_done.append(ax)
            finally:
                with self._lock:
                    self.busy = False
                    self.busy_label = ""
                if homed_done:
                    self._emit("homed", homed_done)
                self._emit("busy", (False, ""))
                self._emit("cmd_done", (label, ok_all))

        threading.Thread(target=_worker, daemon=True).start()
        return True

    def start_print(self, lines: List[str], use_checksum: bool = True) -> bool:
        with self._lock:
            if not self.connected or self.halted or self.busy or self.printing or not lines:
                return False
            trial = self.zguard.copy()
            for n, c in enumerate(lines, 1):
                reason = trial.apply(c)
                if reason:
                    self._emit("err", f"Baski baslatilmadi, komut {n} ({c}): {reason}")
                    return False
            self.printing = True
            self.busy = True
            self.busy_label = "Baski"
            self._print_stop.clear()
            self._print_pause.clear()

        self._clear_inject_queue()
        self._emit("busy", (True, "Baski"))
        self._emit("print_state", "printing")
        self.log.info("Baski basladi (%d satir, checksum=%s)", len(lines), use_checksum)

        threading.Thread(
            target=self._print_worker,
            args=(lines, use_checksum),
            daemon=True,
        ).start()
        return True

    def set_paused(self, paused: bool) -> None:
        if not self.printing:
            return
        if paused:
            self._print_pause.set()
            self._emit("print_state", "paused")
            self._emit("sys", "Baski duraklatildi (aktif hareket bitince bekler).")
        else:
            self._print_pause.clear()
            self._emit("print_state", "printing")
            self._emit("sys", "Baski devam ediyor.")

    def cancel_print(self) -> None:
        if self.printing:
            self._print_stop.set()
            self._print_pause.clear()
            self._emit("sys", "Baski iptal ediliyor...")

    def _print_worker(self, lines: List[str], use_checksum: bool) -> None:
        total = len(lines)
        aborted = False
        idx = 0
        line_no = 1
        retries: Dict[int, int] = {}
        sent_history: Dict[int, Tuple[str, int, bool]] = {}
        override_cmd: Optional[str] = None
        abs_xyz = True
        px = py = pz = 0.0
        start_t = time.monotonic()

        try:
            if use_checksum:
                self._ok_event.clear()
                self._resend_event.clear()
                if self.send_raw("M110 N0", log_tx=True):
                    self._ok_event.wait(5.0)

            while idx < total or override_cmd is not None:
                while self._print_pause.is_set() and not self._print_stop.is_set():
                    time.sleep(0.1)

                if self._print_stop.is_set() or not self.connected or self.halted:
                    aborted = True
                    break

                is_file = False
                if override_cmd is not None:
                    raw_cmd = override_cmd
                    override_cmd = None
                else:
                    try:
                        live_cmd = self._inject_queue.get_nowait()
                    except queue.Empty:
                        live_cmd = None
                    if live_cmd is not None:
                        raw_cmd = live_cmd
                    else:
                        raw_cmd = lines[idx]
                        is_file = True

                up = raw_cmd.upper()
                packet = make_packet(line_no, raw_cmd) if use_checksum else raw_cmd
                sent_history[line_no] = (raw_cmd, idx, is_file)
                if len(sent_history) > 250:
                    del sent_history[min(sent_history.keys())]

                self._ok_event.clear()
                self._resend_event.clear()
                self._resend_line = None
                self._last_rx_ts = time.monotonic()

                if not self.send_raw(packet, log_tx=(not is_file)):
                    aborted = True
                    break

                is_slow = up.startswith(("M109", "M190", "G28", "G29", "M303"))
                stall_limit = 120.0 if is_slow else 45.0
                hard_cap = time.monotonic() + (600.0 if is_slow else 120.0)
                got_ok = False
                rewound = False

                while time.monotonic() < hard_cap:
                    if self._print_stop.is_set() or not self.connected or self.halted:
                        break
                    if self._resend_event.is_set():
                        req_n = self._resend_line
                        self._resend_event.clear()
                        if use_checksum and req_n is not None and req_n in sent_history:
                            cnt = retries.get(req_n, 0) + 1
                            retries[req_n] = cnt
                            if cnt <= 5:
                                old_cmd, old_idx, old_is_file = sent_history[req_n]
                                self.log.warning("Resend istendi: N%d (deneme %d)", req_n, cnt)
                                idx = old_idx
                                line_no = req_n
                                if not old_is_file:
                                    override_cmd = old_cmd
                                rewound = True
                                break
                        self._emit("err", f"Resend kurtarma basarisiz (N{req_n}).")
                        aborted = True
                        break
                    if self._ok_event.wait(0.08):
                        got_ok = True
                        break
                    if (time.monotonic() - self._last_rx_ts) > stall_limit:
                        break

                if rewound:
                    continue
                if aborted or not got_ok:
                    aborted = True
                    if not self._print_stop.is_set() and self.connected:
                        self._emit("err", f"Zaman asimi / hata! Satir {idx + 1}: {raw_cmd}")
                    break

                head = up.split()[0]
                if head == "G90":
                    abs_xyz = True
                elif head == "G91":
                    abs_xyz = False
                elif head == "G28":
                    parts = up.split()[1:]
                    if not parts:
                        px = py = pz = 0.0
                    else:
                        if any(p.startswith("X") for p in parts):
                            px = 0.0
                        if any(p.startswith("Y") for p in parts):
                            py = 0.0
                        if any(p.startswith("Z") for p in parts):
                            pz = 0.0
                elif head == "G92":
                    pm = {k: float(v) for k, v in RE_PARAM.findall(up)}
                    if "X" in pm:
                        px = pm["X"]
                    if "Y" in pm:
                        py = pm["Y"]
                    if "Z" in pm:
                        pz = pm["Z"]
                elif head in ("G0", "G1"):
                    pm = {k: float(v) for k, v in RE_PARAM.findall(up)}
                    if "X" in pm:
                        px = pm["X"] if abs_xyz else px + pm["X"]
                    if "Y" in pm:
                        py = pm["Y"] if abs_xyz else py + pm["Y"]
                    if "Z" in pm:
                        pz = pm["Z"] if abs_xyz else pz + pm["Z"]

                if is_file:
                    idx += 1
                line_no += 1
                if is_file and (idx == 1 or idx % 8 == 0 or idx == total or is_slow):
                    self._emit(
                        "print_progress",
                        (idx, total, raw_cmd, time.monotonic() - start_t, px, py, pz),
                    )
        except Exception as exc:
            aborted = True
            self.log.exception("Baski thread hatasi")
            self._emit("err", f"Baski hatasi: {exc}")
        finally:
            self._clear_inject_queue()
            if aborted and self.connected and not self.halted:
                for safe_cmd in ("M104 S0", "M140 S0", "M107", "G91", "G1 Z5 F180", "G90"):
                    if safe_cmd.startswith("G1 Z"):
                        z = self.zguard.z
                        lift = 0.0 if z is None else min(5.0, max(0.0, Z_LIMIT - z))
                        safe_cmd = f"G1 Z{lift:.2f} F180"
                    self.send_raw(safe_cmd, log_tx=True)
                    time.sleep(0.08)
            with self._lock:
                self.printing = False
                self.busy = False
                self.busy_label = ""
            self._emit("busy", (False, ""))
            self._emit("print_state", "idle")
            msg = "Baski durduruldu / iptal edildi." if aborted else "Baski basariyla tamamlandi!"
            self.log.info(msg)
            self._emit("print_done", (not aborted, msg))
