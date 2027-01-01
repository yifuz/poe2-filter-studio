import asyncio
import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx

from app import market_fetcher as market
from app.filter_compiler import compile_filter
from app.models import Policy
from app.storage import TEMPLATE, cache_path, read, save, snapshot

RATES = {"chaos": 1, "exalted": 0.05, "divine": 20}
CANDIDATE = {"base_type": "Heavy Belt", "min_ilvl": 81}


def listing(currency, amount):
    return {"listing": {"price": {"currency": currency, "amount": amount}}}


class Market(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch("app.storage.CACHE", Path(folder.name)))
        for attr in ("search_limiter", "fetch_limiter"):
            self.enterContext(patch.object(market, attr, market.SlidingWindowLimiter()))

    def transport(self, handle):
        client = httpx.AsyncClient
        self.enterContext(
            patch.object(
                httpx,
                "AsyncClient",
                lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs),
            )
        )

    def test_logs(self):
        raw = {
            "PriceLogs": [
                None,
                {"Price": 3, "Time": "2026-12-30T00:00:00Z"},
                None,
                {"Price": 2, "Time": "2026-12-29T00:00:00Z"},
            ]
        }
        data = market.prices(raw, RATES)
        self.assertEqual(data["price_exalted"], 60)
        self.assertEqual(data["price_divine"], 0.15)
        self.assertEqual(data["change_24h"], 50)
        self.assertEqual(market.prices({"PriceLogs": [None], "CurrentPrice": 2}, RATES)["price_chaos"], 2)
        self.assertIsNone(market.prices({}, RATES)["price_chaos"])

    async def test_scout_pagination_and_previous(self):
        def reply(r):
            self.assertEqual(r.headers["user-agent"], "PoE2-Filter-Studio/1.0")
            path = r.url.path
            if path.endswith("ReferenceCurrencies"):
                data = [{"ApiId": name, "RelativePrice": rate * 20} for name, rate in RATES.items()]
            elif path.endswith("Categories"):
                data = {
                    "CurrencyCategories": [{"ApiId": "runes"}],
                    "UniqueCategories": [{"ApiId": "weapon"}],
                }
            else:
                self.assertEqual(r.url.params["referenceCurrency"], "chaos")
                page = int(r.url.params["page"])
                row = {
                    "Text": "Rune" + str(page),
                    "ApiId": "R",
                    "Type": "Bow",
                    "Name": "Bow" + str(page),
                    "CurrentPrice": value,
                }
                data = {"CurrentPage": page, "Total": 2, "Pages": 2, "Items": [row]}
            return httpx.Response(200, json=data)

        self.transport(reply)
        for value in (1, 2):
            result = await market.fetch_market("Test League")
        self.assertEqual(result["rates"], RATES)
        self.assertEqual(len(result["currencies"]), 2)
        self.assertTrue(result["unique_bases"]["Bow"]["is_multi_base"])
        self.assertEqual(snapshot("market", "Test League", True)["currencies"][0]["price_chaos"], 1)
        self.assertEqual(snapshot("market", "Test League")["currencies"][0]["price_chaos"], 2)

    async def test_slot_expiry_and_independent_buckets(self):
        t = 0
        search = market.SlidingWindowLimiter("30:300:1800", lambda: t)
        fetch = market.SlidingWindowLimiter(market.FETCH_RULES, lambda: t)
        for t in range(29):
            await search.acquire(asyncio.Event())
        t = 297
        self.assertEqual(search.wait_seconds(), 3.25)
        self.assertEqual(fetch.wait_seconds(), 0)
        t = 300.25
        await search.acquire(asyncio.Event())
        self.assertEqual(search.wait_seconds(), 1)

    def test_server_scopes_penalty_retry_and_restart(self):
        t = 0
        limiter = market.SlidingWindowLimiter(clock=lambda: t)
        limiter.update({
            "X-Rate-Limit-Ip": "6:10:30,15:60:30",
            "X-Rate-Limit-Ip-State": "1:10:0,14:60:0",
            "X-Rate-Limit-Account": "5:20:80",
            "X-Rate-Limit-Account-State": "3:20:80",
            "X-Rate-Limit-Client": "4:70:30",
            "X-Rate-Limit-Client-State": "3:70:0",
            "Retry-After": "90",
        })
        self.assertEqual(limiter.wait_seconds(), 90)
        t = 91
        self.assertEqual(limiter.wait_seconds(), 0)
        limiter.update({"X-Rate-Limit-Account-State": "0:20:17"})
        self.assertEqual(limiter.wait_seconds(), 17)
        limiter.update({"X-Rate-Limit-Client-State": "3:70:0"})
        self.assertEqual(limiter.wait_seconds(), 70.25)

    async def test_long_limit_stops_immediately(self):
        limiter = market.SlidingWindowLimiter(market.SEARCH_RULES)
        limiter.update({"X-Rate-Limit-Ip-State": "300:21600:3600"})
        with self.assertRaises(market.TradeBlock) as blocked:
            await asyncio.wait_for(limiter.acquire(asyncio.Event()), 0.1)
        self.assertEqual(blocked.exception.code, 429)

    def test_radar_thresholds_and_window(self):
        limiter = market.SlidingWindowLimiter(market.SEARCH_RULES, lambda: 0)
        self.assertEqual(limiter.estimate(27), 91)
        for minimum, hot, expected in [(1, 3, 10), (1, 25.5, 25), (33, 15, 33)]:
            query = market.radar_query("weapon", minimum, hot)["query"]
            self.assertEqual(query["filters"]["trade_filters"]["filters"]["price"]["min"], expected)

    def test_radar_ranks_unique_sellers_before_spam(self):
        signals = {
            ("Overpriced", 82): [("one", 1700)] * 20,
            ("Popular", 82): [("one", 25), ("two", 30)],
            ("Lower", 82): [("one", 10), ("two", 10), ("two", 500)],
        }
        result = market.radar_targets(signals, None, 22)
        self.assertEqual(result[2:], [("Popular", 82), ("Lower", 82), ("Overpriced", 82)])

    async def test_wait_countdown_can_be_cancelled_without_another_request(self):
        limiter = market.SlidingWindowLimiter(market.SEARCH_RULES)
        limiter.update({"Retry-After": "30"})
        event = asyncio.Event()
        waits = []

        def progress(*args, **kw):
            if kw["rate_wait_seconds"]:
                waits.append(kw["rate_wait_seconds"])
                event.set()

        self.transport(lambda r: self.fail("search sent during penalty"))
        with patch.object(market, "search_limiter", limiter), self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(market.fetch_base_prices(
                "Test", [CANDIDATE], RATES, progress_cb=progress, cancel=event
            ), 1)
        self.assertEqual(waits, [30])

    async def test_429_stops_and_preserves_retry_after(self):
        calls = []

        def handle(r):
            calls.append(r.method)
            return httpx.Response(429, headers={"Retry-After": "123"})

        self.transport(handle)
        with self.assertRaises(market.TradeBlock):
            await asyncio.wait_for(market.fetch_base_prices("Test", [], RATES), 1)
        self.assertEqual(calls, ["POST"])
        self.assertGreater(market.search_limiter.wait_seconds(), 122)
        self.assertEqual(market.fetch_limiter.wait_seconds(), 0)

    def test_buyout_pricing_and_currency_conversion(self):
        self.assertEqual(market.trade_query("Heavy Belt", 81)["query"]["status"]["option"], "securable")
        rates = market.trade_rates({"rates": RATES, "currencies": [
            {"api_id": "chance", "price_chaos": 0.7},
            {"api_id": "invalid", "price_chaos": None},
        ]})
        rows = []
        for seller, price in [("A", 1), ("a", 1), ("A", 1), ("B", 2), ("C", 3), ("D", 30)]:
            row = listing("chance", price)
            row["listing"]["account"] = {"name": seller}
            rows.append(row)
        result = market.estimate_listings(rows + [listing("invalid", 2), {"gone": True}], rates)
        self.assertEqual(result["price_chaos"], 1.4)
        self.assertEqual(len(result["samples"]), 4)
        self.assertEqual(result["excluded"], 1)
        self.assertNotIn("account", str(result))
        self.assertIsNone(market.listing_price([listing("invalid", 3)], rates))

    def test_quote_expiry_is_per_row(self):
        current = datetime.now(UTC)
        valid = dict(price_chaos=5, checked_at=(current-timedelta(hours=23)).isoformat(),
                     method=market.QUOTE_METHOD)
        cache = {"fetched_at": market.now(), "items": [
            valid, dict(valid, checked_at=(current-timedelta(hours=24)).isoformat()),
            dict(valid, method="legacy"), dict(valid, checked_at="invalid")]}
        self.assertEqual([row["price_chaos"] for row in market.usable_bases(cache)["items"]],
                         [5, None, None, None])
        self.assertEqual(cache["items"][1]["price_chaos"], 5)

    async def test_trade(self):
        progress = []

        def reply(r):
            self.assertEqual(r.headers["cookie"], "POESESSID=test-only")
            if r.method == "POST":
                query = json.loads(r.content)["query"]
                self.assertEqual(query["filters"]["req_filters"]["filters"]["ilvl"]["min"], 81)
                self.assertEqual(
                    query["filters"]["type_filters"]["filters"]["rarity"]["option"], "normal"
                )
                self.assertEqual(
                    query["filters"]["misc_filters"]["filters"]["corrupted"]["option"], "false"
                )
                return httpx.Response(200, json={"id": "q", "result": [str(i) for i in range(20)]})
            self.assertEqual(r.url.params["query"], "q")
            self.assertEqual(len(r.url.path.split(",")), 10)
            rows = [
                listing("chaos", 0.2),
                listing("divine", 1),
                listing("exalted", 20),
                listing("chaos", 0.1),
                listing("chaos", 3),
                listing("other", 100),
            ]
            return httpx.Response(200, json={"result": rows})

        self.transport(reply)
        result = await market.fetch_base_prices(
            "Test", [CANDIDATE], RATES, "test-only", lambda *x: progress.append(x), mode="full"
        )
        self.assertEqual(result["items"][0]["price_chaos"], 0.2)
        self.assertNotIn("test-only", str(snapshot("bases", "Test")))
        self.assertEqual([x[0] for x in progress], [0, 1])

    async def test_pipeline_overlaps_search_and_fetch(self):
        fetching = asyncio.Event()
        searched = asyncio.Event()
        calls = []

        async def handle(r):
            if r.method == "POST":
                calls.append("search")
                if len(calls) > 1:
                    await fetching.wait()
                    searched.set()
                return httpx.Response(200, json={"id": "q", "result": ["a"]})
            fetching.set()
            await searched.wait()
            return httpx.Response(200, json={"result": [listing("chaos", 3)]})

        self.transport(handle)
        pool = [CANDIDATE, dict(CANDIDATE, min_ilvl=82)]
        cache = await asyncio.wait_for(market.fetch_base_prices("Test", pool, RATES, mode="full"), 2)
        self.assertEqual(len(cache["items"]), 2)

    async def test_incremental_cascade_and_daily_cache(self):
        checked = []

        def handle(r):
            if r.method == "POST":
                q = json.loads(r.content)["query"]
                level = q["filters"]["req_filters"]["filters"]["ilvl"]["min"]
                checked.append((q["type"], level))
                ids = [] if q["type"] == "Empty" else ["a"]
                return httpx.Response(200, json={"id": q["type"], "result": ids})
            price = 0.5 if r.url.params["query"] == "Cheap" else 5
            return httpx.Response(200, json={"result": [listing("chaos", price)]})

        self.transport(handle)
        pool = [dict(base_type=name, min_ilvl=i) for name in ("Empty", "Cheap", "Good")
                for i in (1, 78, 81, 82)]
        progress = []
        cache = await market.fetch_base_prices("Test", pool, RATES, mode="incremental",
                    progress_cb=lambda *args, **kw: progress.append((args, kw)))
        self.assertEqual(progress[-1][0][:2], (12, 12))
        self.assertEqual(progress[-1][1]["skipped"], 4)
        self.assertEqual([i for n, i in checked if n == "Good"], [82, 81, 78, 1])
        for name in ("Empty", "Cheap"):
            self.assertEqual([i for n, i in checked if n == name], [82, 1])
            pruned = [r for r in cache["items"] if r["base_type"] == name and r.get("pruned_from") == 82]
            self.assertEqual(len(pruned), 2)
            self.assertIsNone(pruned[0]["price_chaos"])
        checked.clear()
        await market.fetch_base_prices("Test", pool, RATES, mode="incremental")
        self.assertFalse(checked)
        for r in cache["items"]:
            if r["min_ilvl"] == 1:
                r["checked_at"] = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
        save(cache_path("bases", "Test"), cache)
        await market.fetch_base_prices("Test", pool, RATES, mode="incremental")
        self.assertEqual(len(checked), 3)
        checked.clear()
        await market.fetch_base_prices("Test", pool, RATES, mode="full")
        self.assertEqual(len(checked), 12)

    async def test_official_comparison_limits_item_level(self):
        def handle(request):
            query = json.loads(request.content)["query"]
            self.assertEqual(query["status"]["option"], "securable")
            self.assertEqual(query["filters"]["req_filters"]["filters"]["ilvl"], {"min": 81, "max": 81})
            return httpx.Response(200, json={"id": "q", "result": []})

        self.transport(handle)
        result = await market.fetch_base_prices("Test", [dict(CANDIDATE, max_ilvl=81)], RATES, mode="full")
        self.assertEqual(result["items"][0]["max_ilvl"], 81)

    async def test_quick_refresh_prioritizes_and_resumes_without_scanning(self):
        seen = []

        def handle(r):
            if r.method == "POST":
                seen.append(json.loads(r.content)["query"]["type"])
                return httpx.Response(200, json={"id": "q", "result": ["1"]})
            return httpx.Response(200, json={"result": [listing("chaos", 3)]})

        self.transport(handle)
        pool = [dict(base_type=f"Base {i}", min_ilvl=82) for i in range(30)] + [CANDIDATE]
        save(cache_path("bases", "Test"), {"league": "Test", "items": [
            dict(pool[5], price_chaos=99),
            dict(pool[6], price_chaos=100, method=market.QUOTE_METHOD, checked_at=market.now()),
        ]})
        for count in (10, 20, 30, 30):
            await market.fetch_base_prices("Test", pool, RATES, mode="quick")
            self.assertEqual(len(seen), count)
        self.assertEqual(seen[:2], ["Heavy Belt", "Base 5"])
        self.assertNotIn("Base 6", seen)
        self.assertEqual(len(set(seen)), 30)

    async def test_smart_refresh_backfills_only_stale_and_missing(self):
        searches = []
        milestones = []
        pool = [dict(base_type="Bow", min_ilvl=i) for i in (78, 81, 82, 1)]
        pool.extend([dict(base_type="Heavy Belt", min_ilvl=1), CANDIDATE])
        stale = (datetime.now(UTC) - timedelta(days=8)).isoformat()
        save(cache_path("bases", "Test"), {"league": "Test", "items": [
            dict(pool[2], checked_at=stale, price_chaos=25),
            dict(CANDIDATE, method=market.QUOTE_METHOD, checked_at=market.now(), price_chaos=12),
        ]})

        def handle(request):
            query = json.loads(request.content)["query"]
            if "type" in query:
                searches.append((query["type"], query["filters"]["req_filters"]["filters"]["ilvl"]["min"]))
            return httpx.Response(200, json={"id": "q", "result": []})

        def checkpoint():
            milestones.append(searches.copy())
            self.assertEqual(snapshot("bases", "Test")["radar_checked"], 3)

        self.transport(handle)
        cache = await market.fetch_base_prices("Test", pool, RATES, on_phase1_done=checkpoint)
        priority = [("Heavy Belt", 1), ("Utility Belt", 1)]
        self.assertEqual(milestones, [priority])
        self.assertEqual(searches, priority + [("Bow", 82), ("Bow", 1)])
        self.assertEqual({r["min_ilvl"] for r in cache["items"] if r.get("pruned_from")}, {78, 81})
        searches.clear()
        await market.fetch_base_prices("Test", pool, RATES, on_phase1_done=checkpoint)
        self.assertEqual(searches, [])
        self.assertEqual(len(milestones), 2)

    async def test_smart_cancel_keeps_verified_and_partial_backfill(self):
        event = asyncio.Event()
        def handle(request):
            if request.method == "GET":
                return httpx.Response(200, json={"result": [listing("chaos", 20)]})
            name = json.loads(request.content)["query"].get("type")
            return httpx.Response(200, json={"id": "q", "result": ["1"] if name else []})

        self.transport(handle)
        pool = [dict(base_type="Bow", min_ilvl=i) for i in (82, 81)]
        def progress(done, total, current, **details):
            if details["phase"] == "backfill" and done == 1:
                event.set()

        with self.assertRaises(asyncio.CancelledError):
            await market.fetch_base_prices("Test", pool, RATES, cancel=event, progress_cb=progress)
        saved = snapshot("bases", "Test")["items"]
        self.assertEqual([x["base_type"] for x in saved], ["Heavy Belt", "Utility Belt", "Bow"])
        self.assertTrue(all(x["price_chaos"] == 20 for x in saved))

    async def test_radar_discovery_budget_and_compilation(self):
        queries, progress, scans = [], [], []
        old = dict(base_type="Previously Checked", min_ilvl=81, price_chaos=2)
        save(cache_path("bases", "Test"), {"league": "Test", "items": [old]})
        policy = Policy(league="Test", bases={"pin_show": ["Pin"], "custom_candidates": [
            {"base_type": "Custom", "min_ilvl": 78}]})

        def handle(r):
            if r.method == "POST":
                q = json.loads(r.content)["query"]
                filters = q["filters"]
                if "type" not in q:
                    self.assertEqual(filters["trade_filters"]["filters"]["price"], {"min": 10, "option": "chaos"})
                    cat = filters["type_filters"]["filters"]["category"]["option"]
                    level = 81 if cat.startswith("accessory.") else 82
                    self.assertEqual(filters["req_filters"]["filters"]["ilvl"]["min"], level)
                    self.assertEqual(json.loads(r.content)["sort"], {"indexed": "desc"})
                    scans.append(cat)
                    return httpx.Response(200, json={"id": cat, "result": list(map(str, range(100)))})
                self.assertNotIn("trade_filters", filters)
                queries.append((q["type"], filters["req_filters"]["filters"]["ilvl"]["min"]))
                return httpx.Response(200, json={"id": "exact", "result": ["a"]})
            if r.url.params["query"] == "exact":
                return httpx.Response(200, json={"result": [listing("chaos", 15)]})
            ids = r.url.path.split("/")[-1].split(",")
            self.assertEqual(len(ids), 10)
            rows = [dict(listing("chaos", 99), id=i, item={
                "baseType": "New Belt" if int(i) < 6 else "Other " + i,
                "ilvl": 81 if i == "1" else 85}) for i in ids]
            return httpx.Response(200, json={"result": rows})

        self.transport(handle)
        cache = await market.fetch_base_prices("Test", [], RATES, policy=policy,
                    progress_cb=lambda *args, **kw: progress.append(kw))
        self.assertEqual(scans, ["weapon", "armour", "accessory.ring", "accessory.amulet", "accessory.belt"])
        self.assertLessEqual(len(scans) + len(queries), 27)
        self.assertIn(old, cache["items"])
        self.assertEqual(cache["radar_checked"], 22)
        self.assertEqual(progress[-1]["verified"], 22)
        self.assertEqual(queries[:5], [("Heavy Belt", 1), ("Utility Belt", 1), ("Pin", 1),
                                       ("Custom", 78), ("New Belt", 82)])
        self.assertEqual({p["phase"] for p in progress}, {"radar_scan", "verify", "backfill"})
        self.assertEqual(snapshot("bases", "Test"), cache)
        compiled = compile_filter(read(TEMPLATE), policy, {}, cache)
        for group in (compiled.selected_bases, compiled.hot_linked_bases):
            self.assertTrue(any(x["base_type"] == "New Belt" and x["price_chaos"] == 15 for x in group))
        self.assertIn('BaseType == "New Belt"', compiled.filter_text)

    async def test_blocked(self):
        self.transport(lambda req: httpx.Response(403))
        with self.assertRaisesRegex(ValueError, "POESESSID"):
            await market.fetch_base_prices("Test", [CANDIDATE], RATES)

    async def test_cancel_during_retry(self):
        event = asyncio.Event()

        def reply(r):
            event.set()
            return httpx.Response(429, headers={"Retry-After": "123"})

        self.transport(reply)
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(market.fetch_base_prices("Test", [CANDIDATE], RATES, cancel=event), 2)
        self.assertFalse(snapshot("bases", "Test"))
