import json


def article(url, text, *, title="Bridge update"):
    return {
        "id": url, "url": url, "source": "Daily", "title": title, "text": text,
        "published_at": "2026-12-17T09:00:00+00:00",
    }


def capture(root, day, articles, *, feeds=None, retrieved_at=None, extra_feeds=(), invalid=0):
    folder = root / f"{day:08d}-example"
    folder.mkdir(parents=True)
    time = f"2026-12-{day}T08:00:00+00:00"
    feeds = feeds or {"Daily": "ok"}
    observed = retrieved_at or time
    records = [
        {"name": name, "status": status, "retrieved_at": observed if status == "ok" else None}
        for name, status in feeds.items()
    ]
    records.extend(extra_feeds)
    for index, record in enumerate(records):
        record["url"] = f"https://example.org/feed/{index}"
    manifest = {
        "version": 1, "id": folder.name, "day": time[:10], "captured_at": time,
        "coverage": {"feeds": records, "planned_feeds": len(records), "invalid": invalid},
        "articles": articles,
    }
    path = folder / "manifest.json"
    path.write_text(json.dumps(manifest))
    return path
