#!/usr/bin/env python3
"""List the most recent uploads of the youngest breakout channels.

Reads the output of find_breakouts.py, takes channels created within --max-age
days that already have --min-subs subscribers, and prints each one's latest
videos (up to 30) so the pattern behind the breakout is visible: how many
videos, how long, how often, and which titles carried the views.

Usage:
    python3 research/channel_videos.py research/data/breakouts.json \
        --today 2026-12-06 --max-age 45 --out research/data/young_channels.json
"""
import argparse
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import find_breakouts as fb  # noqa: E402


def subs_to_int(s):
    s = (s or "").replace(",", "")
    mult = {"K": 1e3, "M": 1e6}
    if s and s[-1] in mult:
        return int(float(s[:-1]) * mult[s[-1]])
    return int(float(s)) if s else 0


def channel_videos(channel_id):
    html = fb.http(f"https://www.youtube.com/channel/{channel_id}/videos")
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
    if not m:
        return []
    out = []
    for lv in fb.walk(json.loads(m.group(1)), "lockupViewModel", []):
        meta = lv.get("metadata", {}).get("lockupMetadataViewModel", {})
        parts = [p for row in fb.walk(meta, "metadataParts", []) for p in row]
        views = next((p["text"]["content"] for p in parts
                      if "view" in p.get("accessibilityLabel", "")), "")
        age = next((p["text"]["content"] for p in parts
                    if p.get("text", {}).get("content", "").endswith("ago")), "")
        badge = fb.walk(lv.get("contentImage", {}), "thumbnailBadgeViewModel", [])
        out.append({
            "video_id": lv.get("contentId"),
            "title": meta.get("title", {}).get("content", ""),
            "views": views,
            "age": age,
            "minutes": fb.length_minutes(badge[0].get("text", "")) if badge else 0,
        })
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("breakouts", help="JSON written by find_breakouts.py")
    ap.add_argument("--today", required=True, help="YYYY-MM-DD, used to compute channel age")
    ap.add_argument("--max-age", type=int, default=45, help="channel age limit in days")
    ap.add_argument("--min-subs", type=int, default=1000)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    today = dt.date.fromisoformat(args.today)
    with open(args.breakouts, encoding="utf-8") as f:
        data = json.load(f)
    rows = []
    for c in data["new_channels"]:
        age = (today - dt.date.fromisoformat(c["joined"])).days
        if age <= args.max_age and subs_to_int(c["subscribers"]) >= args.min_subs:
            vids = channel_videos(c["channel_id"])
            rows.append({**{k: c[k] for k in ("channel_id", "channel", "joined", "subscribers",
                                             "video_count", "total_views", "country", "queries")},
                         "age_days": age, "videos": vids})
            print(f"{c['channel']}: {len(vids)} videos", file=sys.stderr)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=1)
    print(f"{len(rows)} channels -> {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
