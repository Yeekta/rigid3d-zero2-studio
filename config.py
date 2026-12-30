"""Kalici JSON ayar yonetimi."""
from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
from typing import Dict, List

PROJECT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_DIR / "config" / "settings.json"
LOG_DIR = PROJECT_DIR / "logs"


def _default_presets() -> Dict[str, List[int]]:
    return {
        "PLA": [200, 60],
        "PETG": [235, 80],
        "ABS": [245, 95],
        "TPU": [220, 50],
    }


@dataclass
class AppConfig:
    port: str = "/dev/ttyACM0"
    baud: int = 115200
    bed_x: float = 200.0
    bed_y: float = 200.0
    bed_z: float = 186.0
    xy_feed: int = 600
    z_feed: int = 150
    e_feed: int = 150
    jog_step: float = 10.0
    e_step: float = 5.0
    level_margin: float = 25.0
    level_z_hop: float = 5.0
    max_nozzle: int = 260
    max_bed: int = 110
    use_checksum: bool = True
    hide_temp: bool = True
    hide_ok: bool = False
    errors_only: bool = False
    graph_window: int = 300
    presets: Dict[str, List[int]] = field(default_factory=_default_presets)


def load_config() -> AppConfig:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        cfg = AppConfig()
        save_config(cfg)
        return cfg
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        valid = {k: v for k, v in raw.items() if k in AppConfig.__dataclass_fields__}
        cfg = AppConfig(**valid)
        cfg.bed_z = min(cfg.bed_z, 186.0)
        if not isinstance(cfg.presets, dict) or not cfg.presets:
            cfg.presets = _default_presets()
        return cfg
    except Exception:
        return AppConfig()


def save_config(cfg: AppConfig) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        json.dumps(asdict(cfg), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
