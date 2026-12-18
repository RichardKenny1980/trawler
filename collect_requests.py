#!/usr/bin/env python3
"""
Step 1: collect "I wish there was an app for X" posts from across Reddit.

Searches all of Reddit for app-request phrases and saves each matching post
(title, subreddit, URL, upvotes, comment count, date, text) to a CSV.

Two interchangeable sources:
  * JsonSource  - Reddit's public .json search (no key needed). Default.
  * PrawSource  - the official API via PRAW, once you have a key.
                  Set REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET and use --source praw.

Usage:
  python collect_requests.py                       # default phrases, ~250 posts per phrase
  python collect_requests.py --limit 100 --time month
  python collect_requests.py --source praw --out requests.csv

Personal, non-commercial use. The JSON source waits between calls to stay
well inside Reddit's unauthenticated rate limit.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, asdict, fields
from datetime import datetime, timezone
from typing import Iterator, Protocol

USER_AGENT = "python:app-request-collector:v0.1 (personal research script)"

DEFAULT_PHRASES = [
    "is there an app",
    "is there an app that",
    "is there an app for",
    "i wish there was an app",
    "i wish there were an app",
    "someone should make an app",
    "somebody should make an app",
    "why isn't there an app",
    "there should be an app",
    "app idea",
    "looking for an app that",
    "does an app exist",
    "need an app that",
]


@dataclass
class Post:
    id: str
    matched_phrase: str
    title: str
    subreddit: str
    url: str
    score: int
    num_comments: int
    created_utc: str
    author: str
    selftext: str


class Source(Protocol):
    def search(self, phrase: str, limit: int, sort: str, time_filter: str) -> Iterator[dict]:
        """Yield raw post dicts with Reddit's field names."""


class JsonSource:
    """Reddit's public search.json, paged with `after`. Max 100 per page."""

    BASE = "https://www.reddit.com/search.json"

    def __init__(self, delay: float = 2.0, max_retries: int = 4):
        self.delay = delay
        self.max_retries = max_retries

    def _get(self, params: dict) -> dict:
        url = f"{self.BASE}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        backoff = self.delay
        for attempt in range(self.max_retries + 1):
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return json.load(resp)
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < self.max_retries:
                    wait = float(e.headers.get("Retry-After") or backoff * 2)
                    print(f"  rate limited, waiting {wait:.0f}s", file=sys.stderr)
                    time.sleep(wait)
                    backoff *= 2
                    continue
                raise
        raise RuntimeError("unreachable")

    def search(self, phrase, limit, sort, time_filter):
        after = None
        fetched = 0
        while fetched < limit:
            params = {
                "q": f'"{phrase}"',
                "sort": sort,
                "t": time_filter,
                "limit": min(100, limit - fetched),
                "type": "link",
                "raw_json": 1,
            }
            if after:
                params["after"] = after
            data = self._get(params)["data"]
            children = data.get("children", [])
            for child in children:
                yield child["data"]
            fetched += len(children)
            after = data.get("after")
            time.sleep(self.delay)
            if not after or not children:
                break


class PrawSource:
    """Official API. pip install praw; set REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET."""

    def __init__(self):
        import praw  # imported lazily so the JSON source needs no extra packages

        self.reddit = praw.Reddit(
            client_id=os.environ["REDDIT_CLIENT_ID"],
            client_secret=os.environ["REDDIT_CLIENT_SECRET"],
            user_agent=USER_AGENT,
        )

    def search(self, phrase, limit, sort, time_filter):
        for s in self.reddit.subreddit("all").search(
            f'"{phrase}"', sort=sort, time_filter=time_filter, limit=limit
        ):
            yield {
                "id": s.id,
                "title": s.title,
                "subreddit": s.subreddit.display_name,
                "permalink": s.permalink,
                "score": s.score,
                "num_comments": s.num_comments,
                "created_utc": s.created_utc,
                "author": str(s.author) if s.author else "[deleted]",
                "selftext": s.selftext,
            }


def to_post(raw: dict, phrase: str) -> Post:
    return Post(
        id=raw["id"],
        matched_phrase=phrase,
        title=raw.get("title", ""),
        subreddit=raw.get("subreddit", ""),
        url="https://www.reddit.com" + raw.get("permalink", ""),
        score=int(raw.get("score", 0)),
        num_comments=int(raw.get("num_comments", 0)),
        created_utc=datetime.fromtimestamp(raw.get("created_utc", 0), tz=timezone.utc).isoformat(),
        author=raw.get("author", ""),
        selftext=(raw.get("selftext") or "")[:2000],
    )


def looks_like_request(raw: dict, phrase: str) -> bool:
    """Reddit search also matches comments/loose words; keep posts that actually contain the phrase."""
    text = f"{raw.get('title', '')} {raw.get('selftext', '')}".lower()
    return phrase.lower() in text


def collect(source: Source, phrases, limit, sort, time_filter) -> list[Post]:
    seen: dict[str, Post] = {}
    for phrase in phrases:
        print(f"Searching: {phrase!r}", file=sys.stderr)
        kept = 0
        try:
            for raw in source.search(phrase, limit, sort, time_filter):
                if raw["id"] in seen or not looks_like_request(raw, phrase):
                    continue
                seen[raw["id"]] = to_post(raw, phrase)
                kept += 1
        except Exception as e:  # keep going with the other phrases
            print(f"  failed: {e}", file=sys.stderr)
        print(f"  kept {kept} new posts", file=sys.stderr)
    return sorted(seen.values(), key=lambda p: p.score, reverse=True)


def write_csv(posts: list[Post], path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=[fl.name for fl in fields(Post)])
        w.writeheader()
        for p in posts:
            w.writerow(asdict(p))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=["json", "praw"], default="json")
    ap.add_argument("--limit", type=int, default=250, help="max posts per phrase (default 250)")
    ap.add_argument("--sort", default="relevance", choices=["relevance", "top", "new", "comments"])
    ap.add_argument("--time", default="year", choices=["hour", "day", "week", "month", "year", "all"])
    ap.add_argument("--phrases", nargs="*", default=DEFAULT_PHRASES)
    ap.add_argument("--delay", type=float, default=2.0, help="seconds between JSON requests")
    ap.add_argument("--out", default="app_requests.csv")
    args = ap.parse_args()

    source: Source = PrawSource() if args.source == "praw" else JsonSource(delay=args.delay)
    posts = collect(source, args.phrases, args.limit, args.sort, args.time)
    write_csv(posts, args.out)
    print(f"Saved {len(posts)} posts to {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
