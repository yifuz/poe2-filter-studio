import json
import os
import re
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile


def resolve_roots(system=sys, env=os.environ):
    frozen = getattr(system, "frozen", False)
    bundle = Path(system._MEIPASS) if frozen else Path(__file__).resolve().parents[1]
    custom = env.get("POE2_STUDIO_DATA_DIR")
    if custom:
        return bundle, Path(custom).expanduser().resolve()
    if not frozen:
        return bundle, bundle
    exe_dir = Path(system.executable).resolve().parent
    legacy = exe_dir / "poe2_filter_data"
    current = exe_dir / "dropsense_data"
    return bundle, legacy if legacy.is_dir() and not current.exists() else current


def bootstrap(bundle, runtime):
    if bundle == runtime:
        return
    data = runtime / "data"
    cache = data / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    if not (data / "policy.json").exists():
        atomic(data / "policy.json", (bundle / "data/policy.default.json").read_text(encoding="utf8"))
    for pattern in ("market_*.json", "bases_*.json"):
        if not any(cache.glob(pattern)):
            for source in (bundle / "data/cache").glob(pattern):
                if not source.name.endswith(".prev.json"):
                    atomic(cache / source.name, source.read_text(encoding="utf8"))


BUNDLE_ROOT, RUNTIME_ROOT = resolve_roots()
ROOT = RUNTIME_ROOT
DATA = ROOT / "data"
CACHE = DATA / "cache"
POLICY = DATA / "policy.json"
TEMPLATE = DATA / "template_bundle.json"
I18N = DATA / "i18n_items_zh_tw.json"
BASE_ICONS = DATA / "base_icons.json"
LOCAL = ROOT / "local_settings.json"


def read(path, default=None):
    if path in (TEMPLATE, I18N, BASE_ICONS) and not path.is_file():
        path = BUNDLE_ROOT / "data" / path.name
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8-sig"))


def atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile(
            "w", encoding="utf-8", newline="\n", dir=path.parent, suffix=".tmp", delete=False
        ) as f:
            tmp = Path(f.name)
            f.write(text)
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


FRESH = not POLICY.exists() and not LOCAL.exists()
bootstrap(BUNDLE_ROOT, RUNTIME_ROOT)


def save(path, obj):
    atomic(path, json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def cache_path(kind, league, previous=False):
    slug = re.sub(r"[^\w-]+", "_", league.lower()).strip("_")
    return CACHE / f"{kind}_{slug}{'.prev' if previous else ''}.json"


def snapshot(kind, league, previous=False):
    data = read(cache_path(kind, league, previous), {})
    return data if data.get("league") == league else {}
