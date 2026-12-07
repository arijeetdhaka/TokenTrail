"""Strategy 4 Decision Engine: Content Validation + Relevance Gate + Hybrid Classification."""
from dataclasses import dataclass, field
import re
from typing import Callable

from pipeline.classification import predict_baseline_scores
from pipeline.zeroshot import (
    ZEROSHOT_MODEL_NAME,
    score_categories_zeroshot,
    score_relevance_zeroshot,
)

VALID_CATEGORIES = (
    "AI News",
    "Machine Learning",
    "Deep Learning",
    "Generative AI",
    "Large Language Models",
    "AI Agents",
    "Research and Breakthroughs",
    "Open Source AI",
    "AI Tools and Frameworks",
    "Computer Vision",
    "Natural Language Processing",
    "Robotics",
    "AI Companies and Industry",
    "Model Releases and Updates",
)

PLACEHOLDER_VALUES = {"string", "null", "none", "test", "untitled", "n/a", "na"}

# High-precision AI domain signal terms used ONLY as supporting evidence
# (e.g. when zero-shot is unavailable or when distinguishing "ChatGPT for Sales" from weather).
AI_DOMAIN_PATTERN = re.compile(
    r"\b("
    r"ai|artificial intelligence|machine learning|deep learning|neural network(?:s)?|"
    r"llm(?:s)?|large language model(?:s)?|gpt(?:-[0-9.]+)?|chatgpt|openai|gemini|"
    r"deepmind|anthropic|claude|llama|mistral|codex|sora|dall-e|diffusion|"
    r"transformer(?:s)?|reinforcement learning|generative ai|computer vision|"
    r"natural language processing|nlp|ai agent(?:s)?|agentic|rag|fine-tuning|"
    r"embedding(?:s)?|hugging ?face|tensorflow|pytorch|open[- ]weight|robotics|robot"
    r")\b",
    re.IGNORECASE,
)

# Empirically grounded operating thresholds from Step 2 benchmark
RELEVANCE_REJECT_THRESHOLD = 0.50
RELEVANCE_ACCEPT_THRESHOLD = 0.55
ZS_MIN_CATEGORY_SIGNAL = 0.35
ZS_CATEGORY_THRESHOLD = 0.50
ZS_HIGH_CONF_THRESHOLD = 0.65
BASE_HYBRID_THRESHOLD = 0.45
BASE_FALLBACK_THRESHOLD = 0.52
DISAGREEMENT_SCORE_THRESHOLD = 0.50


@dataclass
class DecisionConfig:
    enable_zeroshot: bool = True
    zeroshot_local_only: bool = False
    relevance_reject_threshold: float = RELEVANCE_REJECT_THRESHOLD
    relevance_accept_threshold: float = RELEVANCE_ACCEPT_THRESHOLD
    zs_min_category_signal: float = ZS_MIN_CATEGORY_SIGNAL
    zs_category_threshold: float = ZS_CATEGORY_THRESHOLD
    base_hybrid_threshold: float = BASE_HYBRID_THRESHOLD
    base_fallback_threshold: float = BASE_FALLBACK_THRESHOLD


@dataclass
class DecisionOutcome:
    processing_status: str  # completed | rejected | needs_review | insufficient_content | failed
    relevance_status: str  # relevant | irrelevant | insufficient_content | uncertain
    relevance_score: float | None
    relevance_method: str
    rejection_reason: str | None
    categories: list[dict] = field(default_factory=list)
    model_name: str = "hybrid_strategy4"
    model_version: str = "1.0.0"
    decision_method: str = ""
    fallback_used: bool = False
    fallback_reason: str | None = None
    disagreement_detected: bool = False
    baseline_candidates: dict[str, float] = field(default_factory=dict)
    zeroshot_candidates: dict[str, float] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def validate_article_content(title: str, body: str) -> tuple[bool, str | None]:
    """Validate whether enough non-placeholder text exists for NLP analysis."""
    t = (title or "").strip()
    b = (body or "").strip()

    if not t and not b:
        return False, "empty_title_and_body"
    if t.lower() in PLACEHOLDER_VALUES and (not b or b.lower() in PLACEHOLDER_VALUES):
        return False, "placeholder_content"
    if not t:
        return False, "missing_title"
    if t.lower() in PLACEHOLDER_VALUES:
        return False, "placeholder_title"

    combined = f"{t} {b}".strip()
    if len(combined) < 12 or len(combined.split()) < 2:
        return False, "text_too_short"

    return True, None


def has_ai_domain_signal(text: str) -> bool:
    """Return True if text explicitly mentions core AI/ML domain terminology."""
    return bool(AI_DOMAIN_PATTERN.search(text or ""))


def _detect_disagreement(
    base_scores: dict[str, float],
    zs_scores: dict[str, float],
) -> bool:
    """Detect when baseline and zero-shot both make confident, disjoint predictions."""
    if not base_scores or not zs_scores:
        return False
    base_top_set = {
        cat for cat, sc in base_scores.items() if sc >= DISAGREEMENT_SCORE_THRESHOLD
    }
    zs_top_set = {
        cat for cat, sc in zs_scores.items() if sc >= DISAGREEMENT_SCORE_THRESHOLD
    }
    if not base_top_set or not zs_top_set:
        return False
    return len(base_top_set & zs_top_set) == 0


def run_decision_policy(
    title: str,
    body: str,
    config: DecisionConfig | None = None,
    baseline_fn: Callable[[str, str], dict[str, float]] = predict_baseline_scores,
    zeroshot_rel_fn: Callable | None = None,
    zeroshot_cat_fn: Callable | None = None,
) -> DecisionOutcome:
    """Execute Strategy 4: Validate -> Relevance Gate -> Hybrid Classify -> Safe Fallback."""
    cfg = config or DecisionConfig()
    title_clean = (title or "").strip()
    body_clean = (body or "").strip()
    combined = f"{title_clean}. {body_clean}".strip(". ") if body_clean else title_clean

    # Stage 2: Content validation before any ML model runs
    is_valid, invalid_reason = validate_article_content(title_clean, body_clean)
    if not is_valid:
        return DecisionOutcome(
            processing_status="insufficient_content",
            relevance_status="insufficient_content",
            relevance_score=None,
            relevance_method="rule_validation",
            rejection_reason=invalid_reason,
            model_name="none",
            decision_method="content_validation_gate",
        )

    errors: list[str] = []
    ai_lexical_signal = has_ai_domain_signal(combined)

    # Baseline inference (fast TF-IDF + LogisticRegression)
    base_scores: dict[str, float] = {}
    base_failed = False
    try:
        base_scores = baseline_fn(title_clean, body_clean)
    except Exception as exc:
        base_failed = True
        errors.append(f"baseline_error: {type(exc).__name__}: {exc}")

    # Zero-shot relevance check (if enabled)
    zs_rel_score: float | None = None
    zs_rel_err: str | None = None
    if cfg.enable_zeroshot:
        if zeroshot_rel_fn is not None:
            try:
                zs_rel_score, zs_rel_err = zeroshot_rel_fn(combined)
            except Exception as exc:
                zs_rel_score, zs_rel_err = None, f"{type(exc).__name__}: {exc}"
        else:
            zs_rel_score, zs_rel_err = score_relevance_zeroshot(
                combined, local_files_only=cfg.zeroshot_local_only
            )
        if zs_rel_err:
            errors.append(f"zeroshot_relevance_unavailable: {zs_rel_err}")

    # Branch 1: Zero-shot unavailable -> Safe Fallback Mode (never blindly accept irrelevant content)
    if zs_rel_score is None:
        if base_failed:
            return DecisionOutcome(
                processing_status="failed",
                relevance_status="uncertain",
                relevance_score=None,
                relevance_method="unavailable",
                rejection_reason=None,
                model_name="none",
                decision_method="all_models_failed",
                fallback_used=True,
                fallback_reason="both_models_unavailable",
                errors=errors,
            )

        fallback_reason = (
            "zeroshot_disabled" if not cfg.enable_zeroshot else "zeroshot_unavailable"
        )
        base_max = max(base_scores.values(), default=0.0)

        # Without zero-shot, reject if there is NO AI domain signal in the text
        if not ai_lexical_signal:
            return DecisionOutcome(
                processing_status="rejected",
                relevance_status="irrelevant",
                relevance_score=None,
                relevance_method="lexical_fallback_gate",
                rejection_reason="no_ai_domain_signal_in_fallback",
                model_name="tfidf_logreg_baseline",
                decision_method="baseline_fallback_rejected",
                fallback_used=True,
                fallback_reason=fallback_reason,
                baseline_candidates=base_scores,
                errors=errors,
            )

        selected = [
            {
                "category": cat,
                "confidence": score,
                "source_model": "baseline",
            }
            for cat, score in sorted(base_scores.items(), key=lambda x: x[1], reverse=True)
            if score >= cfg.base_fallback_threshold and cat in VALID_CATEGORIES
        ]
        if not selected:
            return DecisionOutcome(
                processing_status="needs_review",
                relevance_status="relevant",
                relevance_score=None,
                relevance_method="lexical_fallback_gate",
                rejection_reason=None,
                model_name="tfidf_logreg_baseline",
                decision_method="baseline_fallback_uncertain",
                fallback_used=True,
                fallback_reason=f"{fallback_reason}_low_confidence_max_{base_max:.2f}",
                baseline_candidates=base_scores,
                errors=errors,
            )

        return DecisionOutcome(
            processing_status="completed",
            relevance_status="relevant",
            relevance_score=None,
            relevance_method="lexical_fallback_gate",
            rejection_reason=None,
            categories=selected,
            model_name="tfidf_logreg_baseline",
            decision_method="baseline_fallback_accepted",
            fallback_used=True,
            fallback_reason=fallback_reason,
            baseline_candidates=base_scores,
            errors=errors,
        )

    # Branch 2: Zero-shot Relevance Gate hard rejection (< 0.50)
    if zs_rel_score < cfg.relevance_reject_threshold and not (
        ai_lexical_signal and zs_rel_score >= 0.40 and max(base_scores.values(), default=0.0) >= 0.50
    ):
        return DecisionOutcome(
            processing_status="rejected",
            relevance_status="irrelevant",
            relevance_score=zs_rel_score,
            relevance_method=ZEROSHOT_MODEL_NAME,
            rejection_reason=f"low_ai_relevance_score_{zs_rel_score:.3f}",
            model_name=ZEROSHOT_MODEL_NAME,
            decision_method="zeroshot_relevance_rejected",
            baseline_candidates=base_scores,
            errors=errors,
        )

    # Run 13-category zero-shot scoring on relevance candidates
    zs_scores: dict[str, float] | None = None
    zs_cat_err: str | None = None
    if zeroshot_cat_fn is not None:
        try:
            zs_scores, zs_cat_err = zeroshot_cat_fn(combined)
        except Exception as exc:
            zs_scores, zs_cat_err = None, f"{type(exc).__name__}: {exc}"
    else:
        zs_scores, zs_cat_err = score_categories_zeroshot(
            combined, local_files_only=cfg.zeroshot_local_only
        )

    if zs_cat_err or zs_scores is None:
        errors.append(f"zeroshot_classification_error: {zs_cat_err or 'empty_result'}")
        # Graceful fallback to baseline if AI signal exists
        if not base_failed and ai_lexical_signal:
            selected = [
                {"category": cat, "confidence": sc, "source_model": "baseline"}
                for cat, sc in sorted(base_scores.items(), key=lambda x: x[1], reverse=True)
                if sc >= cfg.base_fallback_threshold and cat in VALID_CATEGORIES
            ]
            status = "completed" if selected else "needs_review"
            return DecisionOutcome(
                processing_status=status,
                relevance_status="relevant",
                relevance_score=zs_rel_score,
                relevance_method=ZEROSHOT_MODEL_NAME,
                rejection_reason=None,
                categories=selected,
                model_name="tfidf_logreg_baseline",
                decision_method="baseline_fallback_after_zs_cat_error",
                fallback_used=True,
                fallback_reason="zeroshot_category_inference_failed",
                baseline_candidates=base_scores,
                errors=errors,
            )
        return DecisionOutcome(
            processing_status="failed" if base_failed else "needs_review",
            relevance_status="uncertain",
            relevance_score=zs_rel_score,
            relevance_method=ZEROSHOT_MODEL_NAME,
            rejection_reason=None,
            model_name=ZEROSHOT_MODEL_NAME,
            decision_method="zeroshot_cat_error_safe_hold",
            fallback_used=True,
            fallback_reason="zeroshot_category_inference_failed",
            baseline_candidates=base_scores,
            errors=errors,
        )

    zs_max = max(zs_scores.values(), default=0.0)
    base_max = max(base_scores.values(), default=0.0)

    # Gate check combining relevance softmax + max category entailment + domain cue
    # Eliminates weather/sports/parks false positives that passed softmax > 0.50 with zs_max < 0.20
    if zs_max < cfg.zs_min_category_signal and not ai_lexical_signal:
        return DecisionOutcome(
            processing_status="rejected",
            relevance_status="irrelevant",
            relevance_score=zs_rel_score,
            relevance_method=f"{ZEROSHOT_MODEL_NAME}+category_entailment",
            rejection_reason=f"no_category_or_ai_signal_zsmax_{zs_max:.3f}",
            model_name=ZEROSHOT_MODEL_NAME,
            decision_method="zeroshot_category_gate_rejected",
            baseline_candidates=base_scores,
            zeroshot_candidates=zs_scores,
            errors=errors,
        )

    if zs_rel_score < cfg.relevance_accept_threshold and zs_max < cfg.zs_category_threshold:
        return DecisionOutcome(
            processing_status="needs_review" if ai_lexical_signal else "rejected",
            relevance_status="uncertain" if ai_lexical_signal else "irrelevant",
            relevance_score=zs_rel_score,
            relevance_method=ZEROSHOT_MODEL_NAME,
            rejection_reason=None if ai_lexical_signal else f"borderline_relevance_{zs_rel_score:.3f}",
            model_name=ZEROSHOT_MODEL_NAME,
            decision_method="borderline_relevance_hold",
            baseline_candidates=base_scores,
            zeroshot_candidates=zs_scores,
            errors=errors,
        )

    # Stage 7: Hybrid Multi-Label Category Assignment
    disagreement = _detect_disagreement(base_scores, zs_scores)
    selected_map: dict[str, dict] = {}

    for cat in VALID_CATEGORIES:
        if cat == "AI News":
            continue
        b_sc = base_scores.get(cat, 0.0)
        z_sc = zs_scores.get(cat, 0.0)

        b_hit = b_sc >= cfg.base_hybrid_threshold
        z_hit = z_sc >= cfg.zs_category_threshold

        if b_hit and z_hit:
            selected_map[cat] = {
                "category": cat,
                "confidence": round(max(b_sc, z_sc), 4),
                "source_model": "hybrid",
            }
        elif z_hit:
            selected_map[cat] = {
                "category": cat,
                "confidence": round(z_sc, 4),
                "source_model": "zeroshot",
            }
        elif b_hit and (zs_max >= cfg.zs_min_category_signal or ai_lexical_signal):
            selected_map[cat] = {
                "category": cat,
                "confidence": round(b_sc, 4),
                "source_model": "baseline",
            }

    selected = sorted(selected_map.values(), key=lambda x: x["confidence"], reverse=True)

    # Never force a category if neither model meets confidence threshold
    if not selected:
        return DecisionOutcome(
            processing_status="needs_review",
            relevance_status="relevant",
            relevance_score=zs_rel_score,
            relevance_method=ZEROSHOT_MODEL_NAME,
            rejection_reason=None,
            model_name=f"tfidf_logreg + {ZEROSHOT_MODEL_NAME}",
            decision_method="relevant_but_uncertain_categories",
            fallback_used=True,
            fallback_reason=f"no_category_above_threshold_zsmax_{zs_max:.2f}_basemax_{base_max:.2f}",
            disagreement_detected=disagreement,
            baseline_candidates=base_scores,
            zeroshot_candidates=zs_scores,
            errors=errors,
        )

    return DecisionOutcome(
        processing_status="completed",
        relevance_status="relevant",
        relevance_score=zs_rel_score,
        relevance_method=ZEROSHOT_MODEL_NAME,
        rejection_reason=None,
        categories=selected,
        model_name=f"tfidf_logreg + {ZEROSHOT_MODEL_NAME}",
        decision_method="strategy4_hybrid_union",
        fallback_used=False,
        disagreement_detected=disagreement,
        baseline_candidates=base_scores,
        zeroshot_candidates=zs_scores,
        errors=errors,
    )
