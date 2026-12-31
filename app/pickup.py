"""Shared preset data used by the editor and the filter compiler."""
from typing import Annotated, Literal

from pydantic import Field

from .models_base import Name, Strict
from .storage import BUNDLE_ROOT, read

Mode = Literal["loose", "balanced", "strict"]
Rule = Literal["market", "show", "hide"] | Annotated[int, Field(ge=2, le=1000)]
MATERIALS = {
    "expedition": "炸坟", "breach": "裂痕", "delirium": "谵妄", "ritual": "祭祀",
    "abyss": "深渊", "incursion": "神庙", "fragments": "碎片与门票", "vaal": "瓦尔",
    "essences": "精华", "ultimatum": "灵核", "runes": "符文", "idol": "雕像",
    "vaultkeys": "宝库钥匙",
}
SPECIAL = {
    "Breach Splinter": "breach", "Breachstone": "breach", "Breachlord Sac": "breach",
    "Simulacrum Splinter": "delirium", "Simulacrum": "delirium",
    "An Audience with the King": "ritual",
}
# Visibility floors derived from NeverSink PoE2 1.0.3a (Regular / Very Strict / Uber Plus).
# Zero uses DropSense market protection, one means a single drop, larger values are stacks.
def presets(rows):
    return {
        key: {name: {0: "market", 1: "show"}.get(values[i], values[i])
              for name, values in rows.items()}
        for i, key in enumerate(("loose", "balanced", "strict"))
    }


REFERENCE = read(BUNDLE_ROOT / "data/pickup_tiers.json")
CURRENCY = presets(REFERENCE["currency"])
MATERIAL = presets(REFERENCE["materials"])
JEWELS = ("Ruby", "Emerald", "Sapphire", "Time-Lost Ruby", "Time-Lost Emerald", "Time-Lost Sapphire")
JEWEL = {
    "loose": {"magic": JEWELS, "rare": JEWELS},
    "balanced": {"magic": JEWELS, "rare": JEWELS},
    "strict": {"magic": JEWELS[3:], "rare": JEWELS},
}


class ItemPolicy(Strict):
    preset: Mode = "balanced"
    overrides: dict[Name, Rule] = {}


class MaterialPolicy(ItemPolicy):
    groups: dict[Literal[*MATERIALS], Literal["market", "show", "hide"]] = {}


class JewelPolicy(Strict):
    preset: Mode = "balanced"
    magic: list[Literal[*JEWELS]] | None = None
    rare: list[Literal[*JEWELS]] | None = None
    protect_corrupted: bool = True

    def selected(self, rarity):
        custom = getattr(self, rarity)
        return JEWEL[self.preset][rarity] if custom is None else custom


def group_for(cat, name):
    if cat == "verisium":
        return "expedition"
    return SPECIAL.get(name, cat)


def pickup_rule(p, cat, name):
    group = group_for(cat, name)
    if group == "currency":
        config = p.currency
        preset = CURRENCY[config.preset]
    elif group in MATERIALS:
        config = p.materials
        preset = MATERIAL[config.preset]
        if group in config.groups:
            return config.overrides.get(name, config.groups[group])
    else:
        return "market"
    return config.overrides.get(name, preset.get(name, preset.get("*", "market")))
