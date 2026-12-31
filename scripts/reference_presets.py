"""Rebuild pickup visibility data using a local NeverSink PoE2 checkout at 1060872."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEVELS = (1, 4, 6)


def extract(path, names):
    # Endgame only. Fail on unfamiliar predicates instead of silently dropping them.
    values = {}
    for block in re.split(r"\n(?=Show|Hide)", path.read_text("utf-8-sig")):
        lines = [line.partition("#")[0].strip() for line in block.splitlines()]
        if lines[0] not in ("Show", "Hide"):
            continue
        base = next((line for line in lines if line.startswith("BaseType")), "")
        matches = names.intersection(re.findall(r'"([^"]+)"', base))
        if not matches or any(line.startswith("AreaLevel <=") for line in lines):
            continue
        conditions = [line for line in lines[1:] if line and not line.startswith(
            ("Set", "Play", "Minimap", "Disable", "Custom", "BaseType", "Class")
        )]
        for name in matches:
            if values.get(name) in (0, 1):
                continue
            if not conditions:
                if lines[0] == "Show":
                    values[name] = 1
                else:
                    values.setdefault(name, 0)
            elif len(conditions) == 1 and lines[0] == "Show" and re.fullmatch(r"StackSize >= \d+", conditions[0]):
                threshold = int(conditions[0].split()[-1])
                values[name] = min(threshold, values.get(name, threshold))
            else:
                raise ValueError((name, conditions))
    return values


def main(source):
    market = json.loads((ROOT / "data/cache/market_conquerors_of_wraeclast.json").read_text("utf8"))
    names = {x["base_type"]: x["category"] for x in market["currencies"]
             if x["category"] not in ("uncutgems", "lineagesupportgems")}
    canonical = {"Rune of Acrobatics": "Rune of Liberation"}
    inputs = set(names) | set(canonical.values())
    levels = [extract(next(source.glob(f"* - {i}-*.filter")), inputs) for i in LEVELS]
    data = {"currency": {}, "materials": {}}
    for name, cat in sorted(names.items()):
        rules = [level.get(canonical.get(name, name)) for level in levels]
        if None in rules:
            print("Market fallback:", name)
            continue
        data["currency" if cat == "currency" else "materials"][name] = rules
    lines = json.dumps(data, sort_keys=True, indent=2)
    lines = re.sub(r"\[\s*(\d+),\s*(\d+),\s*(\d+)\s*\]", r"[\1, \2, \3]", lines)
    (ROOT / "data/pickup_tiers.json").write_text(lines + "\n", "utf8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
