"""Portable settings, Windows document discovery and filter recovery."""
import base64
import ctypes
import os
import sys
import zlib
from pathlib import Path

from .models import Policy
from .storage import LOCAL, POLICY, read, save

GAME = Path("My Games/Path of Exile 2")
PORTABLE = getattr(sys, "frozen", False) and not os.getenv("POE2_STUDIO_DATA_DIR")
PROFILE = Path(os.getenv("LOCALAPPDATA", Path.home())) / "DropSense/profile.json"
PUBLIC = ("custom_game_dir", "filter_filename", "item_language", "auto_write_filter", "check_updates")
MARK = "# DropSense-Policy-1 "


def directories():
    roots = []
    if sys.platform == "win32":
        buf = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
            roots.append(Path(buf.value))
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.getenv(var):
            roots.append(Path(os.environ[var]) / "Documents")
    roots.append(Path.home() / "Documents")
    return list(dict.fromkeys(root / GAME for root in roots if (root / GAME).is_dir()))


def active_filter(folder):
    # The global client has a separate config from the regional clients.
    try:
        raw = (folder / "poe2_production_Config.ini").read_bytes()
        text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig",
                          errors="replace")
        values = {}
        for line in text.splitlines():
            key, _, value = line.partition("=")
            if key.strip() in ("item_filter", "item_filter_loaded_successfully"):
                values[key.strip()] = value.strip().strip('"')
        return values.get("item_filter") or values.get("item_filter_loaded_successfully", "")
    except OSError:
        return ""


def discover():
    found = directories()
    matches = [d for d in found if active_filter(d)]
    return (matches[0] if len(matches) == 1 else
            found[0] if len(found) == 1 else None)


def encode_policy(policy):
    # Keep current defaults explicit so future preset migrations can read the saved choices.
    raw = policy.model_dump_json(exclude={"bases": {"custom_candidates": {"__all__": {"note"}}}}).encode()
    data = base64.b64encode(zlib.compress(raw)).decode()
    return "".join(MARK + data[i:i+120] + "\n" for i in range(0, len(data), 120))


def inspect_filter(path):
    """Return ownership and optional policy. Never interpret arbitrary filter commands."""
    if not path.is_file() or path.is_symlink():
        return False, None
    try:
        with path.open("rb") as f:
            return decode_header(f.read(256 * 1024).decode("utf-8-sig", errors="replace"))
    except OSError:
        return False, None


def decode_header(text):
    lines = text.splitlines()
    if not lines or not lines[0].startswith("# DropSense | "):
        return False, None
    parts = []
    for line in lines[1:]:
        if not line.startswith(MARK):
            break
        parts.append(line[len(MARK):])
    if parts:
        try:
            stream = zlib.decompressobj()
            raw = stream.decompress(base64.b64decode("".join(parts), validate=True), 1024 * 1024)
            if stream.eof and not stream.unused_data:
                return True, Policy.model_validate_json(raw)
        except (ValueError, zlib.error):
            pass
    return True, None


def remember():
    if PORTABLE:
        try:
            local = read(LOCAL, {})
            if "game_dir" in local:
                local.setdefault("custom_game_dir", local["game_dir"])
            save(PROFILE, {"policy": Policy.model_validate(read(POLICY)).model_dump(), "settings": {k: local[k] for k in PUBLIC if k in local}})
        except (OSError, ValueError):
            pass


def initialize(fresh, folder, validate_name):
    if not PORTABLE:
        return
    if not fresh and LOCAL.exists():
        settings = read(LOCAL, {})
        custom = settings.get("custom_game_dir", settings.get("game_dir", ""))
        if custom and not Path(custom).is_dir() and folder:
            settings["custom_game_dir"] = str(folder)
            settings["auto_write_filter"] = False
            settings["restored"] = "旧目录已失效，已检测新目录，请核对后开启自动覆盖"
            save(LOCAL, settings)
    if fresh:
        try:
            data = read(PROFILE, {})
            if data:
                policy = Policy.model_validate(data["policy"])
                local = {k: data["settings"][k] for k in PUBLIC if k in data["settings"]}
                validate_name(local.get("filter_filename", "dropsense.filter"))
                if local.get("custom_game_dir") and not Path(local["custom_game_dir"]).is_dir():
                    local.pop("custom_game_dir")
                    local["auto_write_filter"] = False
                save(POLICY, policy.model_dump())
                save(LOCAL, dict(local, restored="已继承上次使用的设置"))
                return
        except (ValueError, OSError, KeyError, TypeError):
            pass
        if folder:
            try:
                name = validate_name(active_filter(folder) or "dropsense.filter")
                owned, policy = inspect_filter(folder / name)
                if owned:
                    settings = {"filter_filename": name, "auto_write_filter": False}
                    if policy:
                        save(POLICY, policy.model_dump())
                        settings["restored"] = "已从过滤器恢复策略，请核对后开启自动覆盖"
                    else:
                        settings["restored"] = "旧过滤器未保存策略，请导入旧 policy.json 或核对后写入"
                    save(LOCAL, settings)
            except (ValueError, OSError):
                pass
    remember()
