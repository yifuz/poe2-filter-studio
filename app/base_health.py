"""Trade2 reachability, never an account identity check."""

import asyncio
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

from .market_fetcher import HEADERS, TRADE, TradeBlock, now, search_limiter, trade_query

BLOCKED = {"auth_invalid", "blocked", "rate_limited"}
DETAILS = {
    "ok_logged_in": "Search succeeded with cookie. Account identity is unverified.",
    "ok_anonymous": "Anonymous search succeeded.",
    "auth_invalid": "Request with cookie rejected. Check session or site restrictions.",
    "blocked": "Access denied or challenge page.",
    "rate_limited": "Trade2 rate limit reached.",
    "error": "Search failed or returned an unexpected response.",
}


def check_result(code, cookie, success=False, challenge=False):
    if code == 429:
        status = "rate_limited"
    elif code in (401, 403):
        status = "auth_invalid" if cookie else "blocked"
    elif challenge:
        status = "blocked"
    elif success:
        status = "ok_logged_in" if cookie else "ok_anonymous"
    else:
        status = "error"
    return {
        "status": status,
        "http_status": code,
        "checked_at": now(),
        "has_cookie": bool(cookie),
        "detail": DETAILS[status],
    }


async def probe(league, cookie):
    code = None
    try:
        if search_limiter.wait_seconds():
            return check_result(429, cookie)
        async with (
            asyncio.timeout(2),
            httpx.AsyncClient(
                headers=HEADERS, timeout=2, cookies={"POESESSID": cookie} if cookie else {}
            ) as client,
        ):
            await search_limiter.acquire(asyncio.Event())
            response = await client.post(
                TRADE + "/search/" + quote(league, safe=""), json=trade_query("Heavy Belt", 1)
            )
        code = response.status_code
        search_limiter.update(response.headers, code)
        html = "text/html" in response.headers.get(
            "content-type", ""
        ) or response.text.lstrip().startswith("<")
        valid = False
        if response.is_success and not html:
            obj = response.json()
            valid = isinstance(obj, dict) and isinstance(obj.get("result"), list) and bool(obj.get("id"))
        return check_result(code, cookie, valid, html)
    except TradeBlock as exc:
        return check_result(exc.code, cookie)
    except (TimeoutError, httpx.HTTPError, ValueError):
        return check_result(code, cookie)


def pricing_health(cache, candidates, settings):
    active = {(c["base_type"], c["min_ilvl"]) for c in candidates}
    priced = {
        (r["base_type"], r["min_ilvl"]): r
        for r in cache.get("items", [])
        if not r.get("pruned_from") and (r.get("price_chaos") or 0) > 0
        and (r["base_type"], r["min_ilvl"]) in active
    }
    check = settings.get("base_auth_check")
    error = check["status"] if check and check["status"] in BLOCKED else None
    updated = cache.get("fetched_at")
    age = None
    if updated:
        age = max(
            0,
            (datetime.now(UTC) - datetime.fromisoformat(updated).astimezone(UTC)).total_seconds() / 86400,
        )
    expired = sum(bool(r.get("expired")) for r in cache.get("items", [])
                  if (r["base_type"], r["min_ilvl"]) in active)
    state = (
        "auth_error"
        if error
        else "stale" if expired
        else "unfetched"
        if not priced and not cache.get("radar_checked")
        else "stale"
        if age is None or age >= 1
        else "active"
    )
    if cache.get("mode") == "way":
        state = "stale" if cache.get("stale") or cache.get("missing_rate") else "active"
    return {
        "equipment_count": cache.get("equipment_count"),
        "missing_rate": cache.get("missing_rate", False),
        "state": state,
        "mode": cache.get("mode"),
        "radar_checked": cache.get("radar_checked", 0),
        "priced_count": len(priced),
        "expired_count": expired,
        "total_candidates": len(active),
        "updated_at": updated,
        "age_days": round(age, 3) if age is not None else None,
        "has_cookie": bool(settings.get("POESESSID")),
        "last_error": error or settings.get("base_last_error"),
        "auth_check": check,
    }
