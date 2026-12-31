"""Official Trade2 names, joined by static ID or an independently verified PoE2DB slug."""

import json
import re
import time
from collections import defaultdict

import httpx

from .market_fetcher import HEADERS
from .storage import I18N, save

DEST = I18N
CORE = {
    "Divine Orb": "神聖石",
    "Chaos Orb": "混沌石",
    "Exalted Orb": "崇高石",
    "Mirror of Kalandra": "卡蘭德的魔鏡",
    "Orb of Chance": "機會石",
    "Mageblood": "魔血",
    "Heavy Belt": "重革腰帶",
    "Utility Belt": "實用腰帶",
    "Breach Ring": "裂痕戒指",
    "Gold Ring": "金光戒指",
    "Primordial Blade": "原始大劍",
    "Greatsword": "宏偉巨劍",
    "Solar Amulet": "日耀項鍊",
    "Stellar Amulet": "恆星項鍊",
    "Atziri's Communion": "阿茲里的共融",
}


def download():
    with httpx.Client(headers=HEADERS, timeout=35) as client:

        def get(url):
            response = client.get(url)
            response.raise_for_status()
            return response

        sources = []
        for host in ("www.pathofexile.com", "pathofexile.tw"):
            for key in ("static", "items"):
                sources.append(get(f"https://{host}/api/trade2/data/{key}").json()["result"])
                time.sleep(1.5)
        page = get("https://poe2db.tw/tw/Belts").text
        script = re.search(r"https://cdn\.poe2db\.tw/js/poedb_header\.\w+\.js", page)[0]
        manifest = get(script).text
        for lang in ("us", "tw"):
            filename = re.search(rf"autocompletecb_{lang}\.\w+\.json", manifest)[0]
            sources.append(get("https://cdn.poe2db.tw/json/" + filename).json())
        # This unique-specific base is absent from Trade2 and autocomplete.
        # Require both pages to identify the identical game metadata record.
        metadata = "Metadata/Items/Weapons/TwoHandWeapons/TwoHandSwords/FourTwoHandSwordUnique3"
        for lang, label in (("us", "Primordial Blade"), ("tw", "原始大劍")):
            page = get(f"https://poe2db.tw/{lang}/Primordial_Blade").text
            if f">{metadata}</div>" not in page or f'<span class="lc">{label}</span>' not in page:
                raise ValueError("Primordial Blade metadata mismatch")
        sources.append({"Primordial Blade": "原始大劍"})
        return sources


def static_index(groups):
    result = {}
    for group in groups:
        for x in group["entries"]:
            if x["id"] == "sep":
                continue
            if result.setdefault(x["id"], x["text"]) != x["text"]:
                raise ValueError("Conflicting static ID " + x["id"])
    return result


def official_index(groups):
    result = defaultdict(set)
    for group in groups:
        for row in group["entries"]:
            for field in ("name", "type"):
                if row.get(field):
                    result[row[field]].add((group["id"], field))
    return result


def unique_pairs(groups):
    return {
        (g["id"], r["type"], r["name"])
        for g in groups
        for r in g["entries"]
        if r.get("name")
        and not r.get("disc")
        and not r["type"].startswith(("Runemastered ", "Runeforged ", "符煉", "符鍛"))
    }


def build(en_static, en_items, tw_static, tw_items, us, tw, metadata_pairs):
    left, right = static_index(en_static), static_index(tw_static)
    if left.keys() != right.keys():
        raise ValueError("Static ID sets differ. Keeping existing dictionary.")
    result = {label: right[key] for key, label in left.items()}
    # Scout still calls Rune of Liberation by its old label. The API ID is unchanged.
    if "rune-of-acrobatics" in right:
        result.setdefault("Rune of Acrobatics", right["rune-of-acrobatics"])
    en, zh = official_index(en_items), official_index(tw_items)
    labels = defaultdict(set)
    for row in tw:
        if row["label"] in zh:
            labels[row["value"]].add(row["label"])
    matches = defaultdict(set)
    for row in us:
        name = row["label"]
        for label in labels[row["value"]]:
            if name in en and en[name] & zh[label]:
                matches[name].add(label)
    for name, options in matches.items():
        if len(options) == 1:
            result.setdefault(name, next(iter(options)))

    # Confirm known accessory pairs by membership in both non-unique pools.
    # These slugs are absent from the TW index. Never infer by array position.
    for name, label in {
        "Enriched Crimson Amulet": "濃郁赤紅護身符",
        "Enriched Bloodstone Amulet": "濃郁血石護身符",
        "Ring": "戒指",
    }.items():
        if ("accessory", "type") in en[name] & zh[label]:
            result.setdefault(name, label)

    # A unique with one possible base (or vice versa) can anchor the other field.
    # Reject ambiguous references and differently sized remaining groups.
    src, dst = unique_pairs(en_items), unique_pairs(tw_items)
    for field in (2, 1):
        other = 3 - field
        proposals = defaultdict(set)
        for row in src:
            anchor = row[other]
            if anchor not in result or row[field] in result:
                continue
            siblings = {x[field] for x in src if x[0] == row[0] and x[other] == anchor}
            translated = {x[field] for x in dst if x[0] == row[0] and x[other] == result[anchor]}
            resolved = {result[n] for n in siblings if n in result}
            if len(siblings) == len(translated) == len(resolved) + 1 and resolved <= translated:
                proposals[row[field]].update(translated - resolved)
        for name, choices in proposals.items():
            if len(choices) == 1:
                result[name] = next(iter(choices))
    # Old Scout base labels. Require the same named unique in both official
    # catalogs and one unambiguous current base, excluding alternate variants.
    anchors = {
        "Armoured Cap": "Alpha's Howl",
        "Armoured Vest": "Hyrri's Ire",
        "Plated Raiment": "Vis Mortis",
        "Steeltoe Boots": "Thunderstep",
        "Verisium Cuffs": "The Prisoner's Manacles",
        "Wyrm Quarterstaff": "Collapsing Horizon",
        "Abyss Precursor Tablet": "Unforeseen Consequences",
        "Breach Precursor Tablet": "Wraeclast Besieged",
        "Delirium Precursor Tablet": "Clear Skies",
        "Overseer Precursor Tablet": "Season of the Hunt",
        "Precursor Tablet": "The Grand Project",
        "Ritual Precursor Tablet": "Freedom of Faith",
    }
    for old, anchor in anchors.items():
        versions = {base for _, base, n in src if n == anchor}
        translated = {base for _, base, n in dst if n == result.get(anchor)}
        if (
            old not in en
            and len(versions) == len(translated) == 1
            and result.get(versions.pop()) in translated
        ):
            result[old] = translated.pop()
    for name, label in metadata_pairs.items():
        result.setdefault(name, label)
    if any(result.get(k) != v for k, v in CORE.items()):
        raise ValueError("Core translation mismatch. Keeping existing dictionary.")
    return dict(sorted(result.items()))


if __name__ == "__main__":
    sources = download()
    names = build(*sources)
    save(DEST, names)
    print(
        json.dumps(
            {
                "static_ids": len(static_index(sources[0])),
                "total": len(names),
                "verified": {key: names[key] for key in CORE},
            },
            ensure_ascii=False,
        )
    )
