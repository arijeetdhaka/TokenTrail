"""Optional, lazy, fail-safe zero-shot wrapper for valhalla/distilbart-mnli-12-3.

Designed to degrade cleanly when transformers/torch are absent (e.g., Render/CI)
or when local model loading/inference fails.
"""
from dataclasses import dataclass
import logging
from typing import Callable

logger = logging.getLogger(__name__)

ZEROSHOT_MODEL_NAME = "valhalla/distilbart-mnli-12-3"

RELEVANCE_POS = (
    "artificial intelligence, machine learning, neural networks, or AI models and tools"
)
RELEVANCE_NEG = (
    "general news unrelated to artificial intelligence such as weather, sports, cooking, finance, or databases"
)

# Valid TokenTrail content categories (mapped to exact DB category names)
CATEGORY_PROMPTS: dict[str, str] = {
    "Machine Learning": "machine learning algorithms, forecasting, tabular or statistical ML models",
    "Deep Learning": "deep neural networks, transformers, reinforcement learning, or training architectures",
    "Generative AI": "generative AI creating images, video, audio, or synthetic media",
    "Large Language Models": "large language models such as GPT, Gemini, Claude, or foundation text models",
    "AI Agents": "autonomous AI agents, coding agents, tool use, or multi-step agentic workflows",
    "Research and Breakthroughs": "scientific AI research paper, benchmark study, or novel technical discovery",
    "Open Source AI": "publicly released open-source code, open-weight model, or open dataset on GitHub",
    "AI Tools and Frameworks": "developer tools, SDKs, APIs, plugins, libraries, or software frameworks",
    "Computer Vision": "computer vision, images, video understanding, medical imaging, or 3D visual perception",
    "Natural Language Processing": "natural language processing, speech, voice, text understanding, or language tasks",
    "Robotics": "physical robots, robot hands, humanoid robotics, or embodied hardware",
    "AI Companies and Industry": "company partnerships, business adoption, policy, safety initiatives, or enterprise strategy",
    "Model Releases and Updates": "a new AI model release, version launch, or product feature announcement",
}

_zeroshot_pipeline = None
_load_attempted = False
_load_error: str | None = None


@dataclass
class ZeroShotOutput:
    available: bool
    relevance_score: float | None = None
    category_scores: dict[str, float] | None = None
    error: str | None = None


def reset_zeroshot_cache() -> None:
    """Reset lazy loader state (primarily for tests)."""
    global _zeroshot_pipeline, _load_attempted, _load_error
    _zeroshot_pipeline = None
    _load_attempted = False
    _load_error = None


def load_zeroshot_pipeline(local_files_only: bool = False):
    """Lazily load valhalla/distilbart-mnli-12-3 if transformers is installed."""
    global _zeroshot_pipeline, _load_attempted, _load_error
    if _zeroshot_pipeline is not None:
        return _zeroshot_pipeline
    if _load_attempted and _load_error is not None:
        raise RuntimeError(_load_error)

    _load_attempted = True
    try:
        from transformers import (
            AutoModelForSequenceClassification,
            AutoTokenizer,
            pipeline,
        )

        tokenizer = AutoTokenizer.from_pretrained(
            ZEROSHOT_MODEL_NAME,
            local_files_only=local_files_only,
        )
        model = AutoModelForSequenceClassification.from_pretrained(
            ZEROSHOT_MODEL_NAME,
            local_files_only=local_files_only,
        )
        _zeroshot_pipeline = pipeline(
            "zero-shot-classification",
            model=model,
            tokenizer=tokenizer,
            device=-1,
        )
        _load_error = None
        return _zeroshot_pipeline
    except Exception as exc:  # pragma: no cover - environment dependent
        _load_error = f"{type(exc).__name__}: {exc}"
        logger.warning("Zero-shot model unavailable: %s", _load_error)
        raise RuntimeError(_load_error) from exc


def score_relevance_zeroshot(
    text: str,
    clf_callable: Callable | None = None,
    local_files_only: bool = False,
) -> tuple[float | None, str | None]:
    """Return (ai_relevance_score, error_message)."""
    if not text or not text.strip():
        return 0.0, None
    try:
        clf = clf_callable or load_zeroshot_pipeline(local_files_only=local_files_only)
        res = clf(text, candidate_labels=[RELEVANCE_POS, RELEVANCE_NEG], multi_label=False)
        scores = dict(zip(res["labels"], res["scores"]))
        return round(float(scores[RELEVANCE_POS]), 4), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def score_categories_zeroshot(
    text: str,
    clf_callable: Callable | None = None,
    local_files_only: bool = False,
) -> tuple[dict[str, float] | None, str | None]:
    """Return (category_scores_dict, error_message)."""
    if not text or not text.strip():
        return {cat: 0.0 for cat in CATEGORY_PROMPTS}, None
    try:
        clf = clf_callable or load_zeroshot_pipeline(local_files_only=local_files_only)
        prompt_to_cat = {prompt: cat for cat, prompt in CATEGORY_PROMPTS.items()}
        res = clf(
            text,
            candidate_labels=list(CATEGORY_PROMPTS.values()),
            hypothesis_template="This article is about {}.",
            multi_label=True,
        )
        scores = {
            prompt_to_cat[lbl]: round(float(sc), 4)
            for lbl, sc in zip(res["labels"], res["scores"])
            if lbl in prompt_to_cat
        }
        return scores, None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"
