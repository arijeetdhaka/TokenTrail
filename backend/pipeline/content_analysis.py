"""Purposeful structured content analysis grounded in pipeline evidence."""


def analyze_content(
    title: str,
    text: str,
    content_source: str,
    processing_status: str,
    categories: list[str],
    key_info: dict,
    fallback_used: bool = False,
    fallback_reason: str | None = None,
) -> dict:
    """Produce structured analysis fields and explicit limitations without fluff."""
    limitations: list[str] = []
    if content_source == "missing":
        scope = "insufficient"
        limitations.append("Insufficient content for reliable content analysis.")
    elif content_source == "title_only":
        scope = "title_only"
        limitations.append("Analyzed from headline only; no description or article body available.")
    elif content_source == "rss_snippet":
        scope = "rss_snippet"
        if (text or "").strip().endswith("..."):
            limitations.append("Source RSS snippet is truncated; details beyond the excerpt are unavailable.")
        else:
            limitations.append("Analyzed from RSS summary snippet rather than full article text.")
    else:
        scope = "full_text"

    if fallback_used and fallback_reason:
        limitations.append(f"Fallback mode active ({fallback_reason}).")

    if processing_status in {"rejected", "insufficient_content", "failed"}:
        return {
            "main_theme": None,
            "content_scope": scope,
            "technical_depth": None,
            "audience_relevance": [],
            "technology_focus": [],
            "limitations": limitations,
        }

    article_type = key_info.get("article_type")
    if article_type in {"research_paper", "benchmark_or_eval"} or "Research and Breakthroughs" in categories:
        depth = "research"
        audience = ["ML Researchers", "AI Engineers"]
    elif article_type == "tool_or_framework" or "AI Tools and Frameworks" in categories or "Open Source AI" in categories:
        depth = "developer"
        audience = ["AI Engineers", "Software Developers"]
    elif article_type in {"industry_partnership", "case_study", "safety_and_policy"} or "AI Companies and Industry" in categories:
        depth = "executive_or_product"
        audience = ["Product & Strategy Leaders", "AI Practitioners"]
    else:
        depth = "general"
        audience = ["AI Enthusiasts", "AI Practitioners"]

    main_theme = categories[0] if categories else key_info.get("main_topic")
    tech_focus = list(dict.fromkeys((key_info.get("technologies") or []) + (key_info.get("models_or_tools") or [])))[:6]

    return {
        "main_theme": main_theme,
        "content_scope": scope,
        "technical_depth": depth,
        "audience_relevance": audience,
        "technology_focus": tech_focus,
        "limitations": limitations,
    }
