#!/usr/bin/env python3
"""Estimate how often NEW channels in a niche actually get traction.

find_breakouts.py only sees winners. This samples the other way: for each
niche it takes long videos (>20 min) uploaded in the last 24 hours, whatever
their views, looks up every channel behind them, and reports what share of the
recently created ones have passed 1,000 subscribers.

Usage:
    python3 research/hit_rate.py --niches research/niches.txt \
        --since 2026-08-01 --today 2026-12-06 --out research/data/hit_rate.json

niches.txt: one niche per line,
"label | kw: regex1, regex2 | search query | another query ...".
Only videos whose title matches one of the kw patterns count for that niche,
because YouTube pads these searches with unrelated uploads.
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import json
import os
import re
import statistics as st
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import find_breakouts as fb  # noqa: E402
from channel_videos import subs_to_int  # noqa: E402

TODAY_ONLY = re.compile(r"\d+\s*(s|sec|second|m|min|minute|h|hour)s?\s+ago", re.I)


def pct(part, whole):
    return round(100 * part / whole) if whole else None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--niches", required=True)
    ap.add_argument("--since", required=True, help="a channel is 'new' if created on/after this date")
    ap.add_argument("--today", required=True)
    ap.add_argument("--pages", type=int, default=6)
    ap.add_argument("--duration", type=int, default=2, choices=(2, 3),
                    help="2 = over 20 min (default), 3 = 4-20 min")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    today = dt.date.fromisoformat(args.today)

    niches = []
    with open(args.niches, encoding="utf-8") as f:
        for line in f:
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 3 and not line.startswith("#"):
                kws = [k.strip() for k in parts[1].removeprefix("kw:").split(",") if k.strip()]
                pattern = re.compile(r"\b(?:" + "|".join(kws) + ")", re.I)
                niches.append((parts[0], parts[2:], pattern))

    sp = fb.search_params(upload_date=2, duration=args.duration, sort=0)  # uploaded today
    jobs = [(label, q) for label, qs, _ in niches for q in qs]
    patterns = {label: pattern for label, _, pattern in niches}
    by_niche = {label: set() for label, _, _ in niches}
    examples = {}
    with cf.ThreadPoolExecutor(4) as pool:
        for (label, q), vids in zip(jobs, pool.map(lambda j: fb.search(j[1], args.pages, sp), jobs)):
            fresh = [v for v in vids if TODAY_ONLY.search(v["published"])]
            on_topic = [v for v in fresh if patterns[label].search(v["title"])]
            by_niche[label] |= {v["channel_id"] for v in on_topic}
            for v in on_topic:
                examples.setdefault((label, v["channel_id"]), v["title"])
            print(f"{label} / {q}: {len(on_topic)} on-topic of {len(fresh)} uploads today",
                  file=sys.stderr)

    ids = sorted(set().union(*by_niche.values()))
    print(f"reading {len(ids)} channel pages", file=sys.stderr)
    with cf.ThreadPoolExecutor(6) as pool:
        info = dict(zip(ids, pool.map(fb.channel_info, ids)))

    rows = []
    for label, _, _ in niches:
        chans = [dict(info[c], channel_id=c, sample_title=examples[(label, c)])
                 for c in by_niche[label] if info[c]["joined"]]
        for c in chans:
            c["age_days"] = (today - dt.date.fromisoformat(c["joined"])).days
            c["subs"] = subs_to_int(c["subscribers"])
        new = [c for c in chans if c["joined"] >= args.since]
        fair = [c for c in new if c["age_days"] >= 30]      # had at least a month
        young = [c for c in new if 14 <= c["age_days"] <= 45]
        per_video = [c["total_views"] / c["video_count"] for c in new if c["video_count"]]
        rows.append({
            "niche": label,
            "channels_uploading_today": len(chans),
            "new_channels": len(new),
            "new_share_pct": pct(len(new), len(chans)),
            "new_30d_plus": len(fair),
            "new_30d_plus_with_1k_subs_pct": pct(sum(c["subs"] >= 1000 for c in fair), len(fair)),
            "new_14_45d": len(young),
            "new_14_45d_with_1k_subs_pct": pct(sum(c["subs"] >= 1000 for c in young), len(young)),
            "new_with_100k_views_pct": pct(sum(c["total_views"] >= 100000 for c in new), len(new)),
            "median_views_per_video_new": round(st.median(per_video)) if per_video else None,
            "median_videos_new": round(st.median([c["video_count"] for c in new])) if new else None,
            "new_channel_rows": sorted(new, key=lambda c: -c["subs"]),
        })

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"today": args.today, "since": args.since, "niches": rows}, f, indent=1)
    print(f"-> {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
