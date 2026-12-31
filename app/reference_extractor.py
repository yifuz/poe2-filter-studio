"""Import the staged English 1.0 filter. Source offsets are versioned theme IDs."""

import json
import re

from .storage import ROOT, TEMPLATE, save

# Inclusive start, exclusive end. Only active rules in each section are inherited.
RANGES = {
    "gold_keys": (1967, 2044),
    "maps": (2044, 2366),
    "fragments": (2366, 2448),
    "tablets": (2487, 2604),
    "jewels": (2743, 3075),
    "flasks_charms": (3179, 3410),
    "gems": (3410, 3625),
    "special_mods": (3859, 3907),
    "identified_mods": (3907, 4254),
    "league_bases": (4254, 4314),
    "twice_corrupted": (4314, 4327),
    "exceptional": (4327, 4463),
    "gear_tiers": (4582, 5830),
    "salvage": (5830, 5877),
    "coins": (5877, 5889),
    "wombgifts": (5889, 5983),
    "relics": (5983, 6041),
    "quest": (6041, 6053),
    "gear_hide": (6053, 6073),
}
TIERS = {
    "currency": [1484, 1536, 1577, 1700],
    "fragments": [2366, 2378, 2390, 2402],
    "verisium": [410, 423, 436, 449],
    "incursion": [472, 485, 498, 511],
    "abyss": [533, 546, 559, 572],
    "ritual": [595, 608, 621, 634],
    "delirium": [657, 670, 683, 696],
    "breach": [719, 732, 745, 758],
    "essences": [781, 794, 807, 820],
    "idol": [843, 856, 869, 882],
    "ultimatum": [905, 918, 931, 944],
    "runes": [966, 979, 992, 1005],
    "lineagesupportgems": [3432, 3445, 3458, 3471],
    "uniques": [3749, 3762, 3775, 3827],
    "multi": [3801, 3814, 3827, 3827],
    "uncutgems": [3525, 3525, 3571, 3571],
    "vaal": [1041, 1067, 1158, 1300],
    "vaultkeys": [2366, 2378, 2436, 2436],
    "expedition": [2366, 2378, 368, 368],
    "bases": [13, 13, 164, 164],
    "Magic": [39] * 4,
    "Rare": [53] * 4,
}
ACTIONS = ("Set", "MinimapIcon", "PlayEffect", "DisableDropSound")


def names(line):
    return list(dict.fromkeys(n.strip() for n in re.findall(r'"([^"]*)"', line) if n.strip()))


def parse(text):
    blocks = {}
    for i, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        plain = line.removeprefix("#").strip()
        if plain.startswith(("Show #", "Hide #")):
            b = blocks[i] = {
                "header": plain,
                "active": not line.startswith("#"),
                "conditions": [],
                "actions": [],
                "bases": [],
                "builtin": 3,
                "sound": None,
            }
            continue
        muted = line.startswith("#") and b["active"]
        if plain.startswith("CustomAlertSound"):
            b["sound"] = names(plain)[0]
            b["muted"] = muted
        elif plain.startswith("PlayAlertSound"):
            b["builtin"] = int(plain.split()[1])
        elif not muted:
            if plain.startswith(ACTIONS):
                b["actions"].append(plain)
            else:
                if plain.startswith("BaseType"):
                    b["bases"] = names(plain)
                    plain = plain.split('"')[0].strip() + " " + " ".join(f'"{x}"' for x in b["bases"])
                b["conditions"].append(plain)
    return blocks


def extract(text):
    blocks = parse(text)
    if len(blocks) < 431 or "剩余未匹配物品" not in blocks[6084]["header"]:
        raise ValueError("参考版本发生变化，请核对分段和主题索引。")
    active = {i: b for i, b in blocks.items() if b["active"]}
    themes, sounds, named, individual = {}, {}, {}, {}
    buckets = {str(n): set() for n in (1, 78, 81, 82)}
    for i, b in blocks.items():
        themes[str(i)] = {k: b[k] for k in ("header", "actions", "sound", "builtin")}
        sound = b["sound"]
        if sound:
            sounds.setdefault(sound, b["builtin"])
            if len(b["bases"]) == 1 and (i == 1 or 206 <= i < 410 or 1041 <= i < 2003 or i == 3735):
                key = "Kalandra's Touch" if i == 3735 else b["bases"][0]
                named.setdefault(key, sound)
                individual.setdefault(key, str(i))
        if i in active and (13 <= i <= 204 or 4463 <= i <= 4530):
            level = next((c.split()[-1] for c in b["conditions"] if c.startswith("ItemLevel")), "1")
            # The two ilvl 79 blue/rare lists supplement the ilvl 78 weapon pool.
            buckets["78" if level == "79" else level].update(b["bases"])

    def section(start, end):
        rules = []
        for i, b in active.items():
            if not start <= i < end:
                continue
            cond = b["conditions"].copy()
            if 3410 <= i < 3625 or b["header"].startswith("Hide"):
                cond = [c.replace('BaseType "', 'BaseType == "') for c in cond]
                if 3410 <= i < 3625 and b["header"].startswith("Hide") and not b["bases"]:
                    gem = re.search(r'"(Uncut .* Gem)s"', cond[0])[1]
                    first = 4 if "Spirit" in gem else 1
                    last = 5 if "Support" in gem else 20
                    cond.append(
                        "BaseType == " + " ".join(f'"{gem} (Level {n})"' for n in range(first, last + 1))
                    )
            if (2743 <= i < 3075 or 3179 <= i < 3410) and not any(c.startswith("Rarity") for c in cond):
                cond.append("Rarity Normal Magic Rare")
            rules.append(
                {"theme": str(i), "conditions": cond, "audible": bool(b["sound"] and not b.get("muted"))}
            )
        return rules

    pool = set.union(*buckets.values(), set(active[5050]["bases"]))
    preferred = set(active[123]["bases"] + active[4476]["bases"] + active[4490]["bases"])
    jewelry = {
        k: sorted(x for x in pool if x.endswith(suffix))
        for k, suffix in (("rings", " Ring"), ("amulets", " Amulet"))
    }
    jewelry["preferred"] = sorted(preferred.intersection(jewelry["rings"] + jewelry["amulets"]))
    jewelry["optional"] = sorted(set(jewelry["rings"] + jewelry["amulets"]) - preferred)
    return {
        "source_blocks": len(active),
        "active_sounds": len({b["sound"] for b in active.values() if b["sound"] and not b.get("muted")}),
        "sounds": sounds,
        "named_sounds": named,
        "individual": individual,
        "themes": themes,
        "tier_themes": {k: dict(zip("SABC", map(str, ids))) for k, ids in TIERS.items()},
        "base_candidates": {k: sorted(v) for k, v in buckets.items()},
        "jewelry": jewelry,
        "static_sections": {k: section(*bounds) for k, bounds in RANGES.items()},
        "unique_protection": section(3625, 3749),
        "safety": section(6084, 6094)[0],
    }


if __name__ == "__main__":
    bundle = extract((ROOT / "_reference/source.filter").read_text(encoding="utf-8-sig"))
    for mapping in bundle["tier_themes"].values():
        assert all(t in bundle["themes"] for t in mapping.values()), mapping
    save(TEMPLATE, bundle)
    print(
        json.dumps(
            {
                "blocks": bundle["source_blocks"],
                "active_sounds": bundle["active_sounds"],
                "sounds": len(bundle["sounds"]),
                "named": len(bundle["named_sounds"]),
                "sections": {k: len(v) for k, v in bundle["static_sections"].items()},
                "candidates": {k: len(v) for k, v in bundle["base_candidates"].items()},
            }
        )
    )
