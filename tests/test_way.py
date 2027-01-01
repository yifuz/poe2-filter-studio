import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx

from app import storage, way
from app.filter_compiler import compile_filter
from app.market_fetcher import QUOTE_METHOD
from app.models import Policy, candidates
from app.storage import TEMPLATE, cache_path, read, save, snapshot

LEAGUE = Policy().league
MARKET = {"rates": {"exalted": 0.05}}


def page(league=LEAGUE, kind="normal"):
    today = datetime.now(UTC).date().isoformat()
    ordinary = dict(sockets=0, maxQuality=20, p10Ex=40, p25Ex=60, medianEx=100,
                    priceListings=12, priceFrom=today, latestDay=today)
    premium = dict(ordinary, sockets=2, p10Ex=500, p25Ex=800, medianEx=1000)
    bands = {key: {"variants": [premium, ordinary]} for key in way.BANDS}
    bands["82"] = {"variants": [dict(ordinary, p10Ex=1)]}
    bands["80"] = {"variants": [premium]}
    item = dict(nameEn="Heavy Belt", cls="belts", baseKind=kind, bands=bands)
    data = dict(league=league, asOfDay=today, items=[item, dict(item, nameEn="Unrecognized")])
    raw = json.dumps(data, separators=(",", ":"))
    return "".join("<script>self.__next_f.push(" + json.dumps([1, part]) + ")</script>"
                   for part in [raw[:47], raw[47:]])


class WayPrices(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(storage, "CACHE", Path(folder)))
        self.path = cache_path("way", LEAGUE)
        self.data = way.parse_page(page(), LEAGUE, {"Heavy Belt"})
        save(self.path, self.data)

    def test_page_and_league_guard(self):
        self.assertEqual(len(self.data["items"]), 5)
        for html in ("not a table", page("Standard"), page(kind="exceptional")):
            with self.assertRaises(ValueError):
                way.parse_page(html, LEAGUE, {"Heavy Belt"})

    def test_independent_bands_and_floors(self):
        policy = Policy(min_chaos=8, bases={"min_chaos": 1, "hot_base_min_chaos": 2,
                        "custom_candidates": [{"base_type": "Heavy Belt", "min_ilvl": 78}]})
        cache = way.base_snapshot(policy, MARKET)
        result = compile_filter(read(TEMPLATE), policy, MARKET, cache)
        self.assertEqual([x["min_ilvl"] for x in result.selected_bases], [83, 81, 78])
        self.assertEqual([x["min_ilvl"] for x in result.hot_linked_bases], [83, 81, 78])
        self.assertIn("ItemLevel >= 78\n    ItemLevel <= 79", result.filter_text)
        self.assertIn("ItemLevel = 81\n    Corrupted False", result.filter_text)
        self.assertIn("ItemLevel >= 83\n    Corrupted False", result.filter_text)
        self.assertFalse(result.validation_warnings)

    def test_percentiles_and_confidence(self):
        for option, expected in (("p10", 2), ("p25", 3), ("p50", 5)):
            policy = Policy(bases={"percentile": option})
            row = way.base_snapshot(policy, MARKET)["items"][0]
            self.assertEqual(row["price_chaos"], expected)
        for days, count, expected in [(0, 10, "high"), (1, 5, "medium"), (2, 12, "medium"),
                                      (7, 3, "low"), (8, 20, "very_low"), (0, 2, "very_low"),
                                      (14, 1, "very_low"), (15, 10, "invalid"), (0, 0, "invalid"),
                                      (-1, 20, "invalid")]:
            self.assertEqual(way.confidence(days, count), expected)
        for row in self.data["items"]:
            row["count"] = 4
        save(self.path, self.data)
        policy = Policy(min_chaos=0.01, bases={"percentile": "p50", "min_chaos": 1, "hot_base_min_chaos": 1})
        result = compile_filter(read(TEMPLATE), policy, MARKET, way.base_snapshot(policy, MARKET))
        self.assertEqual(result.selected_bases[0]["price_chaos"], 1.6)
        self.assertFalse(result.hot_linked_bases)
        block = next(b for b in result.filter_text.split("\n\n") if "Show # 白底 1.6C" in b)
        self.assertNotIn("Red", block)
        self.assertNotIn("AlertSound", block)

    def test_latest_activity_and_sampling_span(self):
        policy = Policy(bases={"percentile": "p50"})
        today = datetime.now(UTC).date()
        for start, latest, expected, price in [
            (2, 1, "high", 5), (4, 1, "medium", 2), (8, 1, "low", 1.6),
            (13, 1, "very_low", 1), (15, 15, "invalid", None),
            (0, 1, "invalid", None), (0, -1, "invalid", None),
        ]:
            with self.subTest(start=start, latest=latest):
                self.data["items"][0].update(price_from=(today - timedelta(days=start)).isoformat(),
                                             latest=(today - timedelta(days=latest)).isoformat())
                save(self.path, self.data)
                row = way.base_snapshot(policy, MARKET)["items"][0]
                self.assertEqual((row["confidence"], row["price_chaos"]), (expected, price))
        self.assertEqual(way.quote_grade({}, today), "invalid")

    def test_one_listing_cannot_link_or_trigger_highlight(self):
        for row in self.data["items"]:
            row.update(count=1, p10=1000, p25=2000, p50=3000)
        save(self.path, self.data)
        policy = Policy(bases={"percentile": "p50", "hot_base_min_chaos": 5})
        cache = way.base_snapshot(policy, MARKET)
        result = compile_filter(read(TEMPLATE), policy, MARKET, cache)
        self.assertEqual(result.selected_bases[0]["price_chaos"], 25)
        self.assertFalse(result.hot_linked_bases)
        block = next(b for b in result.filter_text.split("\n\n") if "Show # 白底 25C" in b)
        for action in ("PlayEffect", "AlertSound", "MinimapIcon", "Red"):
            self.assertNotIn(action, block)

    def test_old_floor_covered_by_band_is_not_counted_twice(self):
        policy = Policy()
        cache = way.base_snapshot(policy, MARKET)
        bundle = {"base_candidates": {"78": ["Heavy Belt", "Other"]}}
        pool = candidates(bundle, policy, cache)
        pairs = {(c["base_type"], c["min_ilvl"]) for c in pool}
        self.assertIn(("Heavy Belt", 75), pairs)
        self.assertNotIn(("Heavy Belt", 78), pairs)
        self.assertIn(("Other", 78), pairs)

    def test_manual_comparison_does_not_replace_a_percentile(self):
        manual = dict(base_type="Heavy Belt", min_ilvl=81, max_ilvl=81, method=QUOTE_METHOD,
                      checked_at=way.now(), price_chaos=200)
        save(cache_path("bases", LEAGUE), {"league": LEAGUE, "items": [manual]})
        rows = way.base_snapshot(Policy(), MARKET)["items"]
        belt = next(x for x in rows if x["min_ilvl"] == 81)
        self.assertEqual(belt["comparison"]["price_chaos"], 200)
        self.assertEqual(belt["price_chaos"], 2)

    def test_no_rate_and_expiration(self):
        self.assertFalse(any(x["price_chaos"] for x in way.base_snapshot(Policy(), {})["items"]))
        self.data["fetched_at"] = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
        save(self.path, self.data)
        self.assertTrue(all(x["expired"] and not x["price_chaos"]
                            for x in way.base_snapshot(Policy(), MARKET)["items"]))

    async def test_refresh_is_anonymous_and_fails_closed(self):
        requests = []

        def handle(request):
            requests.append(request)
            self.assertEqual(request.url.host, "www.poe2way.com")
            self.assertNotIn("cookie", request.headers)
            return httpx.Response(200, text=page() if len(requests) == 1 else "bad")

        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        with patch.object(way.httpx, "AsyncClient", return_value=client):
            self.assertEqual(await way.refresh_way(LEAGUE), "cached")
            self.path.unlink()
            self.assertEqual(await way.refresh_way(LEAGUE), "updated")
            self.assertEqual(await way.refresh_way(LEAGUE, True), "cached")
            self.assertEqual(len(requests), 1)
        old = snapshot("way", LEAGUE)
        old["fetched_at"] = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        save(self.path, old)
        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        with patch.object(way.httpx, "AsyncClient", return_value=client):
            self.assertEqual(await way.refresh_way(LEAGUE, True), "unavailable")
        self.assertEqual(old, snapshot("way", LEAGUE))
