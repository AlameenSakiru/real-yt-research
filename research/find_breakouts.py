#!/usr/bin/env python3
"""Find recently created YouTube channels whose long-form videos are breaking out.

For each search query, pulls the most-viewed long videos (>20 min) uploaded in
the last month, looks up every channel behind them, and keeps the channels that
were created recently. Those are proof that a niche/format can take a brand-new
channel to large watch time fast.

Reads public youtube.com pages only; no API key needed. Standard library only.

Usage:
    python3 research/find_breakouts.py --queries research/queries.txt \
        --out research/data/breakouts.json --since 2026-08-01
"""
import argparse
import base64
import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9", "Cookie": "SOCS=CAI"}
CACHE_DIR = os.environ.get("YT_CACHE", os.path.join(os.path.dirname(__file__), ".cache"))


def http(url, data=None, tries=4):
    key = hashlib.sha1((url + (data or "")).encode()).hexdigest()
    path = os.path.join(CACHE_DIR, key)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return f.read()
    headers = dict(HEADERS)
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = data.encode()
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=40) as r:
                text = r.read().decode("utf-8", "replace")
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            time.sleep(0.4)
            return text
        except Exception as e:  # network hiccup or throttle: back off and retry
            if attempt == tries - 1:
                print(f"  ! failed {url[:90]}: {e}", file=sys.stderr)
                return ""
            time.sleep(2 * (attempt + 1))


def walk(o, key, out):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == key:
                out.append(v)
            else:
                walk(v, key, out)
    elif isinstance(o, list):
        for x in o:
            walk(x, key, out)
    return out


def text_of(node):
    if not node:
        return ""
    if "simpleText" in node:
        return node["simpleText"]
    return "".join(r.get("text", "") for r in node.get("runs", []))


def to_int(s):
    digits = re.sub(r"[^\d]", "", s or "")
    return int(digits) if digits else 0


def length_minutes(s):
    parts = [int(p) for p in (s or "").split(":") if p.isdigit()]
    if not parts:
        return 0.0
    secs = 0
    for p in parts:
        secs = secs * 60 + p
    return round(secs / 60, 1)


def search_params(upload_date=4, duration=2, sort=3):
    """Encode YouTube's `sp` filter. upload_date: 3 week, 4 month, 5 year.
    duration: 2 = over 20 min, 3 = 4-20 min. sort: 0 relevance, 3 view count."""
    filters = bytes([0x08, upload_date, 0x10, 0x01, 0x18, duration])
    raw = bytes([0x08, sort, 0x12, len(filters)]) + filters
    return base64.b64encode(raw).decode()


def parse_videos(data):
    vids = []
    for v in walk(data, "videoRenderer", []):
        ch_ids = walk(v.get("ownerText") or v.get("longBylineText") or {}, "browseId", [])
        if not ch_ids or "videoId" not in v:
            continue
        vids.append({
            "video_id": v["videoId"],
            "title": text_of(v.get("title")),
            "views": to_int(text_of(v.get("viewCountText"))),
            "minutes": length_minutes(text_of(v.get("lengthText"))),
            "published": text_of(v.get("publishedTimeText")),
            "channel": text_of(v.get("ownerText") or v.get("longBylineText")),
            "channel_id": ch_ids[0],
        })
    return vids


def search(query, pages, sp):
    url = "https://www.youtube.com/results?" + urllib.parse.urlencode(
        {"search_query": query, "sp": sp})
    html = http(url)
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
    if not m:
        return []
    data = json.loads(m.group(1))
    vids = parse_videos(data)
    ver = re.search(r'"INNERTUBE_CLIENT_VERSION":"([^"]+)"', html)
    for _ in range(pages - 1):
        tokens = [c.get("token") for c in walk(data, "continuationCommand", []) if c.get("token")]
        if not tokens or not ver:
            break
        payload = json.dumps({
            "context": {"client": {"clientName": "WEB", "clientVersion": ver.group(1),
                                   "hl": "en", "gl": "US"}},
            "continuation": tokens[-1]})
        text = http("https://www.youtube.com/youtubei/v1/search?prettyPrint=false", payload)
        if not text:
            break
        data = json.loads(text)
        more = parse_videos(data)
        if not more:
            break
        vids += more
    return vids


def channel_info(channel_id):
    html = http(f"https://www.youtube.com/channel/{channel_id}/about")

    def grab(pattern):
        m = re.search(pattern, html)
        return m.group(1) if m else ""

    joined_txt = grab(r'"joinedDateText":\{"content":"Joined ([^"]+)"')
    joined = None
    if joined_txt:
        try:
            joined = dt.datetime.strptime(joined_txt, "%b %d, %Y").date().isoformat()
        except ValueError:
            pass
    return {
        "name": grab(r'<meta property="og:title" content="([^"]*)"'),
        "joined": joined,
        "subscribers": grab(r'"subscriberCountText":"([^"]+) subscribers?"'),
        "video_count": to_int(grab(r'"videoCountText":"([^"]+)"')),
        "total_views": to_int(grab(r'"viewCountText":"([\d,]+) views"')),
        "country": grab(r'"country":"([^"]+)"'),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--queries", required=True, help="text file, one search query per line")
    ap.add_argument("--out", required=True, help="where to write the JSON results")
    ap.add_argument("--since", required=True, help="keep channels created on/after YYYY-MM-DD")
    ap.add_argument("--pages", type=int, default=3, help="result pages per query (~20 each)")
    ap.add_argument("--min-views", type=int, default=20000, help="ignore videos below this")
    ap.add_argument("--duration", type=int, default=2, choices=(2, 3),
                    help="2 = over 20 min (default), 3 = 4-20 min")
    ap.add_argument("--min-minutes", type=float, default=15, help="ignore shorter videos")
    args = ap.parse_args()

    with open(args.queries, encoding="utf-8") as f:
        queries = [q.strip() for q in f if q.strip() and not q.startswith("#")]

    videos = {}
    for sort in (3, 0):  # most viewed, then most relevant
        sp = search_params(duration=args.duration, sort=sort)
        with cf.ThreadPoolExecutor(4) as pool:
            for q, vids in zip(queries, pool.map(lambda q: search(q, args.pages, sp), queries)):
                for v in vids:
                    if v["views"] >= args.min_views and v["minutes"] >= args.min_minutes:
                        videos.setdefault(v["video_id"], dict(v, query=q))
                print(f"[{'views' if sort else 'relevance'}] {q}: {len(vids)} videos", file=sys.stderr)

    channel_ids = sorted({v["channel_id"] for v in videos.values()})
    print(f"{len(videos)} videos from {len(channel_ids)} channels; reading channel pages",
          file=sys.stderr)
    with cf.ThreadPoolExecutor(4) as pool:
        info = dict(zip(channel_ids, pool.map(channel_info, channel_ids)))

    unknown = sum(1 for c in info.values() if not c["joined"])
    out = []
    for cid, c in info.items():
        if not c["joined"] or c["joined"] < args.since:
            continue
        hits = sorted((v for v in videos.values() if v["channel_id"] == cid),
                      key=lambda v: -v["views"])
        out.append({"channel_id": cid, "channel": hits[0]["channel"], **c,
                    "queries": sorted({v["query"] for v in hits}),
                    "hits": [{k: v[k] for k in ("video_id", "title", "views", "minutes", "published")}
                             for v in hits]})
    out.sort(key=lambda c: -c["total_views"])

    # How open each search is to newcomers: share of its channels that are new.
    new_ids = {c["channel_id"] for c in out}
    per_query = {}
    for q in queries:
        chans = {v["channel_id"] for v in videos.values() if v["query"] == q}
        per_query[q] = {"channels": len(chans), "new_channels": len(chans & new_ids)}

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"since": args.since, "queries": queries, "videos_scanned": len(videos),
                   "channels_scanned": len(channel_ids), "channels_without_join_date": unknown,
                   "per_query": per_query, "new_channels": out}, f, indent=1)
    print(f"{len(out)} channels created since {args.since} "
          f"({unknown} channels had no readable join date) -> {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
