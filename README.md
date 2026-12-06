# real-yt-research

Evidence-based research for launching a long-form YouTube channel: which niches
are letting brand-new channels break out right now, and what those channels did.

## Tools

Python 3, standard library only. They read public youtube.com pages (no API key).

```bash
# 1. Find recently created channels behind this month's top long videos
python3 research/find_breakouts.py --queries research/queries.txt \
    --out research/data/breakouts.json --since 2026-08-01

# 2. Pull the upload history of the youngest ones that already passed 1,000 subs
python3 research/channel_videos.py research/data/breakouts.json \
    --today 2026-12-06 --max-age 45 --out research/data/young_channels.json
```

Edit `research/queries.txt` to scan other niches. Pages are cached in
`research/.cache/` (or `$YT_CACHE`); delete it to refresh.

## Caveat

The scan only sees channels that made it into top search results, so it shows
what success looked like, not how often it happens.
