"""Deterministic rule generation. No clock, filesystem or network access."""

import re
from dataclasses import dataclass
from decimal import Decimal
from math import ceil

from .models import Policy, candidates
from .profile import encode_policy
from .pickup import JEWELS, group_for, pickup_rule

KEYS = {
    "BaseType",
    "Class",
    "Rarity",
    "ItemLevel",
    "Corrupted",
    "Identified",
    "UnidentifiedItemTier",
    "StackSize",
    "HasExplicitMod",
    "Quality",
    "WaystoneTier",
    "Sockets",
    "AnyEnchantment",
    "TwiceCorrupted",
    "Mirrored",
    "HasVaalUniqueMod",
    "IsVaalUnique",
    "SetTextColor",
    "SetBackgroundColor",
    "SetBorderColor",
    "SetFontSize",
    "MinimapIcon",
    "PlayEffect",
    "DisableDropSound",
    "CustomAlertSound",
    "PlayAlertSound",
}
ORDER = "SABC"

# Scout and saved pins can retain old labels after a game rename.
FILTER_BASE_NAMES = {
    "Rune of Acrobatics": "Rune of Liberation",
    "Abyss Precursor Tablet": "Abyss Tablet",
    "Breach Precursor Tablet": "Breach Tablet",
    "Delirium Precursor Tablet": "Delirium Tablet",
    "Overseer Precursor Tablet": "Overseer Tablet",
    "Precursor Tablet": "Irradiated Tablet",
    "Ritual Precursor Tablet": "Ritual Tablet",
    "Armoured Cap": "Plumed Cap",
    "Armoured Vest": "Adorned Coat",
    "Plated Raiment": "Scholar's Raiment",
    "Steeltoe Boots": "Studded Boots",
    "Verisium Cuffs": "Kalguuran Cuffs",
    "Wyrm Quarterstaff": "Aeonic Quarterstaff",
}


def base_aliases(name):
    current = FILTER_BASE_NAMES.get(name, name)
    return {current, *(old for old, new in FILTER_BASE_NAMES.items() if new == current)}


@dataclass
class CompileResult:
    filter_text: str
    items_preview: list
    diff_summary: dict
    stats: dict
    validation_warnings: list
    selected_bases: list
    hot_linked_bases: list


def validate_filter(text):
    errors = []
    block = False
    for num, raw in enumerate(text.splitlines(), 1):
        line = raw.partition("#")[0].strip()
        if not line:
            continue
        key, *args = line.split()
        if not raw[0].isspace():
            block = line in ("Show", "Hide")
            if not block:
                errors.append(f"L{num} 未知规则头")
        elif not block or key not in KEYS:
            errors.append(f"L{num} 未知指令 {key}")
        if line.count('"') % 2 or '""' in line or re.search(r'\S"|"\S', re.sub(r'"[^"]*"', '"', line)):
            errors.append(f"L{num} 引号或间距异常")
        if key == "BaseType" and args[:1] == ["=="]:
            for name in re.findall(r'"([^"]+)"', line):
                if name in FILTER_BASE_NAMES:
                    errors.append(f"L{num} BaseType {name} -> {FILTER_BASE_NAMES[name]}")
        if key == "SetFontSize" and (
            len(args) != 1 or not args[0].isdigit() or not 1 <= int(args[0]) <= 45
        ):
            errors.append(f"L{num} 字号超出范围")
        if key.endswith("Color") and (
            len(args) not in (3, 4) or not all(x.isdecimal() and 0 <= int(x) <= 255 for x in args)
        ):
            errors.append(f"L{num} RGB/A 超出范围")
    if not text.strip():
        errors.append("空过滤器")
    return errors


def stack_size(threshold, price, maximum):
    if not price or price <= 0 or maximum < 2:
        return None
    n = ceil(Decimal(str(threshold)) / Decimal(str(price)))
    return n if 1 <= n <= maximum else None


def exact(*names):
    canonical = {FILTER_BASE_NAMES.get(name, name) for name in names}
    return "BaseType == " + " ".join(f'"{x}"' for x in sorted(canonical))


def tier_for(price, tiers):
    return next((t for t in ORDER if price >= tiers[t]), "C")


def classify(p, row):
    price, cat = row["price_chaos"], row["category"]
    unique = cat == "uniques"
    aliases = base_aliases(row["base_type"]) | {u["name"] for u in row.get("uniques", [])}
    show = [p.pins.show[a] for a in aliases if a in p.pins.show]
    if show:
        return "show", min(show, key=ORDER.index), None
    # Keep the configured pin in mode, even when value wins the visibility decision.
    mode = "hide" if aliases.intersection(p.pins.hide) else "auto"
    rule = pickup_rule(p, cat, row["base_type"])
    hidden = mode == "hide" or rule == "hide"
    if price and price >= p.min_chaos:
        return mode, tier_for(price, p.thresholds()), None
    maximum = row.get("max_stack_size", 1)
    stackable = not unique and p.stack_scaling.enabled
    if hidden:
        n = stack_size(p.min_chaos, price, maximum) if stackable else None
        return mode, "C" if n else None, n
    if not price or price < 0 or any((u.get("price_chaos") or 0) <= 0 for u in row.get("uniques", [])):
        return "protected", "?", None
    # Lower category thresholds can show additional drops, never veto the global floor.
    limit = min(p.min_chaos, p.category_overrides.get(cat, p.min_chaos))
    if rule == "show" or price >= limit:
        return "auto", tier_for(price, p.thresholds()), None
    manual = rule if isinstance(rule, int) and rule <= maximum else None
    if stackable:
        threshold = min(p.min_chaos, p.stack_scaling.min_stack_total_chaos or limit)
        n = stack_size(threshold, price, maximum)
        if n:
            return "auto", "C", min(n, manual or n)
    if manual:
        return "auto", "C", manual
    return "auto", None, None


def market_rows(market, p):
    known = set()
    for item in market.get("currencies", []):
        known.update(base_aliases(item["base_type"]))
        yield dict(item, is_multi_base=False, pickup_group=group_for(item["category"], item["base_type"]))
    # Merge legacy and current bases before pricing so the first matching
    # filter rule cannot hide a more valuable unique on the same base.
    groups = {}
    for raw, group in market.get("unique_bases", {}).items():
        base = FILTER_BASE_NAMES.get(raw, raw)
        groups.setdefault(base, []).extend(group["uniques"])
    for base, members in groups.items():
        prices = [u["price_chaos"] for u in members if u.get("price_chaos")]
        known.update(base_aliases(base))
        winner = max(members, key=lambda u: u.get("price_chaos") or 0)
        known.update([base, *(u["name"] for u in members)])
        yield {
            **winner,
            "uniques": members,
            "max_price_chaos": max(prices, default=None),
            "min_price_chaos": min(prices, default=None),
            "is_multi_base": len(members) > 1,
            "base_type": base,
            "category": "uniques",
            "price_chaos": winner.get("price_chaos"),
        }
    for name in sorted((set(p.pins.show) | set(p.pins.hide)) - known):
        yield {
            "base_type": name,
            "name": name,
            "category": "pins",
            "price_chaos": None,
            "is_multi_base": False,
        }


def decision_map(market, p):
    return {(x["category"], x["base_type"]): classify(p, x)[1:] for x in market_rows(market, p)}


def diff(rows, previous):
    out = {
        "newly_shown": [],
        "upgraded": [],
        "newly_hidden": [],
        "downgraded": [],
        "protected": [],
        "has_previous": previous is not None,
    }
    for r in rows:
        key = (r["category"], r["base_type"])
        tier, stack = r["tier"], r["stack"]
        name = r["base_type"]
        if tier == "?" or r["is_multi_base"] and tier:
            out["protected"].append(name)
        if previous is None or tier == "?":
            continue
        old, n = previous.get(key, (None, None))
        if old == "?":
            old = "C"
        if bool(old) != bool(tier):
            out["newly_shown" if tier else "newly_hidden"].append(name)
        elif tier and (tier, stack) != (old, n):
            better = (ORDER.index(tier), stack or 1) < (ORDER.index(old), n or 1)
            out["upgraded" if better else "downgraded"].append(name)
    if previous:
        out["protected"].extend(
            sorted(k[1] for k in previous.keys() - {(r["category"], r["base_type"]) for r in rows})
        )
    return out


class Builder:
    def __init__(self, bundle, p, cache=None):
        self.b, self.p, self.blocks = bundle, p, []
        self.selected = []
        self.base_notes = {(c["base_type"], c["min_ilvl"]): c["note"] for c in candidates(bundle, p, cache)}

    def style(self, cat, tier, name=""):
        if tier == "?":
            return self.b["themes"][self.b["safety"]["theme"]]
        table = self.b["tier_themes"]
        style = self.b["themes"][table.get(cat, table["currency"])[tier]].copy()
        # Keep original sizes in the source theme table only.
        style["actions"] = ["SetFontSize 45" if a == "SetFontSize 70" else a for a in style["actions"]]
        if cat == "bases" and tier in ("B", "C"):
            style["actions"] = ["SetTextColor 215 230 240", "SetBackgroundColor 25 32 40 220",
                                "SetBorderColor 120 174 210", "SetFontSize 38", "DisableDropSound"]
            if tier == "B":
                style["actions"].extend(["MinimapIcon 2 Blue Circle", "PlayEffect Blue Temp"])
        if name in self.b["named_sounds"]:
            style["sound"] = self.b["named_sounds"][name]
            style["builtin"] = self.b["themes"][self.b["individual"][name]]["builtin"]
        elif cat == "uncutgems":
            key = "3494" if "Support" in name else "3571" if "Spirit" in name else "3525"
            style["sound"] = self.b["themes"][key]["sound"]
        elif cat not in table or cat in ("currency", "vaal", "expedition"):
            # Never call out "Mirror"/"Divine" for an unrelated or future item.
            style["sound"] = None
        return style

    def add(self, header, conditions, style=None, audible=True):
        actions = []
        if style:
            actions = style["actions"].copy()
            if audible:
                if self.p.sound_mode == "custom_mp3" and style["sound"]:
                    cmd = f'CustomAlertSound "{style["sound"]}"'
                else:
                    cmd = f"PlayAlertSound {style['builtin']}"
                actions.append(f"{cmd} {self.p.sound_volume}")
        else:
            actions = ["DisableDropSound"]
        self.blocks.append("\n    ".join([header, *conditions, *actions]))

    def inherit(self, rule):
        theme = self.b["themes"][rule["theme"]]
        self.add(theme["header"], rule["conditions"], theme, rule["audible"])

    def priced(self, market):
        preview = []
        for row in market_rows(market, self.p):
            mode, tier, n = classify(self.p, row)
            cat = "multi" if row["is_multi_base"] else row["category"]
            style = self.style(cat, tier, row["name"]) if tier else None
            hide_requested = mode == "hide" or (
                mode == "auto" and pickup_rule(self.p, row["category"], row["base_type"]) == "hide"
            )
            preview.append(dict(row, tier=tier, stack=n, mode=mode, visible=bool(tier), style=style,
                                value_override=hide_requested and bool(tier)))

        def emit(r, hide=False):
            base, tier = r["base_type"], r["tier"]
            cond = [exact(base)]
            if r["category"] == "uniques":
                cond.append("Rarity Unique")
            if r["stack"] and not hide:
                cond.append(f"StackSize >= {r['stack']}")
            price = r["price_chaos"]
            label = ("同底最高 " if r["is_multi_base"] else "") + FILTER_BASE_NAMES.get(r["name"], r["name"])
            label += f" {price:.6g}C" if price else " 未定价"
            if hide:
                self.add("Hide # " + label, cond)
            else:
                self.add(f"Show # {tier} {label}", cond, r["style"])

        for r in preview:
            if r["mode"] in ("show", "hide"):
                emit(r, not r["visible"])
                if r["stack"]:
                    emit(r, True)
        for name in self.p.bases.pin_hide:
            self.add("Hide # 白底必藏", [exact(name), "Rarity Normal"])
        for name in dict.fromkeys(self.p.bases.pin_show):
            self.selected.append(
                {
                    "base_type": name,
                    "min_ilvl": 1,
                    "price_chaos": None,
                    "source": "pin",
                    "hot_linked": False,
                    "note": self.base_notes.get((name, 1), ""),
                }
            )
            self.add("Show # 白底必显", [exact(name), "Rarity Normal"], self.style("bases", "A"))
        for unique in (False, True):
            if unique:
                for rule in self.b["unique_protection"]:
                    self.inherit(rule)
            group = [
                r
                for r in preview
                if (r["category"] == "uniques") == unique and r["mode"] in ("auto", "protected")
            ]
            for t in ORDER + "?":
                for r in group:
                    if r["tier"] == t and not r["stack"]:
                        emit(r)
            for r in group:
                if r["stack"]:
                    emit(r)
            for r in group:
                if not r["visible"] or r["stack"]:
                    emit(r, True)
        return preview

    def jewel_rules(self):
        # Leave identified rolls and unique jewels to their existing rules.
        if self.p.jewels.protect_corrupted:
            self.add("Show # 腐化珠宝保护", ['Class "Jewels"', exact(*JEWELS),
                     "Identified False", "Rarity Magic Rare", "Corrupted True"],
                     self.style("Rare", "B"), False)
        for rarity in ("magic", "rare"):
            selected = self.p.jewels.selected(rarity)
            for visible in (True, False):
                names = [n for n in JEWELS if (n in selected) == visible]
                if not names:
                    continue
                conditions = ['Class "Jewels"', exact(*names), "Identified False",
                              "Rarity " + rarity.title()]
                if self.p.jewels.protect_corrupted:
                    conditions.append("Corrupted False")
                style = self.style(rarity.title(), "B") if visible else None
                self.add(("Show" if visible else "Hide") + " # 未鉴定珠宝", conditions, style, False)

    def gear(self, cache):
        p, b, j = self.p, self.p.bases, self.p.jewelry_gamble
        limit = p.category_overrides.get("bases", b.min_chaos)
        active = self.base_notes
        ranked = sorted(
            cache.get("items", []),
            key=lambda x: (-x["min_ilvl"], -(x["price_chaos"] or 0), x["base_type"]),
        )
        selected = self.selected
        linked = []
        # Exceptional sockets and quality have dedicated protection before ordinary prices.
        if p.static_sections.get("exceptional", True):
            for rule in self.b["static_sections"].get("exceptional", []):
                self.inherit(rule)
        for row in ranked:
            name, level, price = row["base_type"], row["min_ilvl"], row["price_chaos"]
            if row.get("pruned_from") or not price or price <= 0 or (name, level) not in active:
                continue
            cond = [exact(name), f"ItemLevel >= {level}", "Corrupted False"]
            quote = {"base_type": name, "min_ilvl": level, "price_chaos": price}
            upper = row.get("max_ilvl")
            if upper:
                quote["max_ilvl"] = upper
                if level == upper:
                    cond[1] = f"ItemLevel = {level}"
                elif upper < 100:
                    cond.insert(2, f"ItemLevel <= {upper}")
                cond.append("Quality <= 20")
            reliable = row.get("confidence", "high") == "high"
            hot = reliable and b.auto_link_hot_bases and price >= b.hot_base_min_chaos
            if b.enabled and price >= limit and name not in b.pin_show and name not in b.pin_hide:
                tier = tier_for(price, p.thresholds()) if reliable else "C"
                selected.append(dict(**quote, source="price", hot_linked=hot, note=active[name, level]))
                self.add(
                    f"Show # 白底 {price:.6g}C",
                    [*cond, "Rarity Normal"],
                    self.style("bases", tier), audible=tier in ("S", "A"),
                )
            if hot:
                linked.append(quote)
                self.pair("热门白底联动", cond, b.hot_base_magic_tier, b.hot_base_rare_tier)
        if j.enabled:
            for pool in (j.rings, j.amulets):
                if pool:
                    self.pair(
                        "饰品博弈",
                        [exact(*pool), f"ItemLevel >= {j.min_ilvl}", "Corrupted False"],
                        j.magic_min_tier,
                        j.rare_min_tier,
                    )
        for section, rules in self.b["static_sections"].items():
            if section != "exceptional" and p.static_sections.get(section, True):
                if section == "jewels":
                    self.jewel_rules()
                for rule in rules:
                    # Legacy jewelry fallback would re-enable deselected bases and lower ilvls.
                    header = self.b["themes"][rule["theme"]]["header"]
                    if j.enabled and section == "gear_tiers" and "饰品" in header:
                        continue
                    self.inherit(rule)
        self.inherit(self.b["safety"])
        hot_names = {x["base_type"] for x in linked}
        for item in selected:
            if item["source"] == "pin":
                item["hot_linked"] = item["base_type"] in hot_names
        return selected, linked

    def pair(self, label, cond, magic, rare):
        for rarity, rank in (("Magic", magic), ("Rare", rare)):
            self.add(
                f"Show # {label} {rarity}",
                [*cond, f"Rarity {rarity}", "Identified False", f"UnidentifiedItemTier >= {rank}"],
                self.style(rarity, "A"),
            )


def compile_filter(template_bundle, policy: Policy, market_snapshot, base_snapshot, previous=None):
    for data in (market_snapshot, base_snapshot, previous):
        if data and data.get("league", policy.league) != policy.league:
            raise ValueError("缓存赛季不匹配")
    builder = Builder(template_bundle, policy, base_snapshot)
    rows = builder.priced(market_snapshot)
    bases, hot = builder.gear(base_snapshot)
    text = f"# DropSense | {policy.league}\n{encode_policy(policy)}\n" + "\n\n".join(builder.blocks) + "\n"
    errors = validate_filter(text)
    stats = {
        "blocks": len(builder.blocks),
        "lines": len(text.splitlines()),
        "market_rows": len(rows),
        "shown": sum(r["visible"] for r in rows),
        "hidden": sum(not r["visible"] for r in rows),
        "stacks": sum(bool(r["stack"]) for r in rows),
        "bases": len(bases),
        "hot": len(hot),
        "unpriced": sum(r["mode"] == "protected" for r in rows),
        "multi": sum(r["is_multi_base"] for r in rows),
        "syntax_errors": len(errors),
    }
    baseline = decision_map(previous, policy) if previous else None
    return CompileResult(text, rows, diff(rows, baseline), stats, errors, bases, hot)
