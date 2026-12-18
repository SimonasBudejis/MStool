"""Settings are read once at start-up, so they stay fixed for the whole scan."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / "config.json"
EXAMPLE_FILE = ROOT / "config.example.json"


def _merge(defaults, user, path=""):
    out = dict(defaults)
    for key, value in user.items():
        if key not in defaults:
            raise ValueError(f"config.json: unknown setting '{path}{key}'")
        want = defaults[key]
        if isinstance(want, dict) and isinstance(value, dict):
            out[key] = _merge(want, value, f"{path}{key}.")
            continue
        number = (int, float)
        ok = (isinstance(value, number) and not isinstance(value, bool)
              if type(want) in number else isinstance(value, type(want)))
        if not ok:
            raise ValueError(f"config.json: '{path}{key}' should look like {json.dumps(want)}")
        if isinstance(want, list) and not all(isinstance(v, str) for v in value):
            raise ValueError(f"config.json: '{path}{key}' should be a list of words")
        out[key] = value
    return out


def defaults():
    return json.loads(EXAMPLE_FILE.read_text(encoding="utf-8"))


def validate(user):
    """Check settings against the example file and apply the safety floors."""
    if not isinstance(user, dict):
        raise ValueError("config.json: expected an object")
    user = {k: v for k, v in user.items() if k != "hold"}   # removed in 0.6.0, still in old files
    if isinstance(user.get("steam"), dict):                  # 0.6.0 settings that no longer exist
        user = {**user, "steam": {k: v for k, v in user["steam"].items() if k not in ("min_sales", "delay_seconds")}}
    cfg = _merge(defaults(), user)
    if cfg["skinbaron"]["sort"] not in ("BP", "NF"):
        raise ValueError("config.json: 'skinbaron.sort' must be BP or NF")
    # Floors that keep the scanner polite whatever the file says.
    cfg["skinbaron"]["poll_seconds"] = max(30, cfg["skinbaron"]["poll_seconds"])
    cfg["skinbaron"]["pages"] = min(5, max(1, int(cfg["skinbaron"]["pages"])))
    cfg["skinbaron"]["depth"] = min(300, max(1, int(cfg["skinbaron"]["depth"])))
    cfg["skinport"]["best"] = min(500, max(1, int(cfg["skinport"]["best"])))
    for name in ("marketcsgo", "avan", "tradeit"):
        m = cfg[name]
        m["every_seconds"] = max(60, m["every_seconds"])
        if "best" in m:
            m["best"] = min(500, max(1, int(m["best"])))
        else:
            m["pages"] = min(5, max(1, int(m["pages"])))
            m["depth"] = min(50 if name == "avan" else 300, max(1, int(m["depth"])))
    st = cfg["steam"]
    if st["window"] not in ("24h", "7d", "30d"):
        raise ValueError("config.json: 'steam.window' must be 24h, 7d or 30d")
    st["reject_percent"] = min(90, max(0, st["reject_percent"]))
    return cfg


def load():
    if not CONFIG_FILE.exists():
        CONFIG_FILE.write_text(EXAMPLE_FILE.read_text(encoding="utf-8"), encoding="utf-8")
        print("Created config.json from the example.")
    return validate(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))


def save(user):
    cfg = validate(user)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return cfg
