
"""Verify database persistence of uploaded NLP classifications via read-only API endpoints."""
import argparse
import json
import sys
from pathlib import Path

import requests

API_URL = "https://tokentrail-api.onrender.com"
BACKEND_DIR = Path(__file__).resolve().parent.parent
PREDICTIONS_FILE = BACKEND_DIR / "data" / "unclassified_nlp_predictions.json"

LEGACY_TEST_ARTICLE_IDS = [
    1411, 1413, 1412, 1414, 1418,
    1417, 1416, 1415, 1419, 1422,
]


def verify_persisted_articles(
    targets: list[tuple[int, set[str]]],
    api_url: str = API_URL,
    get_fn=requests.get,
) -> dict:
    """Verify via GET /articles/{id} and GET /articles?unclassified=true that updates persisted."""
    unclassified_resp = get_fn(
        f"{api_url}/articles",
        params={"unclassified": "true", "page": 1, "page_size": 1},
        timeout=60,
    )
    unclassified_resp.raise_for_status()
    remaining_unclassified = unclassified_resp.json().get("total")
    print("Remaining unclassified articles in DB:", remaining_unclassified)

    checked = 0
    matched = 0
    failures: list[dict] = []

    for article_id, expected_categories in targets:
        try:
            response = get_fn(f"{api_url}/articles/{article_id}", timeout=60)
            response.raise_for_status()
            article = response.json()
            checked += 1

            stored_categories = {c["name"] for c in (article.get("categories") or [])}
            stored_topics = [t["name"] for t in (article.get("topics") or [])]
            stored_takeaways = article.get("takeaways") or []

            print(f"\nArticle ID: {article_id}")
            print("  Title:", article.get("title"))
            print("  Stored Categories:", sorted(stored_categories))
            print("  Stored Topics:", stored_topics)
            print("  Stored Takeaways count:", len(stored_takeaways))

            if expected_categories and not expected_categories.issubset(stored_categories):
                missing = sorted(expected_categories - stored_categories)
                print("  MISMATCH - missing expected categories:", missing)
                failures.append({"article_id": article_id, "error": f"missing_categories: {missing}"})
            elif not expected_categories and not stored_categories:
                print("  NOTE - no categories stored (legacy or uncategorized)")
                matched += 1
            else:
                matched += 1
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            print(f"ERROR verifying article {article_id}: {msg}")
            failures.append({"article_id": article_id, "error": msg})

    return {
        "remaining_unclassified": remaining_unclassified,
        "checked": checked,
        "matched": matched,
        "failures": failures,
    }


def _load_targets_from_predictions(predictions_file: Path, limit: int) -> list[tuple[int, set[str]]]:
    records = json.loads(predictions_file.read_text(encoding="utf-8"))
    targets: list[tuple[int, set[str]]] = []
    for rec in records:
        cats = rec.get("categories") or []
        if rec.get("processing_status") in {"rejected", "insufficient_content", "failed", "needs_review"}:
            continue
        if not cats or rec.get("article_id") is None:
            continue
        targets.append((int(rec["article_id"]), {c["category"] for c in cats}))
        if len(targets) >= limit:
            break
    return targets


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify persisted classifications in TokenTrail DB.")
    parser.add_argument("--input", type=Path, default=PREDICTIONS_FILE, help="Layer A predictions JSON.")
    parser.add_argument("--limit", type=int, default=10, help="Max eligible articles to spot-check.")
    parser.add_argument("--article-ids", type=str, default=None, help="Comma-separated IDs to check.")
    parser.add_argument("--use-legacy-ids", action="store_true", help="Check legacy test IDs 1411..1422.")
    args = parser.parse_args()

    if args.article_ids:
        targets = [(int(aid.strip()), set()) for aid in args.article_ids.split(",") if aid.strip()]
    elif args.use_legacy_ids or not args.input.exists():
        targets = [(aid, set()) for aid in LEGACY_TEST_ARTICLE_IDS]
    else:
        targets = _load_targets_from_predictions(args.input, limit=args.limit)

    if not targets:
        print("No eligible articles found to verify.")
        return

    report = verify_persisted_articles(targets)
    print("\n===== VERIFICATION SUMMARY =====")
    print(json.dumps(report, indent=2))
    if report["failures"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
