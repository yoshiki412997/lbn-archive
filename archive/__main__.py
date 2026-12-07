"""Workflow commands. Each operation runs against a checkout of the archive."""

import argparse
import json
from pathlib import Path

from .discovery import get_candidates
from .policy import canonical_url, key_for, title_key
from .review import GitHub, close_finished, reconcile, reviewers, sync_issues
from .site import known_items, render, stage, write_text

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "archive" / "records.json"
MAX_NEW_REVIEWS = 8


def identities(root, records):
    urls = set()
    titles = set()
    for url, title in known_items(root):
        if canonical_url(url):
            urls.add(key_for(url))
        if title_key(title):
            titles.add(title_key(title))
    for key, record in records.items():
        urls.add(key)
        article = record["article"]
        urls.update(article["aliases"])
        if title_key(article["title"]):
            titles.add(title_key(article["title"]))
    return urls, titles


def ingest(records, candidates, urls, titles):
    reviews = 0
    for status, article in candidates:
        key = key_for(article["url"])
        aliases = set(article["aliases"]) | {key}
        headline = title_key(article["title"])
        if urls & aliases or headline in titles:
            # Persist new aliases, including redirects to historical items.
            fresh = aliases - urls
            if fresh:
                if key in records:
                    existing = records[key]["article"]
                    existing["aliases"] = sorted(set(existing["aliases"]) | fresh)
                else:
                    records[min(fresh)] = {"status": "duplicate", "article": article}
                urls.update(fresh)
            continue
        if status == "pending":
            if reviews >= MAX_NEW_REVIEWS:
                continue
            reviews += 1
        records[key] = {"status": status, "article": article}
        urls.update(aliases)
        if headline:
            titles.add(headline)
    return reviews


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("render", "update", "sync", "close", "stage", "preview"))
    parser.add_argument("--discover", action="store_true")
    parser.add_argument("--destination", default="_site")
    args = parser.parse_args()
    records = json.loads(STATE.read_text(encoding="utf-8"))
    if args.operation == "stage":
        stage(ROOT, args.destination)
        return
    if args.operation == "preview":
        urls, _ = identities(ROOT, records)
        for status, article in get_candidates(urls):
            print(status, article["category"], article["title"], article["url"])
        return
    if args.operation == "update":
        reconcile(GitHub(), records, reviewers())
        if args.discover:
            urls, titles = identities(ROOT, records)
            ingest(records, get_candidates(urls), urls, titles)
    elif args.operation == "sync":
        api = GitHub()
        sync_issues(api, records)
        reconcile(api, records, reviewers())
    elif args.operation == "close":
        close_finished(GitHub(), records)
    if args.operation != "render":
        write_text(STATE, json.dumps(records, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    render(ROOT, records)


if __name__ == "__main__":
    main()
