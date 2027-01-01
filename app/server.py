import asyncio
import re
import time
from urllib.parse import quote, urljoin

import httpx
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import pickup, profile
from .base_health import check_result, pricing_health, probe
from .market_fetcher import (
    QUICK_LIMIT, RADAR_CATEGORIES, QuotaExhausted, TradeBlock, fetch_base_prices, fetch_leagues,
    fetch_market, now, VERIFY_LIMIT, search_limiter,
)
from .models import SECTIONS, Policy, candidates, load_policy, save_policy
from .service import (
    DETECTED_DIR,
    FILENAME,
    compile_current,
    filename,
    sync_filter_if_enabled,
    target_dir,
    trade_args,
    update_local,
)
from .storage import BASE_ICONS, BUNDLE_ROOT, I18N, LOCAL, ROOT, TEMPLATE, read, snapshot

from .way import BANDS, base_snapshot, refresh_way

VERSION = "1.4.1"
RELEASE_PAGE = "https://github.com/yifuz/poe2-filter-studio/releases/"
RELEASES = "https://api.github.com/repos/yifuz/poe2-filter-studio/releases/latest"
TAG = re.compile(r"v[0-9]{1,9}[.][0-9]{1,9}[.][0-9]{1,9}")


async def latest_version(client):
    # The public redirect does not consume the shared anonymous REST API quota.
    headers = {"User-Agent": "DropSense/" + VERSION, "Cache-Control": "no-cache"}
    try:
        response = await client.get(RELEASE_PAGE + "latest", headers=headers, follow_redirects=False)
        if response.is_redirect:
            location = urljoin(RELEASE_PAGE, response.headers.get("location", ""))
            prefix = RELEASE_PAGE + "tag/"
            if location.startswith(prefix) and TAG.fullmatch(location[len(prefix):]):
                return location[len(prefix):]
    except (httpx.HTTPError, OSError, ValueError):
        pass
    response = await client.get(RELEASES, headers=headers)
    response.raise_for_status()
    tag = response.json()["tag_name"]
    if not isinstance(tag, str) or not TAG.fullmatch(tag):
        raise ValueError("invalid_release")
    return tag


async def updates(request):
    try:
        async with httpx.AsyncClient(timeout=6) as client:
            tag = await latest_version(client)
        newer = tuple(map(int, tag[1:].split("."))) > tuple(map(int, VERSION.split(".")))
        return JSONResponse({"tag": tag, "newer": newer})
    except httpx.HTTPStatusError as exc:
        limited = exc.response.status_code in (403, 429)
        return JSONResponse({"offline": True, "limited": limited})
    except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError):
        return JSONResponse({"offline": True})


STATIC = BUNDLE_ROOT / "app/static"
probe_lock = asyncio.Lock()
next_probe = 0.0
job = dict(status="idle", done=0, total=0, verified=0, current="", mode="smart", phase="idle",
           skipped=0, started_at=None, eta_seconds=0, rate_wait_seconds=0)
task = None
cancel = asyncio.Event()
market_lock = asyncio.Lock()


def game_dir():
    return target_dir(read(LOCAL, {}))


def sound_files():
    folder = game_dir() / "音效"
    return sorted(f.name for f in folder.glob("*.mp3") if f.is_file() and not f.is_symlink())


async def home(request):
    return FileResponse(STATIC / "index.html")


def state(request):
    p, b = load_policy(), read(TEMPLATE)
    m = snapshot("market", p.league)
    bases = base_snapshot(p, m)
    settings = read(LOCAL, {})
    pool = candidates(b, p, bases)
    folder = game_dir()
    path = folder / filename(settings.get("filter_filename", FILENAME))
    selected = settings.get("custom_game_dir", settings.get("game_dir", ""))
    installed = folder.is_dir() and bool(selected or DETECTED_DIR)
    return JSONResponse(
        {
            "studio": "DropSense",
            "version": VERSION,
            "detected_dirs": [str(d) for d in profile.directories()],
            "active_filter": profile.active_filter(folder) if installed else "",
            "restored": settings.get("restored", ""),
            "presets": {"currency": pickup.CURRENCY, "materials": pickup.MATERIAL,
                        "jewels": pickup.JEWEL, "groups": pickup.MATERIALS},
            "foreign_filter": installed and path.exists() and not profile.inspect_filter(path)[0],
            "policy": p.model_dump(),
            "tiers": p.thresholds(),
            "rates": m.get("rates"),
            "updated": m.get("fetched_at"),
            "bases_updated": bases.get("fetched_at"),
            "candidates": pool,
            "i18n_items": read(I18N, {}),
            "base_icons": read(BASE_ICONS, {}),
            "base_pricing_health": pricing_health(bases, pool, settings),
            **public_settings(settings),
            "base_prices": bases.get("items", []),
            "sections": SECTIONS,
            "jewelry": b["jewelry"],
            "game_dir": str(game_dir()),
            "custom_dir": settings.get("custom_game_dir", settings.get("game_dir", "")),
            "installed": installed,
            "has_session": bool(settings.get("POESESSID")),
            "sounds": sound_files(),
            "job": job,
        }
    )


async def leagues(request):
    try:
        return JSONResponse(await fetch_leagues())
    except (httpx.HTTPError, KeyError, ValueError):
        name = load_policy().league
        return JSONResponse({"leagues": [name], "default": name, "offline": True})


def sync(manual=False):
    return sync_filter_if_enabled(load_policy(), manual=manual, local_path=LOCAL, root=ROOT)


def normalize_item_lang(val):
    if val == "en":
        return "en"
    return "zh-TW"


def public_settings(local):
    item_lang = normalize_item_lang(local.get("item_language", local.get("language", "zh-TW")))
    return {
        "item_language": item_lang,
        "language": item_lang,
        "check_updates": local.get("check_updates", True),
        "auto_write_filter": local.get("auto_write_filter", True),
        "filter_filename": local.get("filter_filename", FILENAME),
        "last_write": local.get("last_write"),
        "custom_game_dir": local.get("custom_game_dir", local.get("game_dir", "")),
    }


async def import_filter(request):
    body = await request.json()
    if not isinstance(body, dict) or not isinstance(body.get("header"), str):
        raise ValueError("invalid_filter")
    _, saved = profile.decode_header(body["header"][:262144])
    if saved is None:
        raise ValueError("invalid_filter")
    return JSONResponse(saved.model_dump())


async def policy(request):
    p = Policy.model_validate(await request.json())
    save_policy(p)
    profile.remember()
    return JSONResponse({"tiers": p.thresholds(), "write": sync()})


def validate_cookie(token):
    if not isinstance(token, str) or (token and not re.fullmatch(r"[a-zA-Z0-9_.=-]{8,256}", token)):
        raise ValueError("invalid_cookie")
    return token


async def settings(request):
    old = read(LOCAL, {})
    if request.method == "GET":
        return JSONResponse(public_settings(old))
    body = await request.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": "invalid_settings"}, status_code=400)
    changes = {}
    if "game_dir" in body or "custom_game_dir" in body:
        path = body.get("custom_game_dir", body.get("game_dir"))
        if not isinstance(path, str) or (
            path.strip() and not target_dir({"game_dir": path.strip()}).is_dir()
        ):
            raise ValueError("invalid_dir")
        changes["custom_game_dir"] = path.strip()
    if "filter_filename" in body:
        changes["filter_filename"] = filename(body["filter_filename"])
    if "auto_write_filter" in body:
        if type(body["auto_write_filter"]) is not bool:
            raise ValueError("invalid_settings")
        changes["auto_write_filter"] = body["auto_write_filter"]
    if "check_updates" in body:
        if type(body["check_updates"]) is not bool:
            raise ValueError("invalid_settings")
        changes["check_updates"] = body["check_updates"]
    if "item_language" in body:
        if body["item_language"] not in ("zh-TW", "en"):
            raise ValueError("invalid_settings")
        changes["item_language"] = body["item_language"]
    elif "language" in body:
        if body["language"] not in ("zh-CN", "zh-TW", "en"):
            raise ValueError("invalid_settings")
        changes["item_language"] = normalize_item_lang(body["language"])
    if "POESESSID" in body:
        changes.update(
            POESESSID=validate_cookie(body["POESESSID"]), base_auth_check=None, base_last_error=None
        )
    if "auto_write_filter" in changes:
        changes["restored"] = ""
    update_local(LOCAL, **changes)
    profile.remember()
    if any(
        k in changes and changes[k] != old.get(k)
        for k in ("auto_write_filter", "custom_game_dir", "filter_filename")
    ):
        sync()
    return JSONResponse({"ok": True, **public_settings(read(LOCAL, {}))})


async def test_auth(request):
    global next_probe
    body = await request.json() if await request.body() else {}
    if not isinstance(body, dict) or type(body.get("save", False)) is not bool:
        raise ValueError("invalid_settings")
    if probe_lock.locked() or job["status"] == "running" or time.monotonic() < next_probe:
        return JSONResponse({"error": "trade_busy"}, status_code=409)
    async with probe_lock:
        cookie = read(LOCAL, {}).get("POESESSID", "")
        if body.get("save"):
            cookie = validate_cookie(body.get("poesessid", cookie))
            update_local(LOCAL, POESESSID=cookie, base_auth_check=None, base_last_error=None)
        result = await probe(load_policy().league, cookie)
        next_probe = time.monotonic() + result.pop("retry_seconds", 1.55)
        update_local(
            LOCAL,
            base_auth_check=result,
            base_last_error=result["status"] if result["status"] == "error" else None,
        )
        return JSONResponse(result)


def compile_api(request):
    r = compile_current(load_policy())
    return JSONResponse(
        {
            "stats": r.stats,
            "selected_bases": r.selected_bases,
            "hot_linked_bases": r.hot_linked_bases,
            "items_preview": r.items_preview,
            "diff_summary": r.diff_summary,
            "validation_warnings": r.validation_warnings,
        }
    )


def export(request):
    if request.method == "POST":
        return JSONResponse(sync(True))
    name = filename(read(LOCAL, {}).get("filter_filename", FILENAME))
    return Response(
        compile_current(load_policy()).filter_text,
        media_type="text/plain",
        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)},
    )


def audio(request):
    name = request.path_params["name"]
    if name not in sound_files():
        return Response(status_code=404)
    return FileResponse(game_dir() / "音效" / name, media_type="audio/mpeg")


async def refresh(request):
    if market_lock.locked():
        return JSONResponse({"error": "市价正在刷新"}, status_code=409)
    async with market_lock:
        league = load_policy().league
        m, result = await asyncio.gather(fetch_market(league), refresh_way(league), return_exceptions=True)
        if isinstance(result, BaseException):
            raise result
        if isinstance(m, BaseException):
            if result != "updated":
                raise m
            return JSONResponse({"market_failed": True, "way": result, "write": sync()})
        return JSONResponse({"coverage": m["coverage"], "way": result, "write": sync()})


async def way_prices(request):
    if market_lock.locked():
        return JSONResponse({"error": "trade_busy"}, status_code=409)
    async with market_lock:
        body = await request.json() if await request.body() else {}
        if not isinstance(body, dict):
            raise ValueError("Invalid refresh options")
        league = load_policy().league
        result = await refresh_way(league, force=body.get("force") is True)
        return JSONResponse({"way": result, "write": sync() if result == "updated" else None})


def progress(done, total, current, **details):
    job.update(done=done, total=total, current=current, **details)


async def run_bases(args, event, mode="smart", policy=None):
    def on_phase1_done():
        update_local(LOCAL, base_auth_check=check_result(200, args[3], True), base_last_error=None)
        job.update(phase1_done=True, write=sync())

    try:
        try:
            await fetch_base_prices(*args, progress_cb=progress, cancel=event, mode=mode,
                                    policy=policy, on_phase1_done=on_phase1_done)
        except asyncio.CancelledError:
            job.update(status="cancelled", write=sync() if job.get("phase1_done") or job.get("verified") else None)
            return
        if job.get("done", 0) > job.get("skipped", 0):
            update_local(LOCAL, base_auth_check=check_result(200, args[3], True), base_last_error=None)
        job.update(status="done", write=sync())
    except TradeBlock as exc:
        check = check_result(exc.code, args[3], challenge=True)
        update_local(LOCAL, base_auth_check=check, base_last_error=check["status"])
        job.update(status="error", error="long_quota" if isinstance(exc, QuotaExhausted) else check["status"])
        if exc.code == 429 and job.get("verified"):
            job["write"] = sync()
    except (httpx.HTTPError, ValueError, OSError, KeyError, TypeError, AttributeError):
        update_local(LOCAL, base_last_error="error")
        job.update(status="error", error="error")
    finally:
        job.update(rate_wait_seconds=0, eta_seconds=0, current="")
        p = load_policy()
        cache = base_snapshot(p)
        job["base_pricing_health"] = pricing_health(
            cache, candidates(read(TEMPLATE), p, cache), read(LOCAL, {})
        )


async def bases(request):
    global task, cancel
    body = await request.json() if await request.body() else {}
    if isinstance(body, dict) and "mode" not in body:
        return await way_prices(request)
    if (task and not task.done()) or probe_lock.locked() or time.monotonic() < next_probe:
        return JSONResponse({"error": "trade_busy"}, status_code=409)
    if not isinstance(body, dict) or body.get("mode", "smart") not in ("smart", "quick", "full", "single"):
        return JSONResponse({"error": "invalid_mode"}, status_code=400)
    p = load_policy()
    mode = body["mode"]
    args = trade_args(p) if mode == "single" else trade_args(p, legacy=True)
    if mode == "single":
        pool = [c for c in args[1] if c["base_type"] == body.get("base_type")
                and c["min_ilvl"] == body.get("min_ilvl")]
        if not pool:
            return JSONResponse({"error": "invalid_candidate"}, status_code=400)
        level = pool[0]["min_ilvl"]
        pool = [dict(pool[0], max_ilvl=next(hi for lo, hi in BANDS.values() if lo <= level <= hi))]
        args = (args[0], pool, *args[2:])
        mode = "full"
    total = len(RADAR_CATEGORIES) + VERIFY_LIMIT if mode == "smart" else len(args[1])
    if mode == "quick":
        total = min(QUICK_LIMIT, total)
    job.clear()
    job.update(status="running", league=args[0], mode=mode,
               phase={"smart": "radar_scan", "quick": "quick"}.get(mode, "fetching"), phase1_done=False,
               done=0, total=total, skipped=0, verified=0, current="", started_at=now(),
               eta_seconds=round(search_limiter.estimate(total)), rate_wait_seconds=0)
    cancel = asyncio.Event()
    task = asyncio.create_task(run_bases(args, cancel, mode=mode, policy=p))
    return JSONResponse(job, status_code=202)


async def status(request):
    if request.method == "POST":
        cancel.set()
    return JSONResponse(job)


app = Starlette(
    routes=[
        Route("/", home),
        Route("/api/state", state),
        Route("/api/updates", updates),
        Route("/api/import-filter", import_filter, methods=["POST"]),
        Route("/api/leagues", leagues),
        Route("/api/compile", compile_api),
        Route("/api/export", export, methods=["GET", "POST"]),
        Route("/api/policy", policy, methods=["POST", "PUT"]),
        Route("/api/settings", settings, methods=["GET", "POST", "PUT"]),
        Route("/api/bases/test-auth", test_auth, methods=["POST"]),
        Route("/api/market/refresh", refresh, methods=["POST"]),
        Route("/api/fetch-market", refresh, methods=["POST"]),
        Route("/api/way", way_prices, methods=["POST"]),
        Route("/api/fetch-bases", bases, methods=["POST"]),
        Route("/api/jobs/bases", status),
        Route("/api/jobs/bases/cancel", status, methods=["POST"]),
        Route("/api/audio/{name}", audio),
        Mount("/static", app=StaticFiles(directory=STATIC)),
    ]
)
app.add_middleware(GZipMiddleware, minimum_size=1500)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


async def local_only(request, call_next):
    if request.method in ("PUT", "POST"):
        origin = request.headers.get("origin")
        if (origin and origin != str(request.base_url).rstrip("/")) or (
            request.headers.get("content-length") != "0"
            and request.headers.get("content-type", "").split(";")[0] != "application/json"
        ):
            return JSONResponse({"error": "仅支持本机 JSON 请求"}, status_code=403)
    try:
        result = await call_next(request)
    except ValidationError as exc:
        err = exc.errors(include_input=False)[0]
        msg = ".".join(map(str, err["loc"])) + " " + err["msg"]
        return JSONResponse({"error": msg}, status_code=422)
    except (ValueError, OSError, httpx.HTTPError, KeyError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    result.headers["Cache-Control"] = "no-store"
    result.headers["X-Content-Type-Options"] = "nosniff"
    result.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' https://web.poecdn.com https://cdn.poe2db.tw; "
        "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
    )
    return result


app.add_middleware(BaseHTTPMiddleware, dispatch=local_only)

if __name__ == "__main__":
    import threading
    import webbrowser

    import uvicorn

    threading.Timer(1.2, webbrowser.open, args=["http://127.0.0.1:8765"]).start()
    uvicorn.run(app, host="127.0.0.1", port=8765)
