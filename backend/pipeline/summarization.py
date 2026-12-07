"""Extractive TF-IDF summarization with explicit source and limitation provenance."""
import re

from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer


def split_sentences(text: str) -> list[str]:
    """Split text into individual sentences."""
    if not text or not text.strip():
        return []

    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    return [sentence.strip() for sentence in sentences if sentence.strip()]


def remove_acknowledgements(text: str) -> str:
    """Remove the acknowledgements section and everything after it."""
    match = re.search(r"\backnowledgements?\b", text, re.IGNORECASE)
    if match:
        text = text[: match.start()]
    return text.strip()


def remove_section_headings(text: str) -> str:
    """Remove known article section headings without deleting normal sentence words."""
    headings = [
        "Pre-training data",
        "Two-stage training",
        "Results",
        "Classification and localization",
        "Combining with LLMs",
        "Scientific applications",
        "Conclusion",
    ]

    for heading in headings:
        pattern = r"(^|[.!?]\s+)" + re.escape(heading) + r"(?=\s+[A-Z])"
        text = re.sub(pattern, r"\1", text)

    return text.strip()


def summarize_article(title: str, text: str, max_sentences: int = 3) -> str:
    """Generate an extractive summary using TF-IDF sentence ranking."""
    if not text or not text.strip() or max_sentences <= 0:
        return ""

    text = remove_acknowledgements(text)
    text = remove_section_headings(text)
    sentences = split_sentences(text)

    if not sentences:
        return ""
    if len(sentences) <= max_sentences:
        return " ".join(sentences)

    vectorizer = TfidfVectorizer(stop_words="english")
    try:
        sentence_vectors = vectorizer.fit_transform(sentences)
    except ValueError:
        return " ".join(sentences[:max_sentences])

    title_words = {
        word.lower()
        for word in re.findall(r"\b[a-zA-Z0-9.-]+\b", title or "")
        if word.lower() not in ENGLISH_STOP_WORDS
    }

    scores = []
    for i, sentence in enumerate(sentences):
        vector = sentence_vectors[i]
        tfidf_score = 0.0 if vector.nnz == 0 else float(vector.sum()) / vector.nnz

        sentence_words = {
            word.lower() for word in re.findall(r"\b[a-zA-Z0-9.-]+\b", sentence)
        }
        title_score = (
            len(title_words & sentence_words) / len(title_words) if title_words else 0.0
        )
        position_score = 1.0 / (i + 1)

        final_score = 0.50 * tfidf_score + 0.30 * title_score + 0.20 * position_score
        scores.append(final_score)

    ranked_indices = sorted(range(len(sentences)), key=lambda i: scores[i], reverse=True)
    selected_indices = sorted(ranked_indices[:max_sentences])
    return " ".join(sentences[i] for i in selected_indices)


def summarize_with_provenance(
    title: str,
    text: str,
    content_source: str = "rss_snippet",
    max_sentences: int = 3,
) -> dict:
    """Summarize text and record exact source, method, and limitations."""
    clean_body = (text or "").strip()
    clean_title = (title or "").strip()

    if not clean_body:
        if clean_title and content_source == "title_only":
            return {
                "text": clean_title,
                "source": "title_only",
                "method": "title_only",
                "sentence_count": 1,
                "limitation_note": "Title only; no RSS description or article body was available.",
            }
        return {
            "text": "",
            "source": "missing",
            "method": "none",
            "sentence_count": 0,
            "limitation_note": "No summary or body text available.",
        }

    sentences = split_sentences(remove_section_headings(remove_acknowledgements(clean_body)))
    if len(sentences) <= max_sentences:
        summary_text = " ".join(sentences) if sentences else clean_body
        method = "rss_passthrough" if content_source == "rss_snippet" else "extractive_tfidf"
        note = None
        if content_source == "rss_snippet":
            if clean_body.endswith("..."):
                note = "Derived from a truncated RSS snippet; full article text was not fetched."
            else:
                note = "Derived from a short RSS description; full article body unavailable."
        return {
            "text": summary_text,
            "source": content_source if content_source in {"full_text", "rss_snippet"} else "rss_snippet",
            "method": method,
            "sentence_count": max(1, len(sentences)),
            "limitation_note": note,
        }

    summary_text = summarize_article(clean_title, clean_body, max_sentences=max_sentences)
    summary_sentences = split_sentences(summary_text)
    note = (
        "Extractive summary from RSS snippet; full article body unavailable."
        if content_source == "rss_snippet"
        else None
    )
    return {
        "text": summary_text,
        "source": content_source if content_source in {"full_text", "rss_snippet"} else "rss_snippet",
        "method": "extractive_tfidf",
        "sentence_count": len(summary_sentences),
        "limitation_note": note,
    }
