import asyncio
import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from starlette.testclient import TestClient

from app import base_health, i18n_fetcher, server, service, storage
from app.filter_compiler import compile_filter
from app.market_fetcher import QUOTE_METHOD, SlidingWindowLimiter, TradeBlock, now
from app.models import Policy, save_policy


class BaseRefreshAssets(unittest.TestCase):
    def test_progress_controls_and_connection_guide_are_served(self):
        with TestClient(server.app) as client:
            page = client.get("/")
            self.assertEqual(page.status_code, 200)
            for element in ("job", "bar", "progress", "cancel", "baseJob", "baseBar",
                            "baseProgress", "baseCancel", "baseSearch", "refreshBases", "percentiles", "sessionGuide", "itemLang", "jewelryPresets"):
                self.assertIn(f'id="{element}"', page.text)
            self.assertNotIn("baseMode", page.text)
            self.assertNotIn('id="locales"', page.text)
            self.assertNotIn('id="best"', page.text)
            self.assertIn('id="export">立即覆盖写入</button>', page.text)
            self.assertIn('data-item-lang="zh-TW"', page.text)
            self.assertIn('data-item-lang="en"', page.text)
            self.assertIn('href="https://www.pathofexile.com/trade2"', page.text)
            css = client.get("/static/styles.css")
            script = client.get("/static/app.js")
            labels = client.get("/static/i18n.js")
            for response in (css, script, labels):
                self.assertEqual(response.status_code, 200)
            self.assertIn("#job{position:sticky", css.text)
            self.assertIn("jobs/bases/cancel", script.text)
            self.assertIn("applyItemLang", labels.text)
            for phrase in (
                "POE2WAY",
                "官方单件查价",
                "阶段 1/2：高价热门扫雷",
                "阶段 1/2：热门底价验证",
                "阶段 2/2：自动补齐缺漏/过期底材",
                "正在启动白底查询…",
                "连接正常（免登录直连可用），可单件查价",
                "连接正常（已带 POESESSID），可单件查价",
            ):
                self.assertIn(phrase, script.text)


class TranslationTests(unittest.TestCase):
    def test_official_names(self):
        mapping = storage.read(i18n_fetcher.DEST)
        self.assertGreater(len(mapping), 3500)
        for name, label in i18n_fetcher.CORE.items():
            self.assertEqual(mapping[name], label)
        self.assertEqual(mapping["Khatal's Rejuvenation"], "卡塔爾的恢復")
        self.assertEqual(mapping["Enriched Crimson Amulet"], "濃郁赤紅護身符")
        self.assertEqual(mapping["Thunderfist"], "轟天雷")
        self.assertTrue(all(k.strip() and v.strip() for k, v in mapping.items()))

    def test_base_icons_coverage_and_csp(self):
        icons = storage.read(storage.BASE_ICONS)
        tpl = storage.read(storage.TEMPLATE)
        self.assertGreater(len(icons), 1000)
        for name in tpl["jewelry"]["rings"] + tpl["jewelry"]["amulets"]:
            self.assertTrue(icons.get(name, "").startswith("https://cdn.poe2db.tw/"), name)
        with TestClient(server.app) as client:
            res = client.get("/api/state")
            self.assertEqual(res.status_code, 200)
            self.assertIn("https://cdn.poe2db.tw", res.headers["content-security-policy"])
            self.assertIn("Breach Ring", res.json()["base_icons"])

    def test_id_join_ignores_separators_and_rejects_conflicts(self):
        rows = [{"id": "sep", "text": ""}, {"id": "abc", "text": "A"}, {"id": "sep", "text": "B"}]
        self.assertEqual(i18n_fetcher.static_index([{"entries": rows}]), {"abc": "A"})
        rows.append({"id": "abc", "text": "C"})
        with self.assertRaises(ValueError):
            i18n_fetcher.static_index([{"entries": rows}])


class Selections(unittest.TestCase):
    def compile(self, **overrides):
        policy = Policy(
            bases={
                "min_chaos": 5,
                "hot_base_min_chaos": 10,
                "pin_show": ["Utility Belt"],
                "custom_candidates": [{"base_type": "Test Base", "min_ilvl": 80, "note": "craft"}],
                **overrides,
            }
        )
        cache = {
            "items": [
                {"base_type": n, "min_ilvl": i, "price_chaos": v}
                for n, i, v in [
                    ("Greatsword", 78, 5),
                    ("Test Base", 80, 20),
                    ("Utility Belt", 1, 12),
                    ("Unknown", 81, 80),
                    ("Gold Ring", 81, None),
                ]
            ]
        }
        return compile_filter(storage.read(storage.TEMPLATE), policy, {}, cache)

    def test_exact_lists_and_rules(self):
        result = self.compile()
        self.assertEqual(result.stats["bases"], 3)
        self.assertEqual(result.stats["hot"], 2)
        self.assertEqual(
            result.selected_bases[0],
            {
                "base_type": "Utility Belt",
                "min_ilvl": 1,
                "price_chaos": None,
                "source": "pin",
                "hot_linked": True,
                "note": "",
            },
        )
        self.assertEqual(result.selected_bases[1]["note"], "craft")
        self.assertFalse(result.selected_bases[-1]["hot_linked"])
        blocks = result.filter_text.split("\n\n")
        for item in result.selected_bases:
            match = f'BaseType == "{item["base_type"]}"'
            if item["source"] == "price":
                match += f"\n    ItemLevel >= {item['min_ilvl']}"
            self.assertEqual(
                sum(b.startswith("Show # 白底") and match in b and "Rarity Normal" in b for b in blocks),
                1,
            )
        for item in result.hot_linked_bases:
            match = f'BaseType == "{item["base_type"]}"\n    ItemLevel >= {item["min_ilvl"]}'
            for rarity in ("Magic", "Rare"):
                self.assertEqual(
                    sum(b.startswith("Show # 热门白底联动 " + rarity) and match in b for b in blocks), 1
                )
        self.assertEqual(result.filter_text.count("Show # 热门白底联动"), 4)
        self.assertNotIn('BaseType == "Unknown"', result.filter_text)

    def test_independent_switches_and_exclusion(self):
        r = self.compile(enabled=False, pin_show=[])
        self.assertFalse(r.selected_bases)
        self.assertEqual(len(r.hot_linked_bases), 2)
        r = self.compile(auto_link_hot_bases=False)
        self.assertFalse(r.hot_linked_bases)
        self.assertEqual(len(r.selected_bases), 3)
        r = self.compile(pin_hide=["Test Base"])
        self.assertNotIn("Test Base", [x["base_type"] for x in r.selected_bases])
        self.assertIn('Hide # 白底必藏\n    BaseType == "Test Base"', r.filter_text)
        self.assertEqual(self.compile(min_chaos=21, pin_show=[]).selected_bases, [])
        self.assertIn("Test Base", [x["base_type"] for x in r.hot_linked_bases])


class LocalAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.local = self.root / "local_settings.json"
        self.target = self.root / server.FILENAME
        self.policy = self.root / "policy.json"
        for mod, attr, val in [
            (server, "LOCAL", self.local),
            (server, "ROOT", self.root),
            (server, "next_probe", 0),
            (server, "task", None),
            (server, "cancel", asyncio.Event()),
            (server, "job", {"status": "idle"}),
            (service, "DEFAULT_DIR", self.root / "missing"),
            (storage, "CACHE", self.root / "cache"),
            (server, "save_policy", lambda p: save_policy(p, self.policy)),
            (server, "load_policy", lambda: Policy.model_validate(storage.read(self.policy, {}))),
        ]:
            self.enterContext(patch.object(mod, attr, val))
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=server.app), base_url="http://127.0.0.1:8765"
            )
        )

    async def health(self):
        state = (await self.client.get("/api/state")).json()
        self.assertNotIn("secret-cookie", json.dumps(state))
        return state["base_pricing_health"]

    async def test_forced_and_single_refresh(self):
        pool = [dict(base_type="Heavy Belt", min_ilvl=n) for n in (81, 82)]
        calls = []

        async def capture(league, candidates, *args, mode, **kwargs):
            calls.append((mode, candidates))

        args = (Policy().league, pool, {"chaos": 1}, None)
        with patch.object(server, "trade_args", return_value=args), patch.object(
            server, "fetch_base_prices", capture
        ):
            for body in ({"mode": "single", **pool[1]}, {"mode": "full"}):
                response = await self.client.post("/api/fetch-bases", json=body)
                self.assertEqual(response.status_code, 202)
                await server.task
            bad = await self.client.post("/api/fetch-bases", json={"mode": "single", "base_type": "bad"})
            self.assertEqual(bad.status_code, 400)
        self.assertEqual(calls, [("full", [dict(pool[1], max_ilvl=82)]), ("full", pool)])

    async def test_smart_progress_mid_run_and_cancel_sync(self):
        league = Policy().league
        entered = asyncio.Event()
        release = asyncio.Event()

        async def fetch(*args, mode, progress_cb, on_phase1_done, cancel, **kwargs):
            on_phase1_done()
            progress_cb(6, 20, "New Base · i82", mode=mode,
                        phase="backfill",
                        skipped=1, eta_seconds=24, rate_wait_seconds=6)
            entered.set()
            await release.wait()
            if cancel.is_set():
                raise asyncio.CancelledError
            storage.save(storage.cache_path("bases", league), {
                "league": league, "mode": mode, "fetched_at": datetime.now(UTC).isoformat(),
                "items": [dict(base_type="New Base", min_ilvl=82, price_chaos=20, radar=True, method=QUOTE_METHOD, checked_at=now())],
            })

        self.enterContext(patch.object(server, "trade_args", return_value=(league, [], {}, None)))
        self.enterContext(patch.object(server, "fetch_base_prices", fetch))
        r = await self.client.post("/api/fetch-bases", json={"mode": "bogus"})
        self.assertEqual(r.status_code, 400)
        sync = self.enterContext(patch.object(server, "sync", return_value=None))
        for stop in (False, True):
            sync.reset_mock()
            entered.clear()
            release.clear()
            r = await self.client.post("/api/fetch-bases", json={"mode": "smart"})
            self.assertEqual(r.status_code, 202)
            self.assertTrue(r.json()["started_at"])
            await asyncio.wait_for(entered.wait(), 1)
            job = (await self.client.get("/api/jobs/bases")).json()
            self.assertEqual(job["mode"], "smart")
            self.assertTrue(job["phase1_done"])
            sync.assert_called_once()
            self.assertEqual(job["phase"], "backfill")
            self.assertEqual((job["eta_seconds"], job["rate_wait_seconds"], job["skipped"]), (24, 6, 1))
            self.assertEqual((await self.client.post("/api/fetch-bases", json={"mode": "smart"})).status_code, 409)
            if stop:
                await self.client.post("/api/jobs/bases/cancel", json={})
            release.set()
            await server.task
            self.assertEqual(server.job["status"], "cancelled" if stop else "done")
            self.assertEqual(sync.call_count, 2)
            self.assertEqual(server.job["rate_wait_seconds"], 0)
            health = await self.health()
            self.assertEqual((health["state"], health["priced_count"]), ("active", 1))

    async def test_probe_classification_one_request(self):
        client = httpx.AsyncClient
        requests = []

        def handle(r):
            requests.append(r)
            self.assertEqual(r.method, "POST")
            self.assertIn("/api/trade2/search/", r.url.path)
            query = json.loads(r.content)["query"]
            self.assertEqual(query["type"], "Heavy Belt")
            self.assertEqual(query["filters"]["req_filters"]["filters"]["ilvl"]["min"], 1)
            self.assertEqual(query["filters"]["type_filters"]["filters"]["rarity"]["option"], "normal")
            self.assertEqual(bool(r.headers.get("cookie")), bool(cookie))
            self.assertEqual(storage.read(self.local)["POESESSID"], cookie)
            return httpx.Response(code, json={"id": "q", "result": []})

        for code, cookie, status in [
            (200, "", "ok_anonymous"),
            (200, "secret-cookie", "ok_logged_in"),
            (401, "secret-cookie", "auth_invalid"),
            (403, "secret-cookie", "auth_invalid"),
            (403, "", "blocked"),
            (429, "", "rate_limited"),
            (502, "", "error"),
        ]:
            server.next_probe = 0
            self.enterContext(patch.object(base_health, "search_limiter", SlidingWindowLimiter()))
            requests.clear()
            with patch.object(
                httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handle), **kw)
            ):
                r = await self.client.post(
                    "/api/bases/test-auth", json={"save": True, "poesessid": cookie}
                )
            self.assertEqual(len(requests), 1)
            self.assertEqual(r.json()["status"], status)
            self.assertEqual(r.json(), storage.read(self.local)["base_auth_check"])
            self.assertEqual(r.json()["http_status"], code)
            self.assertNotIn("secret-cookie", r.text)
            if status in base_health.BLOCKED:
                self.assertEqual((await self.health())["state"], "auth_error")
            self.assertEqual((await self.client.post("/api/bases/test-auth", json={})).status_code, 409)

    async def test_rate_limit_syncs_only_completed_quotes(self):
        args = (Policy().league, [], {}, None)
        for verified in (0, 3):
            with patch.object(server, "job", {"verified": verified}), patch.object(
                server, "fetch_base_prices", side_effect=TradeBlock(429, "limited")
            ), patch.object(server, "sync") as sync:
                await server.run_bases(args, asyncio.Event(), mode="quick")
                self.assertEqual(server.job["error"], "rate_limited")
                self.assertEqual(sync.call_count, int(verified > 0))

    async def test_health_age_and_recovery(self):
        self.assertEqual((await self.health())["state"], "unfetched")
        cache = storage.cache_path("bases", Policy().league)
        for days, state in [(0, "active"), (1, "stale")]:
            storage.save(
                cache,
                {
                    "league": Policy().league,
                    "items": [{"base_type": "Heavy Belt", "min_ilvl": 1, "price_chaos": 2, "method": QUOTE_METHOD, "checked_at": (datetime.now(UTC) - timedelta(days=days)).isoformat()}],
                    "fetched_at": (datetime.now(UTC) - timedelta(days=days)).isoformat(),
                },
            )
            h = await self.health()
            self.assertEqual(h["state"], state)
            self.assertEqual(h["priced_count"], int(state == "active"))
        await self.client.put("/api/settings", json={"POESESSID": "secret-cookie"})
        args = (Policy().league, [], {}, "secret-cookie")
        with patch.object(server, "fetch_base_prices", side_effect=TradeBlock(403, "denied")):
            await server.run_bases(args, asyncio.Event())
        self.assertEqual((await self.health())["state"], "auth_error")
        with patch.object(
            server, "probe", return_value=base_health.check_result(200, "token", True)
        ) as probe:
            r = await self.client.post("/api/bases/test-auth", json={})
            probe.assert_awaited_once_with(Policy().league, "secret-cookie")
            self.assertEqual(r.json()["status"], "ok_logged_in")
        self.assertEqual((await self.health())["state"], "stale")

    async def configure(self, **kwargs):
        r = await self.client.put("/api/settings", json={"custom_game_dir": str(self.root), **kwargs})
        self.assertEqual(r.status_code, 200, r.text)

    async def test_write_policy_dedup_and_rotation(self):
        await self.configure(language="zh-TW")
        self.assertTrue(self.target.is_file())
        stamp = self.target.stat().st_mtime_ns
        r = await self.client.put("/api/policy", json={})
        self.assertFalse(r.json()["write"]["changed"])
        self.assertEqual(stamp, self.target.stat().st_mtime_ns)
        self.assertFalse((self.root / "backups").exists())
        for n in range(12):
            r = await self.client.put("/api/policy", json={"sound_volume": 110 + n})
            self.assertTrue(r.json()["write"]["changed"])
        backups = sorted((self.root / "backups").glob("*.filter"))
        self.assertEqual(len(backups), 10)
        self.assertIn('.mp3" 120', backups[-1].read_text("utf8"))
        self.assertIn('.mp3" 121', self.target.read_text("utf8"))
        settings = (await self.client.get("/api/settings")).json()
        self.assertEqual(settings["item_language"], "zh-TW")
        self.assertEqual(settings["language"], "zh-TW")
        await self.configure(item_language="en")
        self.assertEqual((await self.client.get("/api/settings")).json()["item_language"], "en")
        self.assertEqual((await self.client.put("/api/settings", json={"item_language": "fr"})).status_code, 400)
        self.assertEqual(settings["last_write"]["mode"], "auto")
        self.assertEqual(settings["last_write"]["size"], self.target.stat().st_size)
        self.assertFalse((await self.client.post("/api/export", json={})).json()["changed"])
        self.assertEqual(storage.read(self.local)["last_write"]["mode"], "manual")

    async def test_refresh_hooks(self):
        await self.configure()

        async def fetch(league):
            storage.save(
                storage.cache_path("market", league),
                {
                    "league": league,
                    "currencies": [
                        {
                            "name": "Chaos Orb",
                            "base_type": "Chaos Orb",
                            "price_chaos": 1,
                            "category": "currency",
                        }
                    ],
                },
            )
            return {"coverage": {}}

        with patch.object(server, "fetch_market", fetch), patch.object(server, "refresh_way", return_value="cached"):
            r = await self.client.post("/api/market/refresh", json={})
            self.assertTrue(r.json()["write"]["changed"])
        self.assertIn('BaseType == "Chaos Orb"', self.target.read_text("utf8"))

        async def bases(league, *args, **kwargs):
            storage.save(
                storage.cache_path("bases", league),
                {
                    "league": league,
                    "items": [{"base_type": "Heavy Belt", "min_ilvl": 1, "price_chaos": 12, "method": QUOTE_METHOD, "checked_at": now()}],
                    "fetched_at": datetime.now(UTC).isoformat(),
                },
            )

        with patch.object(server, "fetch_base_prices", bases):
            await server.run_bases((Policy().league, [], {}, None), asyncio.Event())
        self.assertEqual(server.job["base_pricing_health"]["state"], "active")
        self.assertIn("热门白底联动", self.target.read_text("utf8"))
        compiled = (await self.client.get("/api/compile")).json()
        self.assertEqual(compiled["selected_bases"][0]["base_type"], "Heavy Belt")
        self.assertEqual(len(compiled["hot_linked_bases"]), 1)

    async def test_settings_and_traversal(self):
        self.assertTrue((await self.client.get("/api/settings")).json()["auto_write_filter"])
        await self.configure(auto_write_filter=False)
        self.assertFalse(self.target.exists())
        await self.client.put("/api/policy", json={"min_chaos": 3})
        self.assertFalse(self.target.exists())
        for name in [
            "../bad.filter",
            r"..\bad.filter",
            "bad.filter:stream.filter",
            "NUL.filter",
            "con.filter",
            r"C:\file.filter",
            "x.txt",
            ".filter",
            "a/b.filter",
        ]:
            r = await self.client.put("/api/settings", json={"filter_filename": name})
            self.assertEqual(r.status_code, 400, name)
        await self.client.put("/api/settings", json={"auto_write_filter": True})
        self.assertTrue(self.target.exists())
        await self.client.put("/api/settings", json={"filter_filename": "我的.filter"})
        self.assertTrue((self.root / "我的.filter").exists())
        self.assertEqual((await self.client.get("/api/export")).status_code, 200)
