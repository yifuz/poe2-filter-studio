import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from starlette.testclient import TestClient

from app import profile, server, service, storage
from app.filter_compiler import classify, compile_filter
from app.models import Policy


def outcome(name, price=0.01, category="currency", **options):
    return classify(Policy(**options), dict(base_type=name, category=category, price_chaos=price,
                                           max_stack_size=20))


class StrategyTests(unittest.TestCase):
    def test_currency_thresholds_and_priority(self):
        for preset in ("loose", "balanced", "strict"):
            self.assertEqual(outcome("Exalted Orb", currency={"preset": preset})[1:], ("C", None))
        self.assertEqual(outcome("Regal Orb")[1:], ("C", None))
        self.assertIsNone(outcome("Regal Orb", currency={"preset": "strict"})[1])
        self.assertEqual(outcome("Regal Orb", 0.26, currency={"preset": "strict"})[2], 2)
        self.assertEqual(outcome("Regal Orb", currency={"preset": "loose"})[1:], ("C", None))
        self.assertEqual(outcome("Regal Orb", currency={"overrides": {"Regal Orb": 7}})[2], 7)
        self.assertEqual(outcome("Chaos Orb", 5, currency={"overrides": {"Chaos Orb": "hide"}})[1], "B")
        self.assertEqual(outcome("Chaos Orb", pins={"hide": ["Chaos Orb"]})[0], "hide")
        self.assertEqual(outcome("Divine Orb", 900)[1], "S")

    def test_reference_tiers(self):
        from app.pickup import CURRENCY, MATERIAL
        for preset, currency_count, material_count in (
            ("loose", 38, 471), ("balanced", 31, 443), ("strict", 27, 355)
        ):
            self.assertEqual(list(CURRENCY[preset].values()).count("show"), currency_count)
            self.assertEqual(list(MATERIAL[preset].values()).count("show"), material_count)
        self.assertEqual(outcome("Future Orb")[1], None)
        self.assertEqual(outcome("Future Orb", 2)[1], "B")

    def test_materials(self):
        for name, cat in (("Verisium", "verisium"), ("Breach Splinter", "fragments"),
                          ("Simulacrum Splinter", "fragments")):
            self.assertEqual(outcome(name, category=cat)[1:], ("C", None))
            if cat == "fragments":
                self.assertEqual(outcome(name, category=cat, materials={"preset": "strict"})[1:], ("C", None))
        item = dict(base_type="Verisium", price_chaos=0.001, category="verisium", max_stack_size=1000)
        self.assertEqual(classify(Policy(materials={"preset": "strict"}), item)[2], 30)
        cfg = {"groups": {"expedition": "hide"}, "overrides": {"Verisium": 4}}
        self.assertEqual(outcome("Verisium", category="verisium", materials=cfg)[2], 4)
        self.assertEqual(outcome("Liquid Verisium", 8, "verisium", materials=cfg)[1], "B")
        self.assertIsNone(outcome("Liquid Verisium", 0.01, "verisium", materials=cfg)[1])

    def test_global_value_beats_both_hide_controls(self):
        for opts in ({"pins": {"hide": ["Divine Orb"]}},
                     {"currency": {"overrides": {"Divine Orb": "hide"}}}):
            policy = Policy(min_chaos=0.5, category_overrides={"currency": 50}, **opts)
            for price, visible in [(16, True), (0.5, True), (0.49, False)]:
                item = dict(name="Divine Orb", base_type="Divine Orb", category="currency",
                            price_chaos=price, max_stack_size=1)
                result = compile_filter(storage.read(storage.TEMPLATE), policy, {"currencies": [item]}, {})
                row, = result.items_preview
                self.assertEqual(row["visible"], visible)
                self.assertEqual(row["value_override"], visible)
                self.assertEqual("Hide # Divine Orb" in result.filter_text, not visible)
                self.assertEqual("Show # " + str(row["tier"]) + " Divine Orb" in result.filter_text, visible)

    def test_blacklisted_stack_shows_before_hide(self):
        item = dict(name="Breach Splinter", base_type="Breach Splinter", category="fragments",
                    price_chaos=0.02, max_stack_size=300)
        for opts in ({"pins": {"hide": ["Breach Splinter"]}},
                     {"materials": {"groups": {"breach": "hide"}}}):
            policy = Policy(**opts, stack_scaling={"min_stack_total_chaos": 10})
            result = compile_filter(storage.read(storage.TEMPLATE), policy, {"currencies": [item]}, {})
            self.assertEqual(result.items_preview[0]["stack"], 25)
            self.assertLess(result.filter_text.index("StackSize >= 25"),
                            result.filter_text.index("Hide # Breach Splinter"))
            policy.stack_scaling.enabled = False
            self.assertEqual(classify(policy, item)[1:], (None, None))

    def test_jewels(self):
        def blocks(**options):
            result = compile_filter(storage.read(storage.TEMPLATE), Policy(**options), {}, {})
            self.assertFalse(result.validation_warnings)
            return [b for b in result.filter_text.split("\n\n") if "# 未鉴定珠宝" in b]
        self.assertFalse(any(r.startswith("Hide") for r in blocks()))
        rules = blocks(jewels={"preset": "strict"})
        self.assertTrue(all("Identified False" in r and "Corrupted False" in r for r in rules))
        self.assertTrue(any(r.startswith("Hide") and '"Ruby"' in r and "Rarity Magic" in r for r in rules))
        self.assertTrue(any(r.startswith("Show") and '"Ruby"' in r and "Rarity Rare" in r for r in rules))
        self.assertFalse(any(r.startswith("Hide") for r in blocks(jewels={"preset": "loose"})))
        self.assertFalse(blocks(static_sections={"jewels": False}))
        self.assertTrue(any(r.startswith("Hide") and "Rarity Rare" in r for r in blocks(jewels={"rare": []})))


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        for key, value in dict(PORTABLE=True, PROFILE=self.root/"profile.json",
                               LOCAL=self.root/"local.json", POLICY=self.root/"policy.json").items():
            self.enterContext(patch.object(profile, key, value))

    def test_portable_upgrade_excludes_secrets(self):
        policy = Policy(currency={"overrides": {"Exalted Orb": 6}}, min_chaos=2)
        storage.save(profile.POLICY, policy.model_dump())
        storage.save(profile.LOCAL, {"POESESSID": "secret", "auto_write_filter": False,
                                     "filter_filename": "mine.filter", "item_language": "en"})
        profile.remember()
        self.assertNotIn("secret", profile.PROFILE.read_text("utf8"))
        storage.save(profile.POLICY, {})
        storage.save(profile.LOCAL, {})
        profile.initialize(True, self.root, service.filename)
        self.assertEqual(storage.read(profile.POLICY), policy.model_dump())
        self.assertFalse(storage.read(profile.LOCAL)["auto_write_filter"])
        self.assertEqual(storage.read(profile.LOCAL)["filter_filename"], "mine.filter")

    def test_game_and_filter_recovery(self):
        cfg = self.root / "poe2_production_Config.ini"
        cfg.write_text("item_filter=mine.filter\nitem_filter_loaded_successfully=old.filter", "utf8")
        with patch.object(profile, "directories", return_value=[self.root/"other", self.root]):
            self.assertEqual(profile.discover(), self.root)
        policy = Policy(jewels={"magic": []}, materials={"groups": {"expedition": "show"}})
        text = compile_filter(storage.read(storage.TEMPLATE), policy, {}, {}).filter_text
        (self.root/"mine.filter").write_text(text, "utf8")
        profile.initialize(True, self.root, service.filename)
        self.assertEqual(Policy.model_validate(storage.read(profile.POLICY)), policy)
        self.assertFalse(storage.read(profile.LOCAL)["auto_write_filter"])
        with TestClient(server.app) as client:
            self.assertEqual(client.post("/api/import-filter", json={"header": text[:3000]}).json(),
                             policy.model_dump())
            for header in ["Show", "# DropSense | Old\n", "# DropSense | Old\n# DropSense-Policy-1 !!!"]:
                self.assertEqual(client.post("/api/import-filter", json={"header": header}).status_code, 400)

    def test_no_automatic_third_party_overwrite(self):
        target = self.root/"other.filter"
        target.write_text("Show", "utf8")
        storage.save(profile.LOCAL, {"custom_game_dir": str(self.root), "filter_filename": target.name})
        result = service.sync_filter_if_enabled(Policy(), root=self.root, local_path=profile.LOCAL)
        self.assertIsNone(result)
        self.assertEqual(target.read_text("utf8"), "Show")

    def test_release_redirect_and_api_fallback(self):
        with TestClient(server.app) as client, patch.object(server.httpx, "AsyncClient") as factory:
            get = factory.return_value.__aenter__.return_value.get
            page = server.RELEASE_PAGE
            get.return_value = httpx.Response(302, headers={"Location": page + "tag/v1.10.2"})
            self.assertEqual(client.get("/api/updates").json(), {"tag": "v1.10.2", "newer": True})
            self.assertEqual(get.call_count, 1)
            request = httpx.Request("GET", server.RELEASES)
            get.side_effect = [
                httpx.Response(302, headers={"Location": "https://example.org/tag/v9.0.0"}),
                httpx.Response(200, json={"tag_name": "v1.3.3"}, request=request),
                httpx.ConnectTimeout("timeout"),
                httpx.Response(403, request=request),
            ]
            self.assertEqual(client.get("/api/updates").json(), {"tag": "v1.3.3", "newer": False})
            self.assertTrue(client.get("/api/updates").json()["limited"])

    def test_versions(self):
        with TestClient(server.app) as client, patch.object(server.httpx, "AsyncClient") as factory:
            get = factory.return_value.__aenter__.return_value.get
            for tag, newer in (("v1.2.1", False), ("v1.3.3", False), ("v1.10.0", True)):
                get.return_value = httpx.Response(200, json={"tag_name": tag},
                                                   request=httpx.Request("GET", server.RELEASES))
                self.assertEqual(client.get("/api/updates").json()["newer"], newer)
            get.side_effect = httpx.ConnectError("offline")
            self.assertTrue(client.get("/api/updates").json()["offline"])
