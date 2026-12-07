
import argparse
import json
import time
from pathlib import Path

import requests

API_URL = "https://tokentrail-api.onrender.com/articles"
PAGE_SIZE = 50

BACKEND_DIR = Path(__file__).resolve().parent.parent
OUTPUT_FILE = BACKEND_DIR / "data" / "unclassified_articles.json"


def fetch_unclassified_articles(
    api_url: str = API_URL,
    page_size: int = PAGE_SIZE,
    limit: int | None = None,
) -> list[dict]:
    """Fetch unclassified articles from the TokenTrail API without modifying server state."""
    articles: list[dict] = []
    page = 1
    total = None

    while True:
        current_page_size = min(page_size, limit - len(articles)) if limit is not None else page_size
        if current_page_size <= 0:
            break

        response = requests.get(
            api_url,
            params={
                "unclassified": "true",
                "page": page,
                "page_size": current_page_size,
            },
            timeout=60,
        )
        response.raise_for_status()
        data = response.json()

        if total is None:
            total = data.get("total", 0)
            print(f"Unclassified articles reported by API: {total}")

        items = data.get("items", [])
        if not items:
            break

        for article in items:
            articles.append(
                {
                    "id": article.get("id"),
                    "title": article.get("title", ""),
                    "summary": article.get("summary") or "",
                    "url": article.get("url", ""),
                    "published_at": article.get("published_at"),
                    "source": (article.get("source") or {}).get("name", ""),
                }
            )
            if limit is not None and len(articles) >= limit:
                break

        print(
            f"Page {page}: fetched {len(items)} articles | "
            f"Total collected: {len(articles)}"
        )

        if len(articles) >= total or (limit is not None and len(articles) >= limit):
            break

        page += 1
        time.sleep(0.2)

    return articles


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch unclassified TokenTrail articles.")
    parser.add_argument("--limit", type=int, default=None, help="Maximum number of articles to fetch.")
    parser.add_argument("--output", type=Path, default=OUTPUT_FILE, help="Destination JSON file.")
    args = parser.parse_args()

    articles = fetch_unclassified_articles(limit=args.limit)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(articles, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\nFETCH COMPLETE")
    print("Articles saved:", len(articles))
    print("Output file:", args.output.resolve())


if __name__ == "__main__":
    main()
