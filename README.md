# trawler

Finds Reddit posts where people ask for an app ("is there an app for...", "I wish there was an app...", "someone should make an app...") and saves them to a CSV for ranking later.

Personal, non-commercial project.

## Run

```bash
python collect_requests.py                 # last year, up to 250 posts per phrase
python collect_requests.py --time all --limit 500 --out all_time.csv
```

Needs only Python 3.9+. Output columns: `id, matched_phrase, title, subreddit, url, score, num_comments, created_utc, author, selftext`.

## Official API (PRAW)

Once you have a Reddit API key:

```bash
pip install praw
export REDDIT_CLIENT_ID=...
export REDDIT_CLIENT_SECRET=...
python collect_requests.py --source praw
```

## Roadmap

1. Collect requests (this script)
2. Group similar requests
3. Rank and report
4. Rerun weekly
