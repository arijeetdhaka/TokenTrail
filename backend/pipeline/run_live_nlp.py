
"""Layer A Batch Runner: executes the complete TokenTrail NLP pipeline on fetched articles.

Preserves all Strategy 4 decisions, statuses (completed, rejected, needs_review,
insufficient_content, failed), baseline/zero-shot/hybrid scores, fallback flags,
summaries, keywords, KIE entities, content analysis, topics, and takeaways.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Callable

# Find the backend folder
BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

# File locations
INPUT_FILE = BACKEND_DIR / "data" / "unclassified_articles.json"
OUTPUT_FILE = BACKEND_DIR / "data" / "unclassified_nlp_predictions.json"

from app.services.nlp import run_nlp_pipeline
from pipeline.decision import DecisionConfig
from pipeline.prepare_classification_payload import (
    extract_takeaways_from_nlp,
    extract_topics_from_nlp,
)


def process_single_article_record(
    article: dict,
    config: DecisionConfig | None = None,
    zeroshot_rel_fn: Callable | None = None,
    zeroshot_cat_fn: Callable | None = None,
) -> dict:
    """Run the full NLP pipeline on one article dict and preserve complete Layer A output."""
    article_id = article.get("id")
    title = article.get("title") or ""
    summary = article.get("summary") or ""

    try:
        result = run_nlp_pipeline(
            title=title,
            text=summary,
            article_id=article_id,
            config=config,
            zeroshot_rel_fn=zeroshot_rel_fn,
            zeroshot_cat_fn=zeroshot_cat_fn,
        )
        full_dump = result.model_dump(mode="json")

        # Derive grounded topics and takeaways only for non-rejected / non-failed articles
        if result.processing_status in {"completed", "needs_review"}:
            topics = extract_topics_from_nlp(
                title=title,
                cleaned_text=result.cleaned_text,
                keywords=result.keywords,
                technologies=result.key_information.technologies,
            )
            takeaways = extract_takeaways_from_nlp(
                key_developments=result.key_information.key_developments,
                summary_text=result.summary.text,
            )
        else:
            topics = []
            takeaways = []

        return {
            **full_dump,
            "title": title,
            "categories": [c.model_dump() for c in result.classification.categories],
            "generated_summary": result.summary.text,
            "topics": topics,
            "takeaways": takeaways,
        }
    except Exception as exc:
        return {
            "article_id": article_id,
            "title": title,
            "processing_status": "failed",
            "relevance": {
                "status": "uncertain",
                "score": None,
                "method": "pipeline_exception",
                "rejection_reason": None,
            },
            "classification": {
                "categories": [],
                "model_name": "none",
                "model_version": "1.0.0",
                "decision_method": "pipeline_exception",
                "fallback_used": False,
                "fallback_reason": None,
                "disagreement_detected": False,
                "baseline_candidates": {},
                "zeroshot_candidates": {},
            },
            "categories": [],
            "summary": {
                "text": "",
                "source": "missing",
                "method": "none",
                "sentence_count": 0,
                "limitation_note": f"Processing failed: {type(exc).__name__}: {exc}",
            },
            "generated_summary": "",
            "keywords": [],
            "key_information": {},
            "content_analysis": {},
            "topics": [],
            "takeaways": [],
            "errors": [f"{type(exc).__name__}: {exc}"],
        }


def run_batch(
    articles: list[dict],
    config: DecisionConfig | None = None,
    zeroshot_rel_fn: Callable | None = None,
    zeroshot_cat_fn: Callable | None = None,
    progress_every: int = 25,
) -> tuple[list[dict], Counter, Counter]:
    """Process every input article and keep all statuses visible in Layer A output."""
    predictions: list[dict] = []
    status_counts: Counter = Counter()
    category_counts: Counter = Counter()

    total = len(articles)
    for index, article in enumerate(articles, start=1):
        record = process_single_article_record(
            article,
            config=config,
            zeroshot_rel_fn=zeroshot_rel_fn,
            zeroshot_cat_fn=zeroshot_cat_fn,
        )
        predictions.append(record)
        status_counts[record["processing_status"]] += 1

        for cat in record.get("categories", []):
            category_counts[cat["category"]] += 1

        if progress_every and index % progress_every == 0:
            print(f"Processed {index}/{total}", flush=True)

    return predictions, status_counts, category_counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Run complete TokenTrail NLP pipeline on live articles.")
    parser.add_argument("--input", type=Path, default=INPUT_FILE, help="Input articles JSON.")
    parser.add_argument("--output", type=Path, default=OUTPUT_FILE, help="Output Layer A NLP JSON.")
    parser.add_argument("--limit", type=int, default=None, help="Process only the first N articles.")
    parser.add_argument("--allow-download", action="store_true", help="Allow HF Hub download if not cached.")
    parser.add_argument("--disable-zeroshot", action="store_true", help="Force baseline fallback mode.")
    parser.add_argument("--dry-run", action="store_true", help="Run NLP without writing output file.")
    args = parser.parse_args()

    if not args.input.exists():
        print("ERROR: Live articles file not found:", args.input)
        return

    articles = json.loads(args.input.read_text(encoding="utf-8"))
    if args.limit is not None:
        articles = articles[: args.limit]

    cfg = DecisionConfig(
        enable_zeroshot=not args.disable_zeroshot,
        zeroshot_local_only=not args.allow_download,
    )

    print(
        f"Processing {len(articles)} articles "
        f"(enable_zeroshot={cfg.enable_zeroshot}, local_only={cfg.zeroshot_local_only})...\n"
    )
    predictions, status_counts, category_counts = run_batch(articles, config=cfg)

    if not args.dry_run:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(predictions, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    fallback_count = sum(
        1 for p in predictions if (p.get("classification") or {}).get("fallback_used")
    )

    print("\n===== NLP PROCESSING COMPLETE =====")
    print("Total input articles:", len(articles))
    print("Total Layer A records:", len(predictions))
    print("Status distribution:", dict(status_counts))
    print("Fallback used count:", fallback_count)

    print("\n===== CATEGORY DISTRIBUTION =====")
    for category, count in category_counts.most_common():
        print(category, ":", count)

    if predictions:
        print("\n===== SAMPLE RECORD =====")
        print(json.dumps(predictions[0], indent=2, ensure_ascii=False)[:1200])

    if args.dry_run:
        print("\n[DRY RUN] Output file was NOT written.")
    else:
        print("\nSaved Layer A output at:", args.output)


if __name__ == "__main__":
    main()
