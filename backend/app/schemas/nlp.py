"""Versioned Pydantic schemas for TokenTrail's structured NLP pipeline output."""
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, model_validator

NLP_SCHEMA_VERSION = "1.0.0"
NLP_PIPELINE_VERSION = "strategy4-v1.0"


class CategoryPrediction(BaseModel):
    category: str
    confidence: float = Field(ge=0.0, le=1.0)
    source_model: Literal["baseline", "zeroshot", "hybrid"]


class RelevanceResult(BaseModel):
    status: Literal["relevant", "irrelevant", "insufficient_content", "uncertain"]
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    method: str
    rejection_reason: str | None = None


class ClassificationResult(BaseModel):
    categories: list[CategoryPrediction] = Field(default_factory=list)
    model_name: str
    model_version: str
    decision_method: str
    fallback_used: bool = False
    fallback_reason: str | None = None
    disagreement_detected: bool = False
    baseline_candidates: dict[str, float] = Field(default_factory=dict)
    zeroshot_candidates: dict[str, float] = Field(default_factory=dict)


class SummaryResult(BaseModel):
    text: str
    source: Literal["full_text", "rss_snippet", "title_only", "missing"]
    method: Literal["extractive_tfidf", "rss_passthrough", "title_only", "none"]
    sentence_count: int = Field(ge=0)
    limitation_note: str | None = None


class EvidenceSpan(BaseModel):
    field: str
    quote: str


class KeyInformation(BaseModel):
    main_topic: str | None = None
    article_type: Literal[
        "model_release",
        "research_paper",
        "product_update",
        "tool_or_framework",
        "industry_partnership",
        "safety_and_policy",
        "benchmark_or_eval",
        "case_study",
        "general_ai_update",
    ] | None = None
    organizations: list[str] = Field(default_factory=list)
    models_or_tools: list[str] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)
    use_cases: list[str] = Field(default_factory=list)
    key_developments: list[str] = Field(default_factory=list)
    dates_mentioned: list[str] = Field(default_factory=list)
    evidence_spans: list[EvidenceSpan] = Field(default_factory=list)


class ContentAnalysis(BaseModel):
    main_theme: str | None = None
    content_scope: Literal["full_text", "rss_snippet", "title_only", "insufficient"]
    technical_depth: Literal[
        "research",
        "developer",
        "executive_or_product",
        "general",
    ] | None = None
    audience_relevance: list[str] = Field(default_factory=list)
    technology_focus: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class NLPPipelineResult(BaseModel):
    schema_version: str = NLP_SCHEMA_VERSION
    nlp_version: str = NLP_PIPELINE_VERSION
    article_id: int | str | None = None
    processing_status: Literal[
        "completed",
        "rejected",
        "needs_review",
        "insufficient_content",
        "failed",
    ]
    content_source: Literal["full_text", "rss_snippet", "title_only", "missing"]
    cleaned_text: str
    relevance: RelevanceResult
    classification: ClassificationResult
    summary: SummaryResult
    keywords: list[str] = Field(default_factory=list)
    key_information: KeyInformation = Field(default_factory=KeyInformation)
    content_analysis: ContentAnalysis
    processed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    processing_duration_ms: float = Field(ge=0.0)
    errors: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_consistency(self) -> "NLPPipelineResult":
        seen: set[str] = set()
        for pred in self.classification.categories:
            if pred.category in seen:
                raise ValueError(f"Duplicate category assignment: {pred.category}")
            seen.add(pred.category)

        if self.processing_status in {"rejected", "insufficient_content", "failed"}:
            if self.classification.categories:
                raise ValueError(
                    f"Status '{self.processing_status}' must not contain assigned categories"
                )

        if self.processing_status == "completed" and not self.classification.categories:
            raise ValueError("Status 'completed' must contain at least one category")

        return self
