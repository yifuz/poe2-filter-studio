import re
import shutil
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from threading import RLock

from .filter_compiler import compile_filter
from .profile import GAME, discover, inspect_filter
from .market_fetcher import trade_rates
from .way import base_snapshot
from .models import candidates
from .storage import LOCAL, RUNTIME_ROOT, TEMPLATE, atomic, read, save, snapshot


def compile_current(p):
    result = compile_filter(
        read(TEMPLATE),
        p,
        snapshot("market", p.league),
        base_snapshot(p),
        snapshot("market", p.league, True),
    )
    if result.validation_warnings:
        raise ValueError("生成失败 " + "、".join(result.validation_warnings[:5]))
    return result


def trade_args(p, limit=None, *, legacy=False):
    rates = trade_rates(snapshot("market", p.league))
    if not rates:
        raise ValueError("请先刷新该赛季市价以获取汇率")
    session = read(LOCAL, {}).get("POESESSID")
    pool = candidates(read(TEMPLATE), p, snapshot("bases", p.league) if legacy else base_snapshot(p))
    known = {(c["base_type"], c["min_ilvl"]) for c in pool}
    for name in dict.fromkeys(p.bases.pin_show):
        if (name, 1) not in known:
            pool.append({"base_type": name, "min_ilvl": 1})
    return p.league, pool[:limit], rates, session


FILENAME = "dropsense.filter"
DETECTED_DIR = discover()
DEFAULT_DIR = DETECTED_DIR or Path.home() / GAME
write_lock = RLock()


def filename(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 140
        or not value.lower().endswith(".filter")
        or value.startswith((".", " "))
        or re.search(r'[/\\:*?"<>|\x00-\x1f]', value)
        or re.match(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9]) *\.", value, re.IGNORECASE)
    ):
        raise ValueError("invalid_filename")
    return value


def target_dir(settings):
    path = settings.get("custom_game_dir", settings.get("game_dir", ""))
    if path and (not Path(path).is_absolute() or path.startswith(("\\\\", "//"))):
        raise ValueError("invalid_dir")
    return Path(path or DEFAULT_DIR)


def update_local(path, **changes):
    with write_lock:
        settings = read(path, {})
        settings.update(changes)
        save(path, settings)
        return settings


def sync_filter_if_enabled(policy, *, manual=False, local_path=LOCAL, root=RUNTIME_ROOT):
    with write_lock:
        settings = read(local_path, {})
        folder = target_dir(settings)
        name = filename(settings.get("filter_filename", FILENAME))
        if not settings.get("custom_game_dir", settings.get("game_dir")) and DETECTED_DIR is None:
            if manual:
                raise ValueError("invalid_dir")
            return None
        if not manual and (not settings.get("auto_write_filter", True) or not folder.is_dir()):
            return None
        if not folder.is_dir():
            raise ValueError("invalid_dir")
        path = folder / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("unsafe_target")
        if not manual and path.exists() and not inspect_filter(path)[0]:
            return None
        result = compile_current(policy)
        data = result.filter_text.encode("utf8")
        changed = not path.exists() or sha256(path.read_bytes()).digest() != sha256(data).digest()
        if changed:
            backups = root / "backups"
            if path.exists():
                backups.mkdir(exist_ok=True)
                backup = backups / (datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f-") + name)
                shutil.copyfile(path, backup)
            atomic(path, result.filter_text)
            owned = sorted(
                (f for f in backups.glob("*.filter") if re.match(r"^\d{8}-\d{6}-\d{6}-", f.name)),
                reverse=True,
            )
            for old in owned[10:]:
                old.unlink()
        record = {
            "path": str(path),
            "filename": name,
            "written_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "changed": changed,
            "size": len(data),
            "mode": "manual" if manual else "auto",
        }
        update_local(local_path, last_write=record)
        return {**record, "stats": result.stats}
