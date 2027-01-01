"""Read the POE2WAY public page without sharing Trade2 credentials."""
import asyncio
from datetime import UTC, date, datetime
import json
import re

import httpx

from .market_fetcher import QUOTE_TTL, now, trade_rates, usable_bases
from .storage import I18N, TEMPLATE, cache_path, read, save, snapshot

URL = "https://www.poe2way.com/market/bases"
BANDS = {"<75": (1, 74), "75-79": (75, 79), "80": (80, 80),
         "81": (81, 81), "82": (82, 82), "83+": (83, 100)}
OTHER = {"waystones", "trial-coins", "tablets", "charms", "life-flasks", "mana-flasks"}


def parse_page(html, league, known):
    # Decode JSON fragments only. Never execute page scripts.
    chunks = re.findall(r'<script[^>]*>self\.__next_f\.push\((\[1,.*?\])\)</script>', html)
    stream = "".join(json.loads(c)[1] for c in chunks)
    match = re.search(r'\{"league":"[^"]+","asOfDay":', stream)
    if not match:
        raise ValueError("Missing POE2WAY table")
    table = json.JSONDecoder().raw_decode(stream, match.start())[0]
    if table["league"] != league:
        raise ValueError("Unexpected league")
    day = date.fromisoformat(table["asOfDay"])
    if not 0 <= (datetime.now(UTC).date() - day).days <= 7:
        raise ValueError("Unexpected market date")
    rows, seen = [], set()
    for item in table["items"]:
        name = item["nameEn"]
        if item["baseKind"] != "normal" or name in seen:
            raise ValueError("Unexpected base variant")
        seen.add(name)
        if name not in known or item["cls"] in OTHER:
            continue
        for band, data in item["bands"].items():
            if band not in BANDS:
                raise ValueError("Unexpected item level")
            plain = next((v for v in data["variants"]
                          if v["sockets"] == 0 and v["maxQuality"] == 20), None)
            if not plain:
                continue
            prices = [plain[k] for k in ("p10Ex", "p25Ex", "medianEx")]
            count = plain["priceListings"]
            if not all(type(n) in (int, float) and 0 < n <= 1e9 for n in prices):
                continue
            if type(count) is not int or count < 1 or prices != sorted(prices):
                continue
            start = date.fromisoformat(plain["priceFrom"])
            latest = date.fromisoformat(plain["latestDay"])
            if not start <= latest <= day:
                continue
            rows.append(dict(base_type=name, band=band, p10=prices[0], p25=prices[1], p50=prices[2],
                             count=count, price_from=start.isoformat(), latest=latest.isoformat()))
    if not rows:
        raise ValueError("No ordinary equipment quotes")
    return dict(league=league, fetched_at=now(), as_of=day.isoformat(), items=rows,
                source_count=len(seen), equipment_count=len({r["base_type"] for r in rows}))


def fresh(cache, ttl=QUOTE_TTL):
    if not cache.get("fetched_at"):
        return False
    age = datetime.now(UTC) - datetime.fromisoformat(cache["fetched_at"]).astimezone(UTC)
    return 0 <= age.total_seconds() < ttl


async def refresh_way(league, force=False):
    old = snapshot("way", league)
    if fresh(old, 180 if force else QUOTE_TTL):
        return "cached"
    try:
        async with asyncio.timeout(22), httpx.AsyncClient(timeout=15) as client:
            async with client.stream("GET", URL, params={"league": league, "kind": "normal"}) as r:
                r.raise_for_status()
                raw = bytearray()
                async for chunk in r.aiter_bytes(65536):
                    raw.extend(chunk)
                    if len(raw) > 16 * 1024 * 1024:
                        raise ValueError("POE2WAY response too large")
        data = await asyncio.to_thread(parse_page, raw.decode(), league, read(I18N))
        if old and data["as_of"] < old["as_of"]:
            raise ValueError("Older snapshot")
        save(cache_path("way", league), data)
        return "updated"
    except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError, OSError,
            IndexError, AttributeError, OverflowError, RecursionError):
        return "unavailable"


# The sample count covers a window, not just the last active day.
DISCOUNTS = {"high": 1.0, "medium": 1.0, "low": 0.8, "very_low": 0.5, "invalid": 0.0}


def confidence(days, count, span=0):
    if days < 0 or span < 0 or count < 1 or days > 14:
        return "invalid"
    if days <= 1 and span <= 1 and count >= 10:
        return "high"
    if days <= 3 and span <= 3 and count >= 5:
        return "medium"
    if days <= 7 and span <= 7 and count >= 3:
        return "low"
    return "very_low"


def quote_grade(row, today):
    try:
        start = date.fromisoformat(row["price_from"])
        latest = date.fromisoformat(row["latest"])
    except (KeyError, TypeError, ValueError):
        return "invalid"
    return confidence((today - latest).days, row["count"], (latest - start).days)


def base_snapshot(policy, market=None):
    league = policy.league
    way = snapshot("way", league)
    manual = usable_bases(snapshot("bases", league))
    if not way:
        return manual
    rates = trade_rates(market if market is not None else snapshot("market", league))
    factor = rates.get("exalted")
    floors = {}
    for level, names in read(TEMPLATE)["base_candidates"].items():
        for name in names:
            floors[name] = min(int(level), floors.get(name, 100))
    custom = {}
    for c in policy.bases.custom_candidates:
        custom[c.base_type] = min(c.min_ilvl, custom.get(c.base_type, 100))
    floors.update(custom)
    result = {}
    today = datetime.now(UTC).date()
    stale = not fresh(way)
    for row in way["items"]:
        name = row["base_type"]
        lo, hi = BANDS[row["band"]]
        lo = max(lo, floors.get(name, 1))
        if lo > hi:
            continue
        grade = quote_grade(row, today)
        multiplier = DISCOUNTS[grade]
        key = policy.bases.percentile if grade == "high" else "p10"
        price = row[key] * multiplier * factor if factor and multiplier and not stale else None
        result[name, lo] = dict(row, min_ilvl=lo, max_ilvl=hi, method="way", confidence=grade,
                                price_chaos=price, percentile=key, multiplier=multiplier, expired=stale,
                                checked_at=way["fetched_at"])
    for row in manual["items"]:
        # Legacy minimum-only prices cannot represent an exact band.
        if "max_ilvl" not in row or row.get("expired"):
            continue
        pair = row["base_type"], row["min_ilvl"]
        if pair in result and result[pair]["max_ilvl"] == row["max_ilvl"]:
            result[pair]["comparison"] = row
        elif pair[1] >= floors.get(pair[0], 1):
            result[pair] = row
    return dict(way, mode="way", items=list(result.values()), stale=stale, missing_rate=not factor)
