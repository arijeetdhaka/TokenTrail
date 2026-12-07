from pipeline.summarization import (
    split_sentences,
    summarize_article,
    summarize_with_provenance,
)


def test_split_sentences():
    text = "AI is growing. Machine learning is useful. NLP is powerful."
    result = split_sentences(text)
    assert len(result) == 3


def test_empty_article():
    assert summarize_article("", "") == ""


def test_summary_with_short_article():
    text = "AI is growing. NLP is useful."
    result = summarize_article("AI News", text, 3)
    assert result == text


def test_summary_respects_max_sentences():
    text = (
        "AI is growing rapidly. "
        "Machine learning helps computers learn. "
        "NLP processes human language. "
        "Deep learning uses neural networks. "
        "AI is used in healthcare."
    )
    result = summarize_article("", text, 2)
    assert len(split_sentences(result)) == 2


def test_zero_max_sentences():
    text = "AI is growing. NLP is useful."
    assert summarize_article("", text, 0) == ""


def test_empty_title_with_article():
    text = "AI is growing. NLP is useful."
    assert summarize_article("", text, 1) != ""


def test_provenance_rss_passthrough_and_truncation_note():
    text = "OpenAI launched a new coding tool for teams. It speeds up reviews..."
    res = summarize_with_provenance("New coding tool", text, content_source="rss_snippet")
    assert res["source"] == "rss_snippet"
    assert res["method"] == "rss_passthrough"
    assert "truncated" in (res["limitation_note"] or "").lower()
    assert res["text"] == text


def test_provenance_missing_content():
    res = summarize_with_provenance("", "", content_source="missing")
    assert res["text"] == ""
    assert res["method"] == "none"
    assert res["sentence_count"] == 0
