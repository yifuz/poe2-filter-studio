import json
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models_base import Name, Strict
from .pickup import ItemPolicy, JewelPolicy, MaterialPolicy

from .storage import POLICY, atomic, read

LEAGUE = "Conquerors of Wraeclast"
SECTIONS = {
    "gold_keys": "金币与试炼钥匙",
    "maps": "地图与途石",
    "fragments": "碎片与门票",
    "tablets": "普通石板",
    "jewels": "珠宝与失落珠宝",
    "flasks_charms": "药剂与咒符",
    "gems": "技能与辅助宝石",
    "special_mods": "特殊词缀",
    "identified_mods": "已鉴定价值词缀",
    "league_bases": "赛季特定基底",
    "twice_corrupted": "双瓦装备",
    "exceptional": "卓越装备",
    "gear_tiers": "蓝黄装阶级兜底",
    "salvage": "回收与开荒装备",
    "coins": "硬币",
    "wombgifts": "孕育赠礼",
    "relics": "遗物",
    "quest": "任务物品",
    "gear_hide": "隐藏其余装备",
}
Price = Annotated[float, Field(gt=0, le=1e9, allow_inf_nan=False)]
Level = Annotated[int, Field(ge=1, le=100)]
Rank = Annotated[int, Field(ge=1, le=5)]
Tier = Literal["S", "A", "B", "C"]


class Candidate(Strict):
    base_type: Name
    min_ilvl: Level = 81
    note: str = ""


class Bases(Strict):
    percentile: Literal["p10", "p25", "p50"] = "p10"
    enabled: bool = True
    min_chaos: Price = 5
    auto_link_hot_bases: bool = True
    hot_base_min_chaos: Price = 10
    hot_base_magic_tier: Rank = 4
    hot_base_rare_tier: Rank = 4
    custom_candidates: list[Candidate] = []
    pin_show: list[Name] = []
    pin_hide: list[Name] = []


class Jewelry(Strict):
    enabled: bool = True
    min_ilvl: Level = 81
    magic_min_tier: Rank = 3
    rare_min_tier: Rank = 4
    rings: list[Name] = ["Breach Ring", "Gold Ring"]
    amulets: list[Name] = [
        "Amber Amulet",
        "Enriched Bloodstone Amulet",
        "Enriched Crimson Amulet",
        "Gold Amulet",
        "Solar Amulet",
    ]


class Stack(Strict):
    enabled: bool = True
    min_stack_total_chaos: Price | None = None


class Pins(Strict):
    show: dict[Name, Tier] = {}
    hide: list[Name] = []


class Policy(Strict):
    league: Name = LEAGUE
    min_chaos: Price = 0.5
    tiers: dict[Tier, Price] = {"S": 50, "A": 10, "B": 2, "C": 0.5}
    auto_scale_tiers: bool = True
    category_overrides: dict[Name, Price] = {}
    stack_scaling: Stack = Stack()
    sound_mode: Literal["custom_mp3", "builtin"] = "custom_mp3"
    sound_volume: int = Field(default=300, ge=0, le=300)
    pins: Pins = Pins()
    bases: Bases = Bases()
    currency: ItemPolicy = ItemPolicy()
    materials: MaterialPolicy = MaterialPolicy()
    jewels: JewelPolicy = JewelPolicy()
    jewelry_gamble: Jewelry = Jewelry()
    static_sections: dict[str, bool] = dict.fromkeys(SECTIONS, True)

    @model_validator(mode="after")
    def check(self):
        if "/" in self.league or not any(c.isalnum() for c in self.league):
            raise ValueError("无效赛季名")
        if self.tiers.keys() != set("SABC") or not all(
            self.tiers[a] > self.tiers[b] for a, b in zip("SAB", "ABC")
        ):
            raise ValueError("分档须满足 S > A > B > C > 0")
        if self.static_sections.keys() - SECTIONS.keys():
            raise ValueError("未知静态分组")
        if set(self.pins.show).intersection(self.pins.hide) or set(self.bases.pin_show).intersection(
            self.bases.pin_hide
        ):
            raise ValueError("必显与必藏不能重叠")
        keys = {(x.base_type, x.min_ilvl) for x in self.bases.custom_candidates}
        if len(keys) != len(self.bases.custom_candidates):
            raise ValueError("重复的白底与物等")
        return self

    def thresholds(self):
        if self.auto_scale_tiers:
            return {k: float(f"{self.min_chaos * m:.12g}") for k, m in zip("SABC", (100, 20, 4, 1))}
        return self.tiers


def candidates(bundle, policy, cache=None):
    pool = {
        (name, int(level)): "" for level, names in bundle["base_candidates"].items() for name in names
    }
    if cache and cache.get("mode") == "way":
        # A template floor inside a quoted range is already covered by that range.
        for row in cache["items"]:
            if row.get("method") == "way":
                for level in range(row["min_ilvl"] + 1, row["max_ilvl"] + 1):
                    pool.pop((row["base_type"], level), None)
    # Heavy Belt prices differ materially between endgame item levels.
    for level in (81, 82):
        pool.setdefault(("Heavy Belt", level), "")
    for row in (cache or {}).get("items", []):
        if cache.get("mode") == "way" or "max_ilvl" in row:
            pool.setdefault((row["base_type"], row["min_ilvl"]), "")
        elif row.get("radar") and row.get("min_ilvl") in (81, 82):
            candidate = Candidate.model_validate({k: row[k] for k in ("base_type", "min_ilvl")})
            pool.setdefault((candidate.base_type, candidate.min_ilvl), "")
    pool.update({(c.base_type, c.min_ilvl): c.note for c in policy.bases.custom_candidates})
    return [
        {"base_type": name, "min_ilvl": level, "note": note}
        for (name, level), note in sorted(pool.items(), key=lambda x: x[0][::-1])
    ]


def load_policy():
    return Policy.model_validate(read(POLICY, {}))


def save_policy(p, path=POLICY):
    atomic(path, json.dumps(p.model_dump(), ensure_ascii=False, indent=2) + "\n")
