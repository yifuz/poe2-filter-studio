"""JSON CLI for DropSense."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

from app.market_fetcher import fetch_base_prices, fetch_market
from app.models import Policy, load_policy, save_policy
from app.service import compile_current, trade_args
from app.storage import atomic
from app.way import refresh_way


def merge(old, patch):
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(old.get(k), dict):
            merge(old[k], v)
        else:
            old[k] = v
    return old


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="cmd", required=True)
    for name in ("fetch-market", "fetch-bases", "set-policy"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--league")
        if name == "fetch-bases":
            cmd.add_argument("--limit", type=int)
            cmd.add_argument("--force-full", action="store_true", help="跳过缓存，逐项精查全部候选")
        elif name == "set-policy":
            cmd.add_argument("--min-chaos", type=float)
            cmd.add_argument("--sound-mode")
            cmd.add_argument("--sound-volume", type=int)
            cmd.add_argument("--patch-json", default="{}")
    commands.add_parser("compile").add_argument("--out", type=Path)
    commands.add_parser("diff")
    args = parser.parse_args()
    p = load_policy()
    if args.cmd == "set-policy":
        patch = json.loads(args.patch_json)
        if not isinstance(patch, dict):
            raise ValueError("patch 须为 JSON 对象")
        for k in ("min_chaos", "league", "sound_mode", "sound_volume"):
            if getattr(args, k) is not None:
                patch[k] = getattr(args, k)
        p = Policy.model_validate(merge(p.model_dump(), patch))
        save_policy(p)
        return p.model_dump()
    if getattr(args, "league", None):
        p = Policy.model_validate({**p.model_dump(), "league": args.league})
    if args.cmd == "fetch-market":
        data = asyncio.run(fetch_market(p.league))
        return {k: data[k] for k in ("league", "fetched_at", "rates", "coverage")} | {
            "currencies": len(data["currencies"]),
            "unique_bases": len(data["unique_bases"]),
            "uniques": sum(len(g["uniques"]) for g in data["unique_bases"].values()),
        }
    if args.cmd == "fetch-bases":
        if args.limit is not None and args.limit < 1:
            raise ValueError("--limit 必须为正数")
        if not args.force_full and args.limit is None:
            return {"league": p.league, "way": asyncio.run(refresh_way(p.league))}
        mode = "full"
        data = asyncio.run(fetch_base_prices(*trade_args(p, legacy=True), mode=mode, policy=p, limit=args.limit))
        return data
    result = compile_current(p)
    if args.cmd == "diff":
        return result.diff_summary
    if args.out:
        if args.out.suffix.lower() != ".filter" or "_reference" in (
            s.lower() for s in args.out.resolve().parts
        ):
            raise ValueError("请指定非参考目录中的 .filter 文件")
        atomic(args.out, result.filter_text)
    return {
        "league": p.league,
        "stats": result.stats,
        "warnings": result.validation_warnings,
        "out": str(args.out) if args.out else None,
    }


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        sys.exit(1)
