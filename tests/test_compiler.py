import unittest

from pydantic import ValidationError

from app.filter_compiler import compile_filter, stack_size, validate_filter
from app.market_fetcher import aggregate_uniques
from app.models import POLICY, SECTIONS, Policy, candidates
from app.reference_extractor import extract, names
from app.storage import ROOT, TEMPLATE, read

B = read(TEMPLATE)
SOURCE = ROOT / "_reference/source.filter"


def currency(name, price, category="currency", stack=1):
    return {
        "base_type": name,
        "name": name,
        "category": category,
        "price_chaos": price,
        "max_stack_size": stack,
    }


def uniques(*pairs):
    return aggregate_uniques(
        [{"base_type": "Utility Belt", "name": n, "price_chaos": v} for n, v in pairs]
    )


def build(items=(), groups=None, quotes=(), previous=None, **options):
    return compile_filter(
        B,
        Policy(**options),
        {"currencies": items, "unique_bases": groups or {}},
        {"items": quotes},
        previous,
    )


class FilterNameTests(unittest.TestCase):
    def test_legacy_unique_bases(self):
        renamed = {
            "Abyss Precursor Tablet": "Abyss Tablet",
            "Breach Precursor Tablet": "Breach Tablet",
            "Delirium Precursor Tablet": "Delirium Tablet",
            "Overseer Precursor Tablet": "Overseer Tablet",
            "Ritual Precursor Tablet": "Ritual Tablet",
            "Armoured Cap": "Plumed Cap",
            "Armoured Vest": "Adorned Coat",
            "Plated Raiment": "Scholar's Raiment",
            "Steeltoe Boots": "Studded Boots",
            "Verisium Cuffs": "Kalguuran Cuffs",
            "Wyrm Quarterstaff": "Aeonic Quarterstaff",
        }
        groups = aggregate_uniques([
            {"base_type": old, "name": f"Unique {i}", "price_chaos": 2}
            for i, old in enumerate(renamed)
        ])
        result = build(groups=groups)
        self.assertFalse(result.validation_warnings)
        for old, new in renamed.items():
            self.assertNotIn(f'"{old}"', result.filter_text)
            self.assertIn(f'BaseType == "{new}"', result.filter_text)
            self.assertTrue(validate_filter(f'Show\n    BaseType == "{old}"'))

    def test_tablets_share_highest_price_and_legacy_pins(self):
        groups = aggregate_uniques([
            {"base_type": "Irradiated Tablet", "name": "Mastered Domain", "price_chaos": 0.01},
            {"base_type": "Precursor Tablet", "name": "The Grand Project", "price_chaos": 100},
        ])
        result = build(groups=groups)
        self.assertEqual(result.filter_text.count('BaseType == "Irradiated Tablet"'), 1)
        self.assertNotIn('"Precursor Tablet"', result.filter_text)
        row, = result.items_preview
        self.assertEqual(row["price_chaos"], 100)
        self.assertTrue(row["visible"] and row["is_multi_base"])
        pinned = build(groups=groups, pins={"hide": ["Precursor Tablet"]})
        self.assertEqual([r["mode"] for r in pinned.items_preview], ["hide"])

    def test_renamed_rune(self):
        old, current = "Rune of Acrobatics", "Rune of Liberation"
        for name in (old, current):
            with self.subTest(name=name):
                result = build([currency(name, 1, "runes")], pins={"show": {name: "S"}})
                self.assertIn(f'BaseType == "{current}"', result.filter_text)
                self.assertNotIn(old, result.filter_text)
                self.assertEqual(result.items_preview[0]["tier"], "S")
                self.assertEqual(result.items_preview[0]["base_type"], name)
        hidden = build(pins={"hide": [old]}).filter_text
        self.assertIn(f'Hide # {current} ', hidden)
        self.assertIn(f'BaseType == "{current}"', hidden)
        self.assertNotIn(old, hidden)


class ExtractionTests(unittest.TestCase):
    @unittest.skipUnless(SOURCE.exists(), "可分发版本没有原始模板")
    def test_reproducible_extraction(self):
        self.assertEqual(B, extract(SOURCE.read_text(encoding="utf-8-sig")))

    def test_bundle(self):
        self.assertEqual((431, 114, 145), (B["source_blocks"], B["active_sounds"], len(B["sounds"])))
        self.assertEqual(set(SECTIONS), set(B["static_sections"]))
        self.assertTrue(all(B["static_sections"].values()))
        for tiers in B["tier_themes"].values():
            self.assertEqual(set(tiers), set("SABC"))
            for theme in tiers.values():
                self.assertIn(B["themes"][theme]["builtin"], range(1, 17))
        for name, voice in [
            ("Divine Orb", "神圣石"),
            ("Mirror of Kalandra", "卡兰德的魔镜"),
            ("Orb of Chance", "机会石"),
            ("Exalted Orb", "崇高石"),
            ("Chaos Orb", "混沌石"),
            ("Vaal Orb", "瓦尔宝珠"),
            ("Kalandra's Touch", "超级传奇"),
        ]:
            self.assertEqual(B["named_sounds"][name], "音效\\" + voice + ".mp3")

    def test_candidates(self):
        self.assertEqual(names('"Heavy Belt""Greatsword" "Heavy Belt"'), ["Heavy Belt", "Greatsword"])
        self.assertEqual(
            {k: len(v) for k, v in B["base_candidates"].items()}, {"1": 5, "78": 20, "81": 57, "82": 82}
        )
        self.assertIn("Utility Belt", B["base_candidates"]["1"])
        self.assertIn("Greatsword", B["base_candidates"]["78"])
        self.assertEqual(len(candidates(B, Policy())), 166)
        self.assertEqual(
            set(B["jewelry"]["preferred"]),
            set(Policy().jewelry_gamble.rings + Policy().jewelry_gamble.amulets),
        )


class PolicyTests(unittest.TestCase):
    def test_validation(self):
        for kwargs in (
            {"min_chaos": "2"},
            {"min_chaos": float("nan")},
            {"min_chaos": 0},
            {"sound_volume": 301},
            {"foo": 1},
            {"tiers": {"S": 2, "A": 2, "B": 1, "C": 0.5}},
            {"pins": {"hide": ['Evil"\nHide']}},
            {"pins": {"hide": ["A"], "show": {"A": "C"}}},
            {"static_sections": {"typo": True}},
            {"bases": {"hot_base_magic_tier": 6}},
            {"category_overrides": {"uniques": -1}},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValidationError):
                Policy(**kwargs)
        self.assertEqual(Policy().model_dump(), read(POLICY.with_name("policy.default.json")))

    def test_scale_and_overrides(self):
        self.assertEqual(Policy(min_chaos=0.1).thresholds(), {"S": 10, "A": 2, "B": 0.4, "C": 0.1})
        r = build(
            [currency("A", 3), currency("B", 2, "ritual")],
            min_chaos=2,
            category_overrides={"ritual": 3},
            auto_scale_tiers=False,
            tiers={"S": 6, "A": 3, "B": 2, "C": 1},
        )
        self.assertEqual([x["tier"] for x in r.items_preview], ["A", "B"])
        manual = build(
            [currency("A", 1)], auto_scale_tiers=False, tiers={"S": 100, "A": 20, "B": 4, "C": 2}
        )
        self.assertEqual(manual.stats["hidden"], 0)


class CompilerTests(unittest.TestCase):
    def test_stack(self):
        self.assertEqual(stack_size(0.14, 0.01, 20), 14)
        self.assertEqual(stack_size(0.5, 0.14, 10), 4)
        self.assertEqual(stack_size(0.5, 0.02, 100), 25)
        for price, maximum in ((0, 20), (0.14, 3), (None, 2)):
            self.assertIsNone(stack_size(0.5, price, maximum))
        rule = build([currency("Exalted Orb", 0.045, stack=20)],
                     currency={"overrides": {"Exalted Orb": "market"}}).filter_text
        self.assertRegex(rule, r'BaseType == "Exalted Orb"\n    StackSize >= 12')
        self.assertLess(rule.index("StackSize >= 12"), rule.index("Hide # Exalted Orb"))
        self.assertIn("崇高石.mp3", rule)
        self.assertEqual(
            build([currency("Thin", 0.1, stack=20)], stack_scaling={"enabled": False}).stats["stacks"], 0
        )

    def test_jackpot_and_protection(self):
        r = build(groups=uniques(("Cheap", 0.01), ("Mageblood", 1000)))
        self.assertEqual(r.items_preview[0]["tier"], "S")
        self.assertIn(
            '同底最高 Mageblood 1000C\n    BaseType == "Utility Belt"\n    Rarity Unique', r.filter_text
        )
        self.assertLess(r.filter_text.index("Quality >= 21"), r.filter_text.index("Mageblood"))
        self.assertEqual(build(groups=uniques(("Cheap", 0.01), ("Missing", None))).stats["unpriced"], 1)
        self.assertEqual(build(groups=uniques(("Cheap", 0.01), ("Low", 0.02))).stats["hidden"], 1)

    def test_pins(self):
        r = build(
            [currency("Chaos Orb", 1)],
            uniques(("Rich", 200)),
            pins={"show": {"Unknown": "B"}, "hide": ["Rich"]},
            bases={"pin_show": ["Heavy Belt"], "pin_hide": ["Greatsword"]},
        )
        self.assertIn("Show # S Rich", r.filter_text)
        self.assertNotIn("Hide # Rich", r.filter_text)
        self.assertIn('BaseType == "Unknown"', r.filter_text)
        self.assertIn('白底必藏\n    BaseType == "Greatsword"\n    Rarity Normal', r.filter_text)

    def test_bases(self):
        data = [
            {"base_type": "Greatsword", "min_ilvl": i, "price_chaos": v} for i, v in ((78, 7), (82, 14))
        ]
        r = build(quotes=data)
        self.assertEqual((r.stats["bases"], r.stats["hot"]), (2, 1))
        self.assertLess(r.filter_text.index("白底 14"), r.filter_text.index("白底 7"))
        for rarity in ("Magic", "Rare"):
            self.assertIn(
                f'热门白底联动 {rarity}\n    BaseType == "Greatsword"\n    ItemLevel >= 82\n    Corrupted False\n    Rarity {rarity}\n    Identified False\n    UnidentifiedItemTier >= 4',
                r.filter_text,
            )
        self.assertIn("热门白底联动", build(quotes=data, bases={"enabled": False}).filter_text)

    def test_jewelry(self):
        r = build(
            jewelry_gamble={"rings": ["Gold Ring"], "amulets": [], "min_ilvl": 82, "magic_min_tier": 2}
        )
        pool = [b for b in r.filter_text.split("\n\n") if "饰品博弈" in b]
        self.assertEqual(len(pool), 2)
        self.assertIn('BaseType == "Gold Ring"\n    ItemLevel >= 82', pool[0])
        self.assertIn("UnidentifiedItemTier >= 2", pool[0])
        self.assertIn("UnidentifiedItemTier >= 4", pool[1])
        self.assertNotIn("黄装 - 饰品", r.filter_text)
        self.assertNotIn("饰品博弈", build(jewelry_gamble={"enabled": False}).filter_text)

    def test_safety_and_sound(self):
        rows = [
            currency("Chaos Orb", 0.02),
            currency("Perfect Chaos Orb", 123),
            currency("New Orb", None),
        ]
        options = {"currency": {"overrides": {"Chaos Orb": "market"}}}
        r = build(rows, **options)
        self.assertEqual(build(rows, **options), r)
        self.assertIn('BaseType == "Perfect Chaos Orb"', r.filter_text)
        self.assertIn('Hide # Chaos Orb 0.02C\n    BaseType == "Chaos Orb"', r.filter_text)
        self.assertIn("Show # ? New Orb", r.filter_text)
        for block in r.filter_text.split("\n\n"):
            if block.startswith("Hide") and (
                'Class "Stackable Currency"' in block or 'Class "Currency"' in block
            ):
                self.assertIn("BaseType == ", block)
        last = r.filter_text.split("\n\n")[-1]
        self.assertTrue(last.startswith("Show # 全局设置 - 剩余未匹配物品"))
        self.assertIn(r"音效\过滤该更新了.mp3", last)
        built = build(rows, sound_mode="builtin", sound_volume=117, static_sections={"maps": False})
        self.assertNotIn("CustomAlertSound", built.filter_text)
        self.assertNotIn("WaystoneTier", built.filter_text)
        self.assertRegex(built.filter_text, r"PlayAlertSound \d+ 117")
        self.assertFalse(built.validation_warnings)

    def test_diff(self):
        old = {"currencies": [currency(k, v) for k, v in zip("ABCDE", (0.1, 1, 20, 2, 3))]}
        r = build([currency(k, v) for k, v in zip("ABCD", (0.5, 2, 1, 0.01))], previous=old)
        for k, v in zip(("newly_shown", "upgraded", "downgraded", "newly_hidden", "protected"), "ABCDE"):
            self.assertEqual(r.diff_summary[k], [v])

    def test_syntax(self):
        self.assertEqual(validate_filter(build().filter_text), [])
        self.assertEqual(validate_filter('Show\n    BaseType == "A" "B"'), [])
        for x in (
            'BaseType "A""B"',
            'BaseType "A',
            "SetBorderColor 0 256 0",
            "Foo True",
            "SetFontSize 70",
        ):
            self.assertTrue(validate_filter("Show\n    " + x))
        self.assertTrue(validate_filter("Showish # broken"))
