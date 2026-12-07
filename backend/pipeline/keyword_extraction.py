"""Hybrid corpus-independent + TF-IDF keyword extraction with generic-word filtering."""
from collections import Counter
from pathlib import Path
import re

import joblib
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS

BASE_DIR = Path(__file__).resolve().parents[1]
MODEL_PATH = BASE_DIR / "models" / "keyword_vectorizer.joblib"

_vectorizer = None

GENERIC_STOPWORDS = ENGLISH_STOP_WORDS.union(
    {
        "ai",
        "artificial",
        "intelligence",
        "technology",
        "tech",
        "news",
        "article",
        "articles",
        "blog",
        "post",
        "posted",
        "read",
        "today",
        "yesterday",
        "year",
        "years",
        "new",
        "introducing",
        "introduces",
        "introduce",
        "introduced",
        "releasing",
        "announce",
        "announced",
        "announces",
        "available",
        "worldwide",
        "support",
        "supports",
        "building",
        "build",
        "built",
        "explore",
        "discover",
        "learn",
        "watch",
        "see",
        "get",
        "started",
        "way",
        "ways",
        "better",
        "faster",
        "work",
        "works",
        "working",
        "using",
        "use",
        "used",
        "uses",
        "help",
        "helps",
        "helped",
        "make",
        "makes",
        "making",
        "more",
        "action",
        "results",
        "shown",
        "look",
        "walkthrough",
        "recording",
        "demo",
        "ll",
        "ve",
        "re",
        "don",
        "company",
        "companies",
        "team",
        "teams",
        "people",
        "users",
        "user",
        "world",
        "system",
        "systems",
        "model",
        "models",
    }
)

# Meaningful short technical acronyms to preserve even if <= 2-3 chars
TECHNICAL_ACRONYMS = {"llm", "llms", "rag", "nlp", "cv", "ml", "dl", "rl", "api", "sdk", "gpu", "cpu", "pii", "ct", "ui", "3d", "pr"}


def load_keyword_vectorizer():
    """Lazily load the saved TF-IDF keyword vectorizer if available."""
    global _vectorizer

    if _vectorizer is None:
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                "Keyword vectorizer not found. Run pipeline.train_keyword_extractor first."
            )
        _vectorizer = joblib.load(MODEL_PATH)

    return _vectorizer


def _is_valid_keyword(term: str) -> bool:
    t = term.strip().lower()
    if not t or t.isdigit():
        return False
    parts = t.split()
    if all(p in GENERIC_STOPWORDS for p in parts):
        return False
    if parts[0] in GENERIC_STOPWORDS or parts[-1] in GENERIC_STOPWORDS:
        return False
    if len(parts) == 1 and len(t) <= 2 and t not in TECHNICAL_ACRONYMS:
        return False
    return True


def _extract_candidate_terms(title: str, text: str) -> dict[str, float]:
    """Extract corpus-independent technical terms, identifiers, and domain bigrams."""
    title_str = (title or "").strip()
    body_str = (text or "").strip()
    scores: dict[str, float] = {}

    def add_score(term: str, weight: float) -> None:
        norm = re.sub(r"\s+", " ", term.strip().lower())
        if _is_valid_keyword(norm):
            scores[norm] = max(scores.get(norm, 0.0), 0.0) + weight

    # 1. Model/product identifiers with digits, hyphens, or CamelCase (e.g., GPT-6, AutoBNN, AgentKit)
    ident_pattern = re.compile(
        r"\b(?:[A-Z][a-zA-Z0-9]*-[A-Za-z0-9.-]+|[A-Z][a-z]+[A-Z][A-Za-z0-9]*|[A-Z]{2,}[0-9.-]*)\b"
    )
    for src, mult in ((title_str, 2.5), (body_str, 1.5)):
        for match in ident_pattern.findall(src):
            add_score(match, mult)

    # 2. Clean unigrams and adjacent meaningful bigrams (title weighted 2x)
    token_pattern = re.compile(r"\b[a-zA-Z][a-zA-Z0-9.-]*\b")
    for src, mult in ((title_str, 2.0), (body_str, 1.0)):
        tokens = [tok.lower() for tok in token_pattern.findall(src)]
        counts = Counter(tokens)
        for tok, cnt in counts.items():
            if tok not in GENERIC_STOPWORDS:
                add_score(tok, mult * (1.0 + 0.25 * (cnt - 1)))
        for i in range(len(tokens) - 1):
            w1, w2 = tokens[i], tokens[i + 1]
            if w1 not in GENERIC_STOPWORDS and w2 not in GENERIC_STOPWORDS:
                add_score(f"{w1} {w2}", mult * 1.4)

    return scores


def extract_keywords(title: str, text: str, top_n: int = 8) -> list[str]:
    """Extract top non-generic, deduplicated keywords combining TF-IDF and phrase scoring."""
    content = f"{title or ''} {text or ''}".strip()
    if not content or top_n <= 0:
        return []

    combined_scores = _extract_candidate_terms(title, text)

    # Boost with saved TF-IDF vectorizer scores when available (graceful if missing)
    try:
        vectorizer = load_keyword_vectorizer()
        features = vectorizer.transform([content])
        tfidf_scores = features.toarray()[0]
        words = vectorizer.get_feature_names_out()
        for word, score in zip(words, tfidf_scores):
            if score > 0 and _is_valid_keyword(word):
                combined_scores[word] = combined_scores.get(word, 0.0) + float(score) * 4.0
    except FileNotFoundError:
        pass

    ranked = sorted(combined_scores.items(), key=lambda item: (-item[1], item[0]))

    selected: list[str] = []
    for candidate, _ in ranked:
        cand_words = candidate.split()
        # Skip single word if a multi-word phrase containing it is already selected, or vice-versa
        if any(
            candidate == existing
            or (len(cand_words) == 1 and candidate in existing.split())
            or (len(cand_words) > 1 and any(w in selected for w in cand_words))
            for existing in selected
        ):
            continue
        selected.append(candidate)
        if len(selected) >= top_n:
            break

    return selected
