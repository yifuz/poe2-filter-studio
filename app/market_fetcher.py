import asyncio
import inspect
import math
import statistics
import time
from collections import defaultdict, deque
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import httpx
from pydantic import TypeAdapter

from .models import Name
from .storage import cache_path, save, snapshot

SCOUT = "https://api.poe2scout.com"
TRADE = "https://www.pathofexile.com/api/trade2"
HEADERS = {"User-Agent": "PoE2-Filter-Studio/1.0"}
validate_name = TypeAdapter(Name).validate_python


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def positive(x):
    return isinstance(x, (float, int)) and math.isfinite(x) and x > 0


async def scout_get(client, path, **params):
    for attempt in range(3):
        try:
            r = await client.get(path, params=params)
            if r.status_code < 500 or attempt == 2:
                r.raise_for_status()
                return r.json()
        except httpx.TransportError:
            if attempt == 2:
                raise
        await asyncio.sleep(1 + attempt)


async def fetch_leagues():
    async with httpx.AsyncClient(base_url=SCOUT, headers=HEADERS, timeout=10) as client:
        realms, leagues = await asyncio.gather(
            scout_get(client, "/Realms"), scout_get(client, "/poe2/Leagues")
        )
    default = next(x["DefaultLeagueValue"] for x in realms if x["GameApiId"] == "poe2")
    return {"default": default, "leagues": list(dict.fromkeys([default] + [x["Value"] for x in leagues]))}


def prices(raw, rates):
    logs = [x for x in (raw.get("PriceLogs") or []) if x and positive(x.get("Price"))]
    price = logs[0]["Price"] if logs else raw.get("CurrentPrice")
    price = price if positive(price) else None
    change = None
    if logs and logs[0].get("Time"):
        latest = datetime.fromisoformat(logs[0]["Time"])
        for x in logs[1:]:
            if x.get("Time") and (latest - datetime.fromisoformat(x["Time"])).total_seconds() == 86400:
                change = round(100 * (price / x["Price"] - 1), 2)
                break
    return {
        "price_chaos": price,
        "price_exalted": price / rates["exalted"] if price else None,
        "price_divine": price / rates["divine"] if price else None,
        "change_24h": change,
        "price_time": logs[0].get("Time") if logs else None,
    }


def aggregate_uniques(rows):
    groups = defaultdict(list)
    for item in rows:
        groups[item["base_type"]].append(item)
    result = {}
    for base, group in sorted(groups.items()):
        group.sort(key=lambda i: (-(i["price_chaos"] or 0), i["name"]))
        values = [x["price_chaos"] for x in group if x["price_chaos"]]
        result[base] = {
            "uniques": group,
            "max_price_chaos": max(values, default=None),
            "min_price_chaos": min(values, default=None),
            "is_multi_base": len(group) > 1,
        }
    return result


async def fetch_market(league):
    path = f"/poe2/Leagues/{quote(league, safe='')}/"
    async with httpx.AsyncClient(base_url=SCOUT, headers=HEADERS, timeout=35) as client:
        refs, cats = await asyncio.gather(
            scout_get(client, path + "ReferenceCurrencies"), scout_get(client, path + "Items/Categories")
        )
        relative = {x["ApiId"]: x["RelativePrice"] for x in refs}
        if not all(positive(relative.get(k)) for k in ("chaos", "exalted", "divine")):
            raise ValueError("赛季汇率不完整，保留原缓存")
        rates = {k: relative[k] / relative["chaos"] for k in ("exalted", "chaos", "divine")}
        gate = asyncio.Semaphore(4)

        async def category(kind, cat):
            rows = []
            page = 1
            while True:
                async with gate:
                    data = await scout_get(
                        client,
                        path + kind + "/ByCategory",
                        category=cat,
                        referenceCurrency="chaos",
                        page=page,
                        perPage=200,
                    )
                if data["CurrentPage"] != page:
                    raise ValueError(f"{cat} 分页异常")
                for raw in data["Items"]:
                    meta = raw.get("ItemMetadata") or {}
                    unique = kind == "Uniques"
                    base = (raw.get("Type") if unique else raw.get("Text")) or meta.get("base_type")
                    row = dict(
                        base_type=validate_name(base),
                        category=cat,
                        icon=raw.get("IconUrl"),
                        name=validate_name(raw["Name"] if unique else base),
                        **prices(raw, rates),
                    )
                    if unique:
                        row["chanceable"] = raw.get("IsChanceable")
                    else:
                        row.update(
                            api_id=raw["ApiId"],
                            max_stack_size=int(meta.get("max_stack_size") or 1),
                            metadata_base=meta.get("base_type"),
                        )
                    rows.append(row)
                if page >= data["Pages"]:
                    if len(rows) != data["Total"]:
                        raise ValueError(f"{cat} 数量不一致，请重试")
                    return rows
                page += 1

        requests = [
            (kind, x["ApiId"])
            for kind, key in (("Currencies", "CurrencyCategories"), ("Uniques", "UniqueCategories"))
            for x in cats[key]
        ]
        results = await asyncio.gather(*(category(*pair) for pair in requests))
    currencies, uniques, coverage = [], [], {}
    for (kind, cat), rows in zip(requests, results):
        coverage[kind + "/" + cat] = len(rows)
        (currencies if kind == "Currencies" else uniques).extend(rows)
    if not currencies or not uniques:
        raise ValueError("行情为空，保留原缓存")
    data = {
        "league": league,
        "fetched_at": now(),
        "rates": rates,
        "coverage": coverage,
        "currencies": currencies,
        "unique_bases": aggregate_uniques(uniques),
    }
    old = snapshot("market", league)
    if old:
        save(cache_path("market", league, True), old)
    save(cache_path("market", league), data)
    return data


class TradeBlock(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


class QuotaExhausted(TradeBlock):
    def __init__(self):
        super().__init__(429, "Trade2 长周期配额已用完，请稍后再试。")


SEARCH_RULES = "5:10:60,15:60:300,30:300:1800,300:21600:3600"
FETCH_RULES = "12:4:10,16:12:300,50:300:300,1000:21600:1800"
MODES = ("smart", "incremental", "full", "quick")
QUICK_LIMIT = 10
RADAR_CATEGORIES = ("weapon", "armour", "accessory.ring", "accessory.amulet", "accessory.belt")
VERIFY_LIMIT = 22


def triples(value):
    for rule in value.split(","):
        fields = rule.strip().split(":")
        if len(fields) == 3 and all(x.isdecimal() for x in fields):
            yield tuple(map(int, fields))


class SlidingWindowLimiter:
    """One request stream, with independent windows per server quota scope."""

    def __init__(self, rules="", clock=time.monotonic):
        self.clock = clock
        self.blocked_until = 0
        self.rules = {}
        self.history = defaultdict(deque)
        self.update({"x-rate-limit-ip": rules})

    def update(self, headers, status=200):
        headers = httpx.Headers(headers)
        now_ts = self.clock()
        retry = headers.get("retry-after")
        delay = 0
        if retry:
            try:
                delay = float(retry)
            except ValueError:
                try:
                    delay = parsedate_to_datetime(retry).timestamp() - time.time()
                except (ValueError, TypeError, OverflowError):
                    pass
        for scope in ("ip", "account", "client"):
            key = "x-rate-limit-" + scope
            limits = list(triples(headers.get(key, "")))
            valid = [rule for rule in limits if rule[0] and rule[1]]
            if valid:
                self.rules[scope] = valid
            for used, window, penalty in triples(headers.get(key + "-state", "")):
                delay = max(delay, penalty)
                events = self.history[scope, window]
                self.expire(events, now_ts, window)
                # Unknown requests (other clients or a restart) have no known expiry.
                events.extend([now_ts] * max(0, used - len(events)))
        if status == 429 and delay <= 0:
            delay = 60
        self.blocked_until = max(self.blocked_until, now_ts + delay)

    @staticmethod
    def expire(events, t, window):
        while events and events[0] + window + 0.25 <= t:
            events.popleft()

    def windows(self):
        for scope, rules in self.rules.items():
            for cap, window, _ in rules:
                yield cap, window, self.history[scope, window]

    def wait_seconds(self):
        t = self.clock()
        until = max(t, self.blocked_until)
        for cap, window, events in self.windows():
            self.expire(events, t, window)
            if window >= 3600:
                if len(events) >= cap:
                    raise QuotaExhausted()
            elif len(events) >= max(1, cap - 1):
                until = max(until, events[0] + window + 0.25)
        return until - t

    def estimate(self, count):
        """Simulate remaining slots without consuming them or extending long windows."""
        start = self.clock()
        t = max(start, self.blocked_until)
        windows = [(max(1, cap - 1), window, events.copy())
                   for cap, window, events in self.windows() if window < 3600]
        for _ in range(count):
            for limit, window, events in windows:
                if len(events) >= limit:
                    t = max(t, events[-limit] + window + 0.25)
                events.append(t)
        return t - start if count else 0

    async def acquire(self, cancel, on_wait=None):
        while not cancel.is_set():
            delay = self.wait_seconds()
            if on_wait:
                on_wait(math.ceil(delay))
            if not delay:
                t = self.clock()
                for _, _, events in self.windows():
                    events.append(t)
                return
            try:
                await asyncio.wait_for(cancel.wait(), min(delay, 1) if on_wait else delay)
            except TimeoutError:
                continue
        raise asyncio.CancelledError


# Keep quota history across refreshes and connection probes in this process.
search_limiter = SlidingWindowLimiter(SEARCH_RULES)
fetch_limiter = SlidingWindowLimiter(FETCH_RULES)


QUOTE_METHOD = "securable-v1"
QUOTE_TTL = 24 * 3600


def trade_rates(market):
    # Trade2 currency ids match Scout ApiId, not translated display names.
    rates = {r["api_id"]: r["price_chaos"] for r in market.get("currencies", [])
             if r.get("api_id") and positive(r.get("price_chaos"))}
    rates.update({k: v for k, v in market.get("rates", {}).items() if positive(v)})
    return rates


def estimate_listings(rows, rates):
    sellers = {}
    excluded = 0
    for index, row in enumerate(rows[:10]):
        if not row or row.get("gone"):
            continue
        listing = row.get("listing") or {}
        price = listing.get("price") or {}
        currency, amount = price.get("currency"), price.get("amount")
        factor = rates.get(currency)
        if not positive(factor) or not positive(amount):
            excluded += 1
            continue
        seller = ((listing.get("account") or {}).get("name") or "").strip().casefold() or index
        value = amount * factor
        if seller not in sellers or value < sellers[seller]["chaos"]:
            sellers[seller] = dict(currency=currency, amount=amount, chaos=value)
    samples = sorted(sellers.values(), key=lambda x: x["chaos"])
    estimate = statistics.median(x["chaos"] for x in samples[:3]) if samples else None
    return dict(price_chaos=estimate, samples=samples, excluded=excluded)


def listing_price(rows, rates):
    return estimate_listings(rows, rates)["price_chaos"]


def trade_query(name, level):
    filters = {
        "type_filters": {"filters": {"rarity": {"option": "normal"}}},
        "req_filters": {"filters": {"ilvl": {"min": level}}},
        "misc_filters": {"filters": {"corrupted": {"option": "false"}}},
    }
    body = {
        "query": {"status": {"option": "securable"}, "type": name, "filters": filters},
        "sort": {"price": "asc"},
    }
    return body


def radar_query(category, threshold, hot_threshold=10):
    level = 82 if category in ("weapon", "armour") else 81
    body = trade_query("", level)
    body["sort"] = {"indexed": "desc"}
    radar_min = max(10, int(hot_threshold), int(threshold))
    query = body["query"]
    del query["type"]
    filters = query["filters"]
    filters["type_filters"]["filters"]["category"] = {"option": category}
    filters["trade_filters"] = {"filters": {"price": {"min": radar_min, "option": "chaos"}}}
    return body


def priority_targets(policy):
    targets = [("Heavy Belt", 1), ("Utility Belt", 1)]
    if policy:
        targets.extend((name, 1) for name in policy.bases.pin_show)
        targets.extend((c.base_type, c.min_ilvl) for c in policy.bases.custom_candidates)
    return list(dict.fromkeys(targets))


def radar_targets(discovered, policy, budget):
    targets = priority_targets(policy)
    # Give each name its highest level first, then use spare slots for lower levels.
    highest = {}
    for name, level in discovered:
        highest[name] = max(level, highest.get(name, 0))

    def rank(pair):
        name, level = pair
        signals = discovered[pair]
        prices = [price for _, price in signals]
        sellers = len({seller for seller, _ in signals if seller})
        return (level != highest[name], -sellers, -statistics.median(prices),
                -len(prices), -max(prices), name, -level)

    targets.extend(sorted(discovered, key=rank))
    return list(dict.fromkeys(targets))[:budget]


def fresh(row):
    if row.get("method") != QUOTE_METHOD:
        return False
    try:
        age = datetime.now(UTC) - datetime.fromisoformat(row["checked_at"]).astimezone(UTC)
        return 0 <= age.total_seconds() < QUOTE_TTL
    except (KeyError, TypeError, ValueError):
        return False


def usable_bases(cache):
    # Keep radar candidates and their icons, but never compile an old quote.
    items = []
    for row in cache.get("items", []):
        if fresh(row):
            items.append(row)
        else:
            items.append(dict(row, price_chaos=None, expired=True))
    return dict(cache, items=items)


class BaseRefresh:
    def __init__(self, league, rates, policy, mode, cancel, callback):
        self.league = league
        self.rates = rates
        self.policy = policy
        self.threshold = policy.bases.min_chaos if policy else 5
        self.mode = mode
        self.cancel = cancel
        self.callback = callback
        # Original CLI integrations may accept only (done, total, current).
        self.detailed = callback is not None and any(
            param.kind == inspect.Parameter.VAR_KEYWORD
            for param in inspect.signature(callback).parameters.values()
        )
        self.cache = snapshot("bases", league) or {"league": league, "items": []}
        self.items = {(i["base_type"], i["min_ilvl"]): i for i in self.cache["items"]}
        self.upper = {}
        self.discovered = defaultdict(list)
        self.indexed_sort = True
        self.seen = set()
        self.skipped = self.done = self.sent = self.verified = 0
        self.current = ""
        self.waits = {"search": 0, "fetch": 0}
        self.started = time.monotonic()
        self.started_at = now()

    def report(self):
        if not self.callback:
            return
        if not self.detailed:
            self.callback(self.done, self.total, self.current)
            return
        wait = max(self.waits.values())
        left = self.total - self.done
        pace = (time.monotonic() - self.started) / max(1, self.done - self.skipped)
        eta = max(wait, search_limiter.estimate(self.total - self.sent - self.skipped),
                  min(3, max(0.5, pace)) * left)
        self.callback(
            self.done, self.total, self.current, mode=self.mode, phase=self.phase,
            verified=self.verified, skipped=self.skipped,
            started_at=self.started_at, eta_seconds=math.ceil(eta), rate_wait_seconds=wait,
        )

    async def request(self, kind, path, **kwargs):
        def waiting(seconds):
            if self.waits[kind] != seconds:
                self.waits[kind] = seconds
                self.report()

        limiter = search_limiter if kind == "search" else fetch_limiter
        await limiter.acquire(self.cancel, waiting)
        if kind == "search":
            self.sent += 1
        method = "POST" if kind == "search" else "GET"
        response = await self.client.request(method, TRADE + path, **kwargs)
        limiter.update(response.headers, response.status_code)
        if self.cancel.is_set():
            raise asyncio.CancelledError
        if response.status_code == 429:
            raise TradeBlock(429, "Trade2 已限流，停止本轮查询，请稍后重试。")
        if response.status_code in (401, 403) or "text/html" in response.headers.get("content-type", ""):
            raise TradeBlock(response.status_code, "Trade2 拒绝访问，请检查登录状态或在本机设置 POESESSID。")
        response.raise_for_status()
        return response.json()

    def discover(self, rows):
        for row in rows:
            if not row or row.get("gone"):
                continue
            item = row.get("item") or {}
            key = row.get("id") or item.get("id")
            level = item.get("ilvl")
            if not key or key in self.seen or not isinstance(level, int) or level < 81:
                continue
            try:
                name = validate_name(item.get("baseType") or item.get("typeLine"))
            except ValueError:
                continue
            self.seen.add(key)
            account = (row.get("listing") or {}).get("account") or {}
            seller = (account.get("name") or "").strip().casefold()
            price = listing_price([row], self.rates) or 0
            self.discovered[name, min(level, 82)].append((seller, price))

    def prune(self, chain, row):
        if self.phase != "backfill" or row["min_ilvl"] != 82:
            return
        price = row["price_chaos"]
        cheap = price is not None and price < min(self.threshold, 1.0)
        if row.get("listings") != 0 and not cheap:
            return
        for pair in list(chain):
            name, level = pair
            if level not in (81, 78):
                continue
            chain.remove(pair)
            self.items[pair] = dict(base_type=name, min_ilvl=level, checked_at=row["checked_at"], method=QUOTE_METHOD,
                                    pruned_from=82, price_chaos=None,
                                    radar=self.items.get(pair, {}).get("radar", False))
            self.done += 1
            self.skipped += 1

    def save(self):
        self.cache.update(items=list(self.items.values()))
        save(cache_path("bases", self.league), self.cache)

    def record(self, chain, rows, query):
        pair = chain.popleft()
        name, level = pair
        row = dict(base_type=name, min_ilvl=level, listings=len(rows),
                   method=QUOTE_METHOD, checked_at=now(), query_id=query,
                   **estimate_listings(rows, self.rates))
        icon_url = next(
            (r.get("item", {}).get("icon") for r in rows if isinstance(r, dict) and r.get("item", {}).get("icon")),
            self.items.get(pair, {}).get("icon"),
        )
        if pair in self.upper:
            row["max_ilvl"] = self.upper[pair]
        if icon_url:
            row["icon"] = icon_url
        if pair in self.discovered or self.items.get(pair, {}).get("radar"):
            row["radar"] = True
        self.items[pair] = row
        self.prune(chain, row)
        self.cache.pop("radar_checked", None)
        self.cache.update(fetched_at=row["checked_at"], mode=self.mode)
        self.save()

    async def search(self, name, level, scan):
        path = "/search/" + quote(self.league, safe="")
        if not scan:
            body = trade_query(name, level)
            upper = self.upper.get((name, level))
            if upper:
                body["query"]["filters"]["req_filters"]["filters"]["ilvl"]["max"] = upper
            return await self.request("search", path, json=body)
        hot = self.policy.bases.hot_base_min_chaos if self.policy else 10
        body = radar_query(name, self.threshold, hot)
        if self.indexed_sort:
            try:
                return await self.request("search", path, json=body)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code not in (400, 422):
                    raise
                # Count the rejected request against the same 27-search ceiling.
                self.indexed_sort = False
        body["sort"] = {"price": "asc"}
        return await self.request("search", path, json=body)

    async def pipeline(self, chains, scan=False):
        # Each chain is independent. Only a lower ilvl depends on the preceding result.
        if not chains:
            return
        ready = asyncio.Queue()
        pending = asyncio.Queue()
        for chain in chains:
            ready.put_nowait(chain)

        async def produce():
            while (chain := await ready.get()) is not None:
                name, level = chain[0]
                self.current = name if scan else f"{name} · i{level}"
                self.report()
                data = await self.search(name, level, scan)
                ids = data["result"][:30 if scan else 10]
                pending.put_nowait((chain, data["id"], ids))
            pending.put_nowait(None)

        async def consume():
            remaining = len(chains)
            while (work := await pending.get()) is not None:
                chain, query, ids = work
                rows = []
                for start in range(0, len(ids), 10):
                    path = "/fetch/" + ",".join(ids[start:start + 10])
                    batch = await self.request("fetch", path, params={"query": query})
                    rows.extend(batch["result"])
                if scan:
                    chain.popleft()
                    self.discover(rows)
                else:
                    self.record(chain, rows, query)
                    self.verified += 1
                self.done += 1
                self.report()
                if chain:
                    ready.put_nowait(chain)
                else:
                    remaining -= 1
                    if not remaining:
                        ready.put_nowait(None)

        tasks = [asyncio.create_task(worker()) for worker in (produce, consume)]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    def incremental_chains(self, pairs, verified):
        groups = defaultdict(deque)
        cached = {name: self.items[name, level] for name, level in verified if level == 82}
        for pair in sorted(pairs, key=lambda pair: -pair[1]):
            name, level = pair
            row = self.items.get(pair, {})
            if fresh(row):
                self.done += 1
                self.skipped += 1
                if level == 82:
                    cached[name] = row
            else:
                groups[name].append(pair)
        before = self.skipped
        for name, row in cached.items():
            self.prune(groups[name], row)
        if self.skipped > before:
            self.save()
        return [chain for chain in groups.values() if chain]

    def quick_targets(self, pairs):
        # Old prices only determine query order. Never expose them as current estimates.
        preferred = set(priority_targets(self.policy))
        preferred.update({("Heavy Belt", 81), ("Heavy Belt", 82)})

        def rank(pair):
            row = self.items.get(pair, {})
            price = row.get("price_chaos") or 0
            return (pair not in preferred, -price, -pair[1], pair[0])

        pending = [pair for pair in pairs if not fresh(self.items.get(pair, {}))]
        return sorted(pending, key=rank)[:QUICK_LIMIT]

    async def run(self, client, candidates, limit, on_phase1_done):
        self.client = client
        self.upper = {(c["base_type"], c["min_ilvl"]): c["max_ilvl"]
                      for c in candidates if "max_ilvl" in c}
        pairs = list(dict.fromkeys((c["base_type"], c["min_ilvl"]) for c in candidates))
        if self.mode == "quick":
            self.phase = "quick"
            targets = self.quick_targets(pairs)[:limit]
            self.total = len(targets)
            self.report()
            await self.pipeline([deque([pair]) for pair in targets])
            return self.cache

        verified = set()
        if self.mode == "smart":
            self.phase = "radar_scan"
            self.total = len(RADAR_CATEGORIES) + VERIFY_LIMIT
            await self.pipeline([deque([(cat, 81)]) for cat in RADAR_CATEGORIES], scan=True)
            targets = radar_targets(self.discovered, self.policy, self.total - self.sent)
            # Prioritize both Heavy Belt levels when present, within the same quota.
            belts = [pair for pair in pairs if pair[0] == "Heavy Belt" and pair[1] in (81, 82)]
            targets = list(dict.fromkeys(targets[:2] + belts + targets[2:]))[:self.total - self.sent]
            checked_count = len(targets)
            targets = [pair for pair in targets if not fresh(self.items.get(pair, {}))]
            self.phase = "verify"
            self.total = self.done + len(targets)
            await self.pipeline([deque([pair]) for pair in targets])
            self.cache["radar_checked"] = checked_count
            self.save()
            if on_phase1_done:
                result = on_phase1_done()
                if inspect.isawaitable(result):
                    await result
            verified = set(targets)
            pairs = [pair for pair in pairs if pair not in verified]
            self.done = self.sent = 0
            self.current = ""

        pairs = pairs[:limit]
        self.total = len(pairs)
        if self.mode == "full":
            self.phase = "fetching"
            chains = [deque([pair]) for pair in pairs]
        else:
            self.phase = "backfill"
            chains = self.incremental_chains(pairs, verified)
        if not chains:
            self.report()
        await self.pipeline(chains)
        return self.cache


async def fetch_base_prices(league, candidates, rates, poesessid=None, progress_cb=None, cancel=None,
                            *, mode="smart", policy=None, limit=None, on_phase1_done=None):
    if mode not in MODES:
        raise ValueError("未知白底刷新模式")
    refresh = BaseRefresh(league, rates, policy, mode, cancel or asyncio.Event(), progress_cb)
    cookies = {"POESESSID": poesessid} if poesessid else {}
    async with httpx.AsyncClient(headers=HEADERS, cookies=cookies, timeout=25) as client:
        return await refresh.run(client, candidates, limit, on_phase1_done)
