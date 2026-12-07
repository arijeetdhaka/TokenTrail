
"""Safe Layer B uploader: maps Layer A predictions and uploads eligible records to /articles/classify/bulk."""
import argparse
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from pipeline.prepare_classification_payload import (
    BASE_URL,
    MAX_BATCH_SIZE,
    build_db_payload_from_predictions,
    fetch_reference_maps,
)

API_URL = BASE_URL
load_dotenv(BACKEND_DIR / ".env")

PREDICTIONS_FILE = BACKEND_DIR / "data" / "unclassified_nlp_predictions.json"


def upload_batches(
    batches: list[dict],
    api_key: str,
    api_url: str = API_URL,
    post_fn=requests.post,
) -> dict:
    """Upload pre-validated DB batches to POST /articles/classify/bulk and report errors clearly."""
    headers = {"X-API-Key": api_key}
    total_batches = len(batches)
    total_received = 0
    total_updated = 0
    total_failed = 0
    all_errors: list[dict] = []

    for batch_number, batch_payload in enumerate(batches, start=1):
        batch_items = batch_payload["results"]
        print(
            f"\nUploading batch {batch_number}/{total_batches} "
            f"({len(batch_items)} articles)..."
        )

        upload_response = post_fn(
            f"{api_url}/articles/classify/bulk",
            headers=headers,
            json=batch_payload,
            timeout=120,
        )
        print("HTTP Status:", upload_response.status_code)
        upload_response.raise_for_status()

        data = upload_response.json()
        print(json.dumps(data, indent=2))

        total_received += int(data.get("received", 0))
        total_updated += int(data.get("updated", 0))
        total_failed += int(data.get("failed", 0))
        batch_errors = data.get("errors") or []
        all_errors.extend(batch_errors)

        if data.get("failed", 0) > 0 or batch_errors:
            print("ERROR: Some records failed in batch", batch_number, "Stopping further batches.")
            break

    return {
        "received": total_received,
        "updated": total_updated,
        "failed": total_failed,
        "errors": all_errors,
    }


def run_upload_workflow(
    predictions_file: Path = PREDICTIONS_FILE,
    batch_size: int = MAX_BATCH_SIZE,
    limit: int | None = None,
    dry_run: bool = False,
    auto_confirm: bool = False,
    api_url: str = API_URL,
    reference_fn=fetch_reference_maps,
    post_fn=requests.post,
    api_key: str | None = None,
    input_fn=input,
) -> dict:
    """Build Layer B DB batches from Layer A JSON and upload safely unless dry_run=True."""
    if not predictions_file.exists():
        raise FileNotFoundError(f"Predictions file not found: {predictions_file}")

    predictions = json.loads(predictions_file.read_text(encoding="utf-8"))
    print("Total Layer A records loaded:", len(predictions))

    category_map, topic_map = reference_fn(api_url)
    print(f"Backend references loaded: {len(category_map)} categories, {len(topic_map)} topics")

    payload = build_db_payload_from_predictions(
        predictions=predictions,
        category_map=category_map,
        topic_map=topic_map,
        batch_size=batch_size,
        limit=limit,
    )

    print("\n========== UPLOAD PREVIEW ==========")
    print("Total Layer A records:", payload["total_input_records"])
    print("Eligible DB records:", payload["eligible_count"])
    print("Batch size:", payload["batch_size"])
    print("Total batches:", payload["batch_count"])
    print("Skipped summary:", payload["skipped_counts"])

    first_batch = payload["batches"][0]["results"] if payload["batches"] else []
    if first_batch:
        print("\nFirst 3 Layer B DB records:")
        print(json.dumps(first_batch[:3], indent=2))

    if payload["eligible_count"] == 0:
        print("No eligible classifications available to upload.")
        return {"dry_run": dry_run, "uploaded": False, "payload_summary": payload}

    if dry_run:
        print("\n[DRY RUN] No POST requests were sent to the database.")
        return {"dry_run": True, "uploaded": False, "payload_summary": payload}

    resolved_key = (api_key if api_key is not None else os.getenv("INGEST_API_KEY", "")).strip()
    if not resolved_key:
        raise RuntimeError("INGEST_API_KEY not found in backend/.env")

    if not auto_confirm:
        confirm = input_fn("\nType UPLOAD to upload these classifications: ")
        if confirm != "UPLOAD":
            print("Upload cancelled. No changes made.")
            return {"dry_run": False, "uploaded": False, "cancelled": True, "payload_summary": payload}

    report = upload_batches(
        batches=payload["batches"],
        api_key=resolved_key,
        api_url=api_url,
        post_fn=post_fn,
    )

    print("\n========== UPLOAD COMPLETE ==========")
    print("Total received:", report["received"])
    print("Total updated:", report["updated"])
    print("Total failed:", report["failed"])
    if report["errors"]:
        print("Errors:", json.dumps(report["errors"], indent=2))

    return {
        "dry_run": False,
        "uploaded": True,
        "payload_summary": payload,
        "upload_report": report,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Safely upload Layer B classifications to TokenTrail API.")
    parser.add_argument("--input", type=Path, default=PREDICTIONS_FILE, help="Layer A predictions JSON.")
    parser.add_argument("--batch-size", type=int, default=MAX_BATCH_SIZE, help="Batch size (1..500).")
    parser.add_argument("--limit", type=int, default=None, help="Upload at most N eligible records.")
    parser.add_argument("--dry-run", action="store_true", help="Preview payload without writing to DB.")
    parser.add_argument("--yes", action="store_true", help="Skip interactive UPLOAD prompt.")
    args = parser.parse_args()

    try:
        outcome = run_upload_workflow(
            predictions_file=args.input,
            batch_size=args.batch_size,
            limit=args.limit,
            dry_run=args.dry_run,
            auto_confirm=args.yes,
        )
        upload_report = outcome.get("upload_report") or {}
        if upload_report.get("failed", 0) > 0:
            sys.exit(1)
    except Exception as exc:
        print(f"UPLOAD ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
