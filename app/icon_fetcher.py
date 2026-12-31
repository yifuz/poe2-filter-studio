"""Fetch official normal base & jewelry item icons from PoE2DB."""

import concurrent.futures
import json
import re
from pathlib import Path

import httpx

from .market_fetcher import HEADERS
from .storage import BUNDLE_ROOT, ROOT, read, save

ICONS = ROOT / "data/base_icons.json"
BUNDLE_ICONS = BUNDLE_ROOT / "data/base_icons.json"

POE2DB_CATEGORIES = (
    "Rings",
    "Amulets",
    "Belts",
    "Charms",
    "Body_Armours",
    "Boots",
    "Gloves",
    "Helmets",
    "Shields",
    "Bucklers",
    "Foci",
    "Quivers",
    "Bows",
    "Crossbows",
    "Wands",
    "Sceptres",
    "Staves",
    "Quarterstaves",
    "One_Hand_Maces",
    "Two_Hand_Maces",
    "One_Hand_Swords",
    "Two_Hand_Swords",
    "One_Hand_Axes",
    "Two_Hand_Axes",
    "Daggers",
    "Claws",
    "Spears",
    "Flails",
    "Talismans",
    "Traps",
)

ICON_PATTERN = re.compile(
    r'src="(https://cdn\.poe2db\.tw/image/Art/2DItems/[^"]+\.webp)"[^>]*></a></div>'
    r'<div[^>]*><a class="whiteitem[^"]*"[^>]*>([^<]+)</a>',
    re.S,
)


def fetch_category(client, category):
    url = f"https://poe2db.tw/us/{category}"
    r = client.get(url)
    if r.status_code != 200:
        return {}
    found = {}
    for icon_url, name in ICON_PATTERN.findall(r.text):
        name = name.strip()
        if name and name not in found:
            found[name] = icon_url
    return found


def build_base_icons():
    icons = {}
    with httpx.Client(headers=HEADERS, timeout=25, follow_redirects=True) as client:
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            futures = {pool.submit(fetch_category, client, cat): cat for cat in POE2DB_CATEGORIES}
            for fut in concurrent.futures.as_completed(futures):
                try:
                    icons.update(fut.result())
                except httpx.HTTPError:
                    pass
    return dict(sorted(icons.items()))


def load_base_icons():
    return read(ICONS) or read(BUNDLE_ICONS, {})


if __name__ == "__main__":
    data = build_base_icons()
    save(ICONS, data)
    tpl = read(ROOT / "data/template_bundle.json", {})
    jewelry = set(tpl.get("jewelry", {}).get("rings", [])) | set(
        tpl.get("jewelry", {}).get("amulets", [])
    )
    bases = {c["base_type"] for items in tpl.get("base_candidates", {}).values() for c in items}
    missing_j = sorted(jewelry - data.keys())
    missing_b = sorted(bases - data.keys())
    print(
        json.dumps(
            {
                "total_icons": len(data),
                "jewelry_covered": f"{len(jewelry) - len(missing_j)}/{len(jewelry)}",
                "bases_covered": f"{len(bases) - len(missing_b)}/{len(bases)}",
                "missing_jewelry": missing_j,
                "missing_bases": missing_b[:20],
            },
            ensure_ascii=False,
        )
    )
