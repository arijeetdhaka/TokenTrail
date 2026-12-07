"""Unified TokenTrail NLP Pipeline orchestrator."""
import time
from typing import Callable, Literal

from app.schemas.nlp import (
    CategoryPrediction,
    ClassificationResult,
    ContentAnalysis,
    KeyInformation,
    NLPPipelineResult,
    RelevanceResult,
    SummaryResult,
)
from pipeline.content_analysis import analyze_content
from pipeline.decision import DecisionConfig, run_decision_policy
from pipeline.information_extraction import extract_key_information
from pipeline.keyword_extraction import extract_keywords
from pipeline.preprocessing import clean_text
from pipeline.summarization import summarize_with_provenance


def run_nlp_pipeline(
    title: str | None,
    text: str | None,
    article_id: int | str | None = None,
    content_source: Literal["full_text", "rss_snippet", "title_only", "missing"] | None = None,
    config: DecisionConfig | None = None,
    zeroshot_rel_fn: Callable | None = None,
    zeroshot_cat_fn: Callable | None = None,
) -> NLPPipelineResult:
    """Run the complete validated NLP pipeline on a single article."""
    t_start = time.perf_counter()

    cleaned_title = clean_text(title)
    cleaned_body = clean_text(text)

    if content_source is None:
        if not cleaned_title and not cleaned_body:
            inferred_source: Literal["full_text", "rss_snippet", "title_only", "missing"] = "missing"
        elif not cleaned_body:
            inferred_source = "title_only"
        elif len(cleaned_body) > 600 and not cleaned_body.endswith("..."):
            inferred_source = "full_text"
        else:
            inferred_source = "rss_snippet"
    else:
        inferred_source = content_source

    decision = run_decision_policy(
        title=cleaned_title,
        body=cleaned_body,
        config=config,
        zeroshot_rel_fn=zeroshot_rel_fn,
        zeroshot_cat_fn=zeroshot_cat_fn,
    )

    # Summarization, Keywords, KIE only run for non-rejected / non-empty content
    if decision.processing_status in {"rejected", "insufficient_content", "failed"}:
        summary_data = {
            "text": "",
            "source": inferred_source if inferred_source != "title_only" else "missing",
            "method": "none",
            "sentence_count": 0,
            "limitation_note": (
                f"Skipped summarization because processing status is '{decision.processing_status}'."
            ),
        }
        keywords: list[str] = []
        kie_data = extract_key_information("", "", categories=[])
    else:
        summary_data = summarize_with_provenance(
            cleaned_title,
            cleaned_body,
            content_source=inferred_source,
            max_sentences=3,
        )
        keywords = extract_keywords(cleaned_title, cleaned_body, top_n=8)
        cat_names = [c["category"] for c in decision.categories]
        kie_data = extract_key_information(cleaned_title, cleaned_body, categories=cat_names)

    analysis_data = analyze_content(
        title=cleaned_title,
        text=cleaned_body,
        content_source=inferred_source,
        processing_status=decision.processing_status,
        categories=[c["category"] for c in decision.categories],
        key_info=kie_data,
        fallback_used=decision.fallback_used,
        fallback_reason=decision.fallback_reason,
    )

    elapsed_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
    combined_cleaned = f"{cleaned_title} {cleaned_body}".strip()

    return NLPPipelineResult(
        article_id=article_id,
        processing_status=decision.processing_status,
        content_source=inferred_source,
        cleaned_text=combined_cleaned,
        relevance=RelevanceResult(
            status=decision.relevance_status,
            score=decision.relevance_score,
            method=decision.relevance_method,
            rejection_reason=decision.rejection_reason,
        ),
        classification=ClassificationResult(
            categories=[CategoryPrediction(**c) for c in decision.categories],
            model_name=decision.model_name,
            model_version=decision.model_version,
            decision_method=decision.decision_method,
            fallback_used=decision.fallback_used,
            fallback_reason=decision.fallback_reason,
            disagreement_detected=decision.disagreement_detected,
            baseline_candidates=decision.baseline_candidates,
            zeroshot_candidates=decision.zeroshot_candidates,
        ),
        summary=SummaryResult(**summary_data),
        keywords=keywords,
        key_information=KeyInformation(**kie_data),
        content_analysis=ContentAnalysis(**analysis_data),
        processing_duration_ms=elapsed_ms,
        errors=decision.errors,
    )


def process_article(title: str, text: str, **kwargs) -> dict:
    """Backward-compatible wrapper returning structured NLP fields as a dict."""
    result = run_nlp_pipeline(title=title, text=text, **kwargs)
    return {
        "cleaned_text": result.cleaned_text,
        "processing_status": result.processing_status,
        "categories": [
            {"category": c.category, "confidence": c.confidence}
            for c in result.classification.categories
        ],
        "keywords": result.keywords,
        "summary": result.summary.text,
        "nlp_result": result.model_dump(mode="json"),
    }
