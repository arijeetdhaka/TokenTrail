
"""Layer B Database Adapter: maps complete Layer A NLP results to /articles/classify/bulk.

Preserves Layer A NLP outputs untouched and strictly follows the existing database
schema and API contract (ClassificationIn: article_id, categories, topics, takeaways).
"""
import argparse
import copy
import json
import re
from collections import Counter
from pathlib import Path

import requests

BACKEND_DIR = Path(__file__).resolve().parent.parent

PREDICTIONS_FILE = BACKEND_DIR / "data" / "unclassified_nlp_predictions.json"
OUTPUT_FILE = BACKEND_DIR / "data" / "classification_payload.json"

BASE_URL = "https://tokentrail-api.onrender.com"
MAX_BATCH_SIZE = 500
PLACEHOLDER_TITLES = {"string", "null", "none", "test", "untitled", "n/a", "na"}

# Patterns aligned with the 35 seeded TokenTrail topics (slug -> regex patterns).
TOPIC_PATTERNS: dict[str, list[str]] = {
    "rag": [r"\brag\b", r"retrieval[- ]augmented", r"\bretriev"],
    "vector-databases": [
        r"vector (database|store|search|db)",
        r"\bpgvector\b",
        r"\bfaiss\b",
        r"\bpinecone\b",
        r"\bchroma\b",
        r"\bmilvus\b",
        r"\bweaviate\b",
        r"\bqdrant\b",
    ],
    "embeddings": [
        r"\bembed",
        r"sentence[- ]transformers?",
        r"\bminilm",
        r"\bbge\b",
        r"\be5\b",
        r"\bmpnet",
        r"\bgte\b",
        r"sentence similarity",
    ],
    "fine-tuning": [r"fine[- ]?tun", r"\blora\b", r"\bqlora\b", r"\bpeft\b", r"instruction[- ]tun"],
    "multi-agent-systems": [r"multi[- ]agent"],
    "tool-calling": [r"tool[- ]?(calling|use)", r"function[- ]calling", r"\bmcp\b"],
    "prompt-engineering": [r"\bprompt"],
    "multimodal-ai": [
        r"multi[- ]?modal",
        r"vision[- ]language",
        r"text[- ]to[- ](image|video|speech)",
        r"stable[- ]diffusion",
        r"\bsdxl\b",
        r"\bflux\b",
        r"\bdiffusion",
        r"\bclip\b",
        r"video generation",
    ],
    "llms": [
        r"\bllms?\b",
        r"large language model",
        r"language models?\b",
        r"\bgpt",
        r"\bllama",
        r"\bqwen",
        r"\bmistral",
        r"\bgemma",
        r"\bdeepseek",
        r"\bphi[- ]?\d",
        r"\bchatbot",
        r"\bchatgpt",
        r"\binstruct\b",
    ],
    "agent-architectures": [
        r"\bagents?\b",
        r"\bagentic",
        r"\blangchain",
        r"\blanggraph",
        r"\bautogen",
        r"\bcrewai",
        r"\bagentkit\b",
    ],
    "planning": [r"\bplanning\b", r"\bplanner"],
    "memory": [r"agent memory", r"long[- ]term memory"],
    "agentic-workflows": [r"\bworkflows?\b"],
    "reinforcement-learning": [r"reinforcement learning", r"\brl\b", r"\brlhf\b", r"\breward"],
    "robotics": [r"\brobot", r"\bdrones?\b", r"\buavs?\b", r"\bembodied", r"\bmanipulation"],
    "computer-vision": [
        r"computer vision",
        r"\bimage",
        r"\bvision\b",
        r"object detection",
        r"segmentation",
        r"\byolo",
        r"\bvideo\b",
        r"\bpixel",
        r"\bocr\b",
        r"\bresnet",
        r"\bvit\b",
        r"\btimm\b",
    ],
    "nlp": [
        r"\bnlp\b",
        r"natural language",
        r"text classification",
        r"sentiment",
        r"named entity",
        r"translation",
        r"summari[sz]",
        r"\bspeech\b",
        r"\bvoice\b",
        r"\bbert\b",
        r"\broberta",
        r"\bdeberta",
        r"\bdistilbert",
    ],
    "transformers": [r"\btransformers?\b", r"\battention\b", r"\bkv[- ]cache"],
    "cnns": [r"\bcnns?\b", r"convolutional", r"\bmobilenet", r"\bconvnext", r"\befficientnet"],
    "rnns": [r"\brnns?\b", r"recurrent", r"\blstm", r"\bgru\b"],
    "optimization": [r"gradient descent", r"\boptimi[sz]", r"\bsgd\b", r"\badam\b"],
    "neural-networks": [r"neural networks?", r"deep learning", r"\bpytorch\b", r"\btensorflow\b", r"\bkeras\b"],
    "mlops": [r"\bmlops\b", r"\bmlflow\b", r"\bkubeflow\b", r"model monitoring", r"experiment tracking"],
    "ai-deployment": [
        r"\bdeploy",
        r"\binference\b",
        r"\bserving\b",
        r"\bquantiz",
        r"\bonnx\b",
        r"\bvllm\b",
        r"\bgguf\b",
        r"\bon-device\b",
    ],
    "unsupervised-learning": [
        r"unsupervised",
        r"self[- ]supervised",
        r"anomaly detection",
        r"dimensionality reduction",
    ],
    "supervised-learning": [r"\bsupervised"],
    "clustering": [r"\bcluster"],
    "classification": [r"\bclassif"],
    "regression": [r"\bregression", r"\bforecast"],
    "model-evaluation": [r"\bbenchmark", r"\bevaluat"],
    "feature-engineering": [r"feature (engineering|selection|extraction)", r"\bpreprocess"],
    "statistics-and-probability": [r"\bstatistic", r"\bprobabilit", r"\bbayesian"],
    "mathematics-for-ai": [r"linear algebra", r"\bcalculus\b", r"\bmathemat"],
    "data-structures-and-algorithms": [r"data structures?", r"\balgorithms?\b", r"\bdsa\b"],
    "python-for-ai": [r"\bpython\b", r"\bnumpy\b", r"\bpandas\b", r"\bjupyter"],
}

_COMPILED_TOPIC_PATTERNS = {
    slug: [re.compile(pattern) for pattern in patterns]
    for slug, patterns in TOPIC_PATTERNS.items()
}


def extract_topics_from_nlp(
    title: str,
    cleaned_text: str,
    keywords: list[str] | None = None,
    technologies: list[str] | None = None,
    max_topics: int = 5,
) -> list[dict]:
    """Derive grounded topic matches (slug + relevance) from NLP evidence without guessing."""
    def _norm(value: str | None) -> str:
        return re.sub(r"[/_.-]", " ", (value or "").lower())

    title_norm = _norm(title)
    evidence_norm = " ".join(
        part
        for part in (
            _norm(cleaned_text),
            _norm(" ".join(keywords or [])),
            _norm(" ".join(technologies or [])),
        )
        if part
    )
    if not title_norm and not evidence_norm:
        return []

    scored: list[dict] = []
    for slug, patterns in _COMPILED_TOPIC_PATTERNS.items():
        title_hits = sum(1 for p in patterns if p.search(title_norm))
        body_hits = sum(1 for p in patterns if p.search(evidence_norm))
        raw_score = 2 * title_hits + body_hits
        if raw_score > 0:
            relevance = round(min(1.0, 0.55 + 0.15 * min(raw_score, 3)), 4)
            scored.append({"slug": slug, "relevance": relevance, "_raw": raw_score})

    scored.sort(key=lambda item: (-item["_raw"], -item["relevance"], item["slug"]))
    return [
        {"slug": item["slug"], "relevance": item["relevance"]}
        for item in scored[:max_topics]
    ]


def extract_takeaways_from_nlp(
    key_developments: list[str] | None = None,
    summary_text: str | None = None,
    max_items: int = 10,
) -> list[str]:
    """Build concise, non-empty takeaways from KIE developments or summary text."""
    candidates: list[str] = []
    seen: set[str] = set()

    for dev in key_developments or []:
        cleaned = (dev or "").strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            candidates.append(cleaned)

    if not candidates and summary_text:
        for sentence in re.split(r"(?<=[.!?])\s+", summary_text.strip()):
            cleaned = sentence.strip()
            if len(cleaned) >= 15 and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                candidates.append(cleaned)

    return candidates[:max_items]


def fetch_reference_maps(base_url: str = BASE_URL) -> tuple[dict[str, int], dict[str, int]]:
    """Fetch existing category and topic ID maps from the TokenTrail API."""
    cat_resp = requests.get(f"{base_url}/categories", timeout=60)
    cat_resp.raise_for_status()
    category_map = {
        item["name"].strip().lower(): int(item["id"])
        for item in cat_resp.json()
    }

    topic_resp = requests.get(f"{base_url}/topics", timeout=60)
    topic_resp.raise_for_status()
    topic_map = {
        item["slug"].strip().lower(): int(item["id"])
        for item in topic_resp.json()
    }
    return category_map, topic_map


def _get_categories_from_record(record: dict) -> list[dict]:
    if record.get("categories"):
        return record["categories"]
    classification = record.get("classification") or {}
    return classification.get("categories") or []


def _get_status_from_record(record: dict) -> str:
    return (record.get("processing_status") or "").strip().lower() or "completed"


def map_nlp_record_to_db(
    record: dict,
    category_map: dict[str, int],
    topic_map: dict[str, int] | None = None,
) -> tuple[dict | None, str | None]:
    """Map one Layer A NLP result into a Layer B ClassificationIn record without mutating input.

    Returns (db_record, skip_reason). Never emits empty lists for categories/topics/takeaways,
    because the backend interprets [] as clearing existing database rows.
    """
    article_id = record.get("article_id")
    title = (record.get("title") or "").strip()
    status = _get_status_from_record(record)

    if article_id is None:
        return None, "missing_article_id"

    if status in {"rejected", "insufficient_content", "failed", "needs_review"}:
        return None, f"status_{status}"

    if title.lower() in PLACEHOLDER_TITLES:
        return None, "placeholder_title"

    raw_categories = _get_categories_from_record(record)
    if not raw_categories:
        return None, "no_predicted_categories"

    cat_best: dict[int, float] = {}
    for pred in raw_categories:
        cat_name = (pred.get("category") or "").strip().lower()
        cat_id = category_map.get(cat_name)
        if cat_id is None:
            raise ValueError(f"Unknown category for article {article_id}: {pred.get('category')}")
        confidence = float(pred["confidence"])
        if not 0.0 <= confidence <= 1.0:
            raise ValueError(f"Invalid confidence for article {article_id}: {confidence}")
        if cat_id not in cat_best or confidence > cat_best[cat_id]:
            cat_best[cat_id] = confidence

    if not cat_best:
        return None, "no_mapped_categories"

    db_record: dict = {
        "article_id": int(article_id),
        "categories": [
            {"category_id": cid, "confidence": conf}
            for cid, conf in cat_best.items()
        ],
    }

    # Optional non-destructive topic mapping (omit field if empty so DB never clears existing topics)
    if topic_map:
        raw_topics = record.get("topics") or []
        topic_best: dict[int, float] = {}
        for t in raw_topics:
            slug = (t.get("slug") or "").strip().lower()
            tid = topic_map.get(slug)
            if tid is None:
                continue
            rel = float(t.get("relevance", 0.0))
            if 0.0 <= rel <= 1.0 and (tid not in topic_best or rel > topic_best[tid]):
                topic_best[tid] = rel
        if topic_best:
            db_record["topics"] = [
                {"topic_id": tid, "relevance": rel}
                for tid, rel in topic_best.items()
            ]

    # Optional non-destructive takeaways mapping (omit field if empty so DB never clears takeaways)
    raw_takeaways = record.get("takeaways")
    if raw_takeaways is None:
        kie = record.get("key_information") or {}
        summary_obj = record.get("summary") or {}
        raw_takeaways = extract_takeaways_from_nlp(
            key_developments=kie.get("key_developments"),
            summary_text=summary_obj.get("text") or record.get("generated_summary"),
        )
    cleaned_takeaways = [str(t).strip() for t in (raw_takeaways or []) if str(t).strip()][:10]
    if cleaned_takeaways:
        db_record["takeaways"] = cleaned_takeaways

    return db_record, None


def build_db_payload_from_predictions(
    predictions: list[dict],
    category_map: dict[str, int],
    topic_map: dict[str, int] | None = None,
    batch_size: int = MAX_BATCH_SIZE,
    limit: int | None = None,
) -> dict:
    """Build validated, batched DB payloads from Layer A predictions without altering inputs."""
    if not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise ValueError(f"batch_size must be between 1 and {MAX_BATCH_SIZE}")

    snapshot = copy.deepcopy(predictions)
    eligible: list[dict] = []
    skipped_counts: Counter = Counter()
    skipped_details: list[dict] = []
    seen_ids: set[int] = set()

    for record in snapshot:
        article_id = record.get("article_id")
        if article_id is not None and int(article_id) in seen_ids:
            skipped_counts["duplicate_article_id"] += 1
            skipped_details.append({"article_id": article_id, "reason": "duplicate_article_id"})
            continue

        db_record, skip_reason = map_nlp_record_to_db(
            record,
            category_map=category_map,
            topic_map=topic_map,
        )
        if skip_reason is not None or db_record is None:
            reason = skip_reason or "ineligible"
            skipped_counts[reason] += 1
            skipped_details.append({"article_id": article_id, "reason": reason})
            continue

        seen_ids.add(db_record["article_id"])
        eligible.append(db_record)
        if limit is not None and len(eligible) >= limit:
            break

    batches = [
        {"results": eligible[start : start + batch_size]}
        for start in range(0, len(eligible), batch_size)
    ]

    return {
        "total_input_records": len(snapshot),
        "eligible_count": len(eligible),
        "batch_size": batch_size,
        "batch_count": len(batches),
        "skipped_counts": dict(skipped_counts),
        "skipped_details": skipped_details,
        "batches": batches,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare Layer B DB payload from Layer A NLP predictions.")
    parser.add_argument("--input", type=Path, default=PREDICTIONS_FILE, help="Layer A predictions JSON.")
    parser.add_argument("--output", type=Path, default=OUTPUT_FILE, help="Layer B payload JSON.")
    parser.add_argument("--batch-size", type=int, default=MAX_BATCH_SIZE, help="Records per batch (1..500).")
    parser.add_argument("--limit", type=int, default=None, help="Limit eligible records included.")
    args = parser.parse_args()

    if not args.input.exists():
        raise FileNotFoundError(f"Predictions file not found: {args.input}")

    predictions = json.loads(args.input.read_text(encoding="utf-8"))
    category_map, topic_map = fetch_reference_maps(BASE_URL)
    payload = build_db_payload_from_predictions(
        predictions=predictions,
        category_map=category_map,
        topic_map=topic_map,
        batch_size=args.batch_size,
        limit=args.limit,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n===== PAYLOAD PREPARATION COMPLETE =====")
    print("Total Layer A records:", payload["total_input_records"])
    print("Eligible DB records:", payload["eligible_count"])
    print("Batches:", payload["batch_count"], f"(batch_size={payload['batch_size']})")
    print("Skipped summary:", payload["skipped_counts"])
    print("Payload saved:", args.output)


if __name__ == "__main__":
    main()

