"""Tests for Two-Layer NLP Output (Layer A) and Safe DB Adapter/Upload (Layer B)."""
import copy
import json
from pathlib import Path

from pipeline.decision import DecisionConfig
from pipeline.prepare_classification_payload import (
    build_db_payload_from_predictions,
    map_nlp_record_to_db,
)
from pipeline.run_live_nlp import process_single_article_record, run_batch
from pipeline.upload_unclassified_classifications import run_upload_workflow, upload_batches
from pipeline.verify_test_articles import verify_persisted_articles


CATEGORY_MAP = {
    "large language models": 5,
    "generative ai": 4,
    "model releases and updates": 14,
    "research and breakthroughs": 7,
    "ai agents": 6,
    "ai tools and frameworks": 9,
}

TOPIC_MAP = {
    "llms": 17,
    "agent-architectures": 24,
    "tool-calling": 25,
    "rag": 21,
}


def _fake_response(status_code: int, payload: dict):
    class _Resp:
        def __init__(self):
            self.status_code = status_code

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self):
            return payload

    return _Resp()


def test_layer_a_preserves_all_five_statuses_and_full_outputs(monkeypatch):
    articles = [
        {
            "id": 101,
            "title": "OpenAI introduces AgentKit for LLM tool calling",
            "summary": "AgentKit helps developers build autonomous AI agents with RAG and tool calling workflows.",
        },
        {
            "id": 102,
            "title": "Premier League weekend match results",
            "summary": "Arsenal defeated Chelsea 2-1 after two late second-half goals.",
        },
        {
            "id": 103,
            "title": "New AI research note from lab",
            "summary": "An AI research team shared brief remarks on upcoming experiments.",
        },
        {
            "id": 104,
            "title": "string",
            "summary": "string",
        },
        {
            "id": 105,
            "title": "Broken pipeline case",
            "summary": "Valid text that triggers an unexpected exception in test.",
        },
    ]

    def _rel_fn(text: str):
        if "Premier League" in text:
            return 0.22, None
        return 0.94, None

    def _cat_fn(text: str):
        if "AgentKit" in text:
            return {
                "AI Agents": 0.91,
                "AI Tools and Frameworks": 0.78,
                "Large Language Models": 0.85,
            }, None
        if "research note" in text:
            return {"Research and Breakthroughs": 0.30}, None
        return {"Research and Breakthroughs": 0.05}, None

    # Trigger an unexpected exception only for article 105 to verify 'failed' record retention
    import pipeline.run_live_nlp as run_mod

    orig_run_nlp = run_mod.run_nlp_pipeline

    def _patched_run_nlp(*, title, text, article_id=None, **kwargs):
        if article_id == 105:
            raise RuntimeError("simulated unexpected failure")
        return orig_run_nlp(title=title, text=text, article_id=article_id, **kwargs)

    monkeypatch.setattr(run_mod, "run_nlp_pipeline", _patched_run_nlp)

    # Also ensure baseline does not promote article 103 above threshold
    cfg = DecisionConfig(base_hybrid_threshold=0.95)
    records, status_counts, _ = run_batch(
        articles,
        config=cfg,
        zeroshot_rel_fn=_rel_fn,
        zeroshot_cat_fn=_cat_fn,
        progress_every=0,
    )

    assert len(records) == 5
    assert dict(status_counts) == {
        "completed": 1,
        "rejected": 1,
        "needs_review": 1,
        "insufficient_content": 1,
        "failed": 1,
    }

    by_id = {r["article_id"]: r for r in records}

    # Relevant hybrid article retains all 14 NLP dimensions
    rel = by_id[101]
    assert rel["processing_status"] == "completed"
    assert rel["relevance"]["score"] == 0.94
    assert rel["classification"]["baseline_candidates"]
    assert rel["classification"]["zeroshot_candidates"]
    assert len(rel["categories"]) >= 2
    assert rel["keywords"]
    assert "AgentKit" in rel["key_information"]["models_or_tools"]
    assert rel["content_analysis"]["technical_depth"] is not None
    assert rel["summary"]["text"]
    assert rel["topics"]
    assert rel["takeaways"]

    # Rejected article remains visible with rejection reason and zero categories
    rej = by_id[102]
    assert rej["processing_status"] == "rejected"
    assert rej["relevance"]["status"] == "irrelevant"
    assert rej["relevance"]["rejection_reason"]
    assert rej["categories"] == []
    assert rej["classification"]["baseline_candidates"]

    # Failed article remains visible with error details
    failed = by_id[105]
    assert failed["processing_status"] == "failed"
    assert failed["categories"] == []
    assert "simulated unexpected failure" in failed["errors"][0]


def test_layer_a_preserves_fallback_predictions_and_flags():
    article = {
        "id": 201,
        "title": "OpenAI releases a new GPT model",
        "summary": "The new generative AI model improves language generation.",
    }
    record = process_single_article_record(
        article,
        config=DecisionConfig(enable_zeroshot=True),
        zeroshot_rel_fn=lambda _t: (None, "RuntimeError: zero-shot unavailable"),
    )
    assert record["processing_status"] in {"completed", "needs_review"}
    assert record["classification"]["fallback_used"] is True
    assert record["classification"]["fallback_reason"] == "zeroshot_unavailable"
    assert record["classification"]["baseline_candidates"]
    assert record["errors"]


def test_db_mapping_does_not_mutate_layer_a_or_emit_empty_arrays():
    layer_a = [
        {
            "article_id": 301,
            "title": "OpenAI launches GPT-5",
            "processing_status": "completed",
            "categories": [
                {"category": "Large Language Models", "confidence": 0.91, "source_model": "hybrid"},
                {"category": "Model Releases and Updates", "confidence": 0.82, "source_model": "zeroshot"},
            ],
            "classification": {
                "fallback_used": False,
                "baseline_candidates": {"Large Language Models": 0.65},
                "zeroshot_candidates": {"Large Language Models": 0.91},
            },
            "keywords": ["gpt-5", "openai"],
            "topics": [],  # Empty in Layer A -> MUST be omitted from Layer B DB record
            "takeaways": [],  # Empty in Layer A -> MUST be omitted from Layer B DB record
        },
        {
            "article_id": 302,
            "title": "Premier League weekend match results",
            "processing_status": "rejected",
            "relevance": {"status": "irrelevant", "score": 0.2, "rejection_reason": "low_ai_relevance"},
            "categories": [],
        },
        {
            "article_id": 303,
            "title": "string",
            "processing_status": "insufficient_content",
            "categories": [],
        },
        {
            "article_id": 304,
            "title": "Needs review article",
            "processing_status": "needs_review",
            "categories": [],
        },
        {
            "article_id": 305,
            "title": "Failed article",
            "processing_status": "failed",
            "categories": [],
        },
    ]
    original_snapshot = copy.deepcopy(layer_a)

    payload = build_db_payload_from_predictions(
        predictions=layer_a,
        category_map=CATEGORY_MAP,
        topic_map=TOPIC_MAP,
        batch_size=2,
    )

    # Layer A input was NOT altered
    assert layer_a == original_snapshot

    # Only eligible completed article (301) is mapped; rejected/insufficient/needs_review/failed are skipped
    assert payload["eligible_count"] == 1
    assert payload["skipped_counts"] == {
        "status_rejected": 1,
        "status_insufficient_content": 1,
        "status_needs_review": 1,
        "status_failed": 1,
    }

    db_rec = payload["batches"][0]["results"][0]
    assert db_rec["article_id"] == 301
    assert len(db_rec["categories"]) == 2
    # Empty arrays are NOT emitted so existing DB topics/takeaways are never cleared
    assert "topics" not in db_rec
    assert "takeaways" not in db_rec


def test_db_mapping_includes_matched_topics_and_takeaways_when_present():
    record = {
        "article_id": 401,
        "title": "Building RAG Agents",
        "processing_status": "completed",
        "categories": [{"category": "AI Agents", "confidence": 0.88, "source_model": "hybrid"}],
        "topics": [{"slug": "rag", "relevance": 0.85}, {"slug": "unknown-slug", "relevance": 0.7}],
        "takeaways": ["RAG agents reduce hallucinations.", "  "],
    }
    mapped, reason = map_nlp_record_to_db(record, category_map=CATEGORY_MAP, topic_map=TOPIC_MAP)
    assert reason is None
    assert mapped == {
        "article_id": 401,
        "categories": [{"category_id": 6, "confidence": 0.88}],
        "topics": [{"topic_id": 21, "relevance": 0.85}],
        "takeaways": ["RAG agents reduce hallucinations."],
    }


def test_dry_run_makes_zero_post_requests(tmp_path: Path):
    pred_file = tmp_path / "preds.json"
    pred_file.write_text(
        json.dumps(
            [
                {
                    "article_id": 501,
                    "title": "OpenAI launches GPT-5",
                    "processing_status": "completed",
                    "categories": [{"category": "Large Language Models", "confidence": 0.9}],
                }
            ]
        ),
        encoding="utf-8",
    )

    post_calls = []

    def _post_spy(*args, **kwargs):
        post_calls.append((args, kwargs))
        return _fake_response(200, {"received": 1, "updated": 1, "failed": 0, "errors": []})

    outcome = run_upload_workflow(
        predictions_file=pred_file,
        dry_run=True,
        reference_fn=lambda _u: (CATEGORY_MAP, TOPIC_MAP),
        post_fn=_post_spy,
    )

    assert outcome["dry_run"] is True
    assert outcome["uploaded"] is False
    assert post_calls == []


def test_upload_and_verification_error_reporting():
    batches = [
        {"results": [{"article_id": 601, "categories": [{"category_id": 5, "confidence": 0.9}]}]},
        {"results": [{"article_id": 602, "categories": [{"category_id": 5, "confidence": 0.9}]}]},
    ]

    call_count = 0

    def _failing_post(_url, **_kwargs):
        nonlocal call_count
        call_count += 1
        return _fake_response(
            200,
            {
                "received": 1,
                "updated": 0,
                "failed": 1,
                "errors": [{"article_id": 601, "reason": "article not found"}],
            },
        )

    report = upload_batches(batches=batches, api_key="test-key", post_fn=_failing_post)
    assert call_count == 1  # Stopped after first failing batch
    assert report["failed"] == 1
    assert report["errors"] == [{"article_id": 601, "reason": "article not found"}]

    # Verification reports missing persisted categories clearly
    def _mock_get(url, **_kwargs):
        if url.endswith("/articles"):
            return _fake_response(200, {"total": 10})
        return _fake_response(
            200,
            {
                "id": 601,
                "title": "Test Article",
                "categories": [],  # Missing expected category
                "topics": [],
                "takeaways": None,
            },
        )

    ver = verify_persisted_articles(
        targets=[(601, {"Large Language Models"})],
        get_fn=_mock_get,
    )
    assert ver["checked"] == 1
    assert ver["matched"] == 0
    assert len(ver["failures"]) == 1
    assert "missing_categories" in ver["failures"][0]["error"]
