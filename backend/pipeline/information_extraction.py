"""Evidence-grounded Key Information Extraction (KIE) without hallucination.

Extracts only information directly supported by substrings in the input title/text.
Fields remain None or empty lists when evidence is absent.
"""
import re

KNOWN_ORGANIZATIONS = [
    "OpenAI",
    "Google Research",
    "Google DeepMind",
    "Google Health",
    "Google",
    "DeepMind",
    "Anthropic",
    "Meta AI",
    "Meta",
    "Microsoft",
    "NVIDIA",
    "Hugging Face",
    "MLCommons",
    "Hebbia",
    "Sumitomo Life",
    "Rakuten",
    "Amplitude",
    "Higgsfield",
    "Pollo AI",
    "invideo",
    "Doppel",
    "Retell",
    "Ringg",
    "Fyxer",
    "Warp",
]

KNOWN_MODELS_AND_TOOLS = [
    "ChatGPT Enterprise",
    "ChatGPT Work",
    "ChatGPT Atlas",
    "ChatGPT",
    "Codex",
    "AgentKit",
    "Symphony",
    "OpenAI Privacy Filter",
    "Images 2.6",
    "Astra for Law",
    "Gemini",
    "AutoBNN",
    "ScreenAI",
    "VideoPrism",
    "MobileDiffusion",
    "Exphormer",
    "GraphGPS",
    "TensorFlow",
    "PyTorch",
    "LangChain",
    "Kubernetes",
    "Sora",
    "DALL-E",
    "DALL·E",
    "Whisper",
    "Gemma",
    "Llama",
    "Claude",
    "FLAN",
    "OPT-IML",
    "DP-Auditorium",
    "Croissant",
    "Cappy",
    "HEAL",
    "SCIN",
    "MELON",
]

MODEL_VERSION_REGEX = re.compile(
    r"\b(?:GPT(?:-[A-Za-z0-9.]+)+|GPT[‑-][0-9.]+(?:\s+Astra|\s+Sol|\s+Instant|\s+Thinking)?|"
    r"o[134](?:-mini)?|codex-1|Claude\s+[0-9.]+|Gemini\s+[0-9.]+|Llama\s+[0-9.]+)\b"
)

KNOWN_TECHNOLOGIES = [
    "generative AI",
    "large language models",
    "language models",
    "machine learning",
    "deep learning",
    "neural networks",
    "graph neural networks",
    "transformers",
    "reinforcement learning",
    "reinforcement fine-tuning",
    "fine-tuning",
    "computer-use agents",
    "coding agents",
    "voice agent",
    "diffusion models",
    "text-to-image",
    "differential privacy",
    "mechanistic interpretability",
    "time-series forecasting",
    "time series forecasting",
    "computer-aided diagnosis",
    "visual language model",
    "prompt injection",
    "multi-task",
    "quantization",
    "open-weight",
    "open-source",
    "on-device",
    "robotics",
    "robot hand",
]

USE_CASE_TERMS = [
    "software engineering",
    "coding",
    "pull request",
    "financial research",
    "healthcare",
    "lung cancer screening",
    "medical imaging",
    "dermatology",
    "pathology",
    "weather forecasting",
    "flood forecasts",
    "time series forecasting",
    "demand forecasting",
    "video editing",
    "color grading",
    "image generation",
    "customer calls",
    "voice conversations",
    "sales",
    "legal intelligence",
    "mathematics",
    "cybersecurity",
    "vulnerability",
    "child safety",
]

DATE_REGEX = re.compile(
    r"\b(?:"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}"
    r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},\s+\d{4}"
    r"|\d{4}"
    r")\b"
)


def _match_grounded_terms(text: str, candidates: list[str], case_sensitive: bool = False) -> list[str]:
    found: list[str] = []
    haystack = text if case_sensitive else text.lower()
    for term in candidates:
        needle = term if case_sensitive else term.lower()
        pattern = r"(?<!\w)" + re.escape(needle) + r"(?!\w)"
        if re.search(pattern, haystack):
            # Avoid duplicating a shorter parent org/tool if a longer specific one is already matched
            if any(term.lower() in existing.lower() for existing in found):
                continue
            found.append(term)
    return found


def _infer_article_type(title: str, text: str, categories: list[str]) -> str | None:
    blob = f"{title} {text}".lower()
    if any(k in blob for k in ("system card", "paper", "research", "study", "benchmark", "formalizations", "proof", "evaluation")):
        if "introducing" not in title.lower():
            return "research_paper" if any(k in blob for k in ("research", "paper", "study", "proof", "pre-doctoral")) else "benchmark_or_eval"
    if any(k in blob for k in ("introducing ", "launching ", "release", "new version")) and any(
        k in blob for k in ("gpt", "model", "gemini", "images ", "filter", "astra", "sol")
    ):
        return "model_release"
    if any(k in blob for k in ("sdk", "api", "plugin", "open-source", "open source", "library", "framework", "agentkit", "symphony")):
        return "tool_or_framework"
    if any(k in blob for k in ("partnership", "partner", "initiative", "commits $", "launch £")):
        return "industry_partnership"
    if any(k in blob for k in ("safety", "privacy", "prompt injection", "exploitation", "robots.txt", "red teaming")):
        return "safety_and_policy"
    if any(k in blob for k in ("uses ", "sees improvements", "fixes issues", "how ", "improves ", "adopted", "adopts")):
        return "case_study"
    if "Model Releases and Updates" in categories:
        return "model_release"
    if "Research and Breakthroughs" in categories:
        return "research_paper"
    if categories:
        return "general_ai_update"
    return None


def _extract_developments(title: str, text: str) -> list[str]:
    """Extract up to 2 grounded factual sentences/clauses from the source text."""
    body = (text or "").strip()
    if not body:
        return [title.strip()] if title.strip() else []
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", body) if len(s.strip()) >= 20]
    # Skip author byline-only lead if second sentence exists
    cleaned = []
    for s in sentences:
        if s.lower().startswith("posted by ") and len(sentences) > 1:
            continue
        cleaned.append(s)
        if len(cleaned) >= 2:
            break
    if not cleaned and sentences:
        cleaned.append(sentences[0])
    return cleaned


def extract_key_information(
    title: str,
    text: str,
    categories: list[str] | None = None,
) -> dict:
    """Extract grounded structured fields + verbatim evidence spans from an article."""
    t = (title or "").strip()
    b = (text or "").strip()
    combined = f"{t}. {b}".strip(". ") if b else t

    if not combined:
        return {
            "main_topic": None,
            "article_type": None,
            "organizations": [],
            "models_or_tools": [],
            "technologies": [],
            "use_cases": [],
            "key_developments": [],
            "dates_mentioned": [],
            "evidence_spans": [],
        }

    cats = categories or []
    orgs = _match_grounded_terms(combined, KNOWN_ORGANIZATIONS, case_sensitive=True)
    # Fallback case-insensitive match for lowercase names like "invideo"
    for org in _match_grounded_terms(combined, ["invideo"], case_sensitive=False):
        if org not in orgs:
            orgs.append(org)

    tools = _match_grounded_terms(combined, KNOWN_MODELS_AND_TOOLS, case_sensitive=False)
    for match in MODEL_VERSION_REGEX.findall(combined):
        norm = match.replace("\u2011", "-")
        if not any(norm.lower() == existing.lower() for existing in tools):
            tools.append(norm)

    techs = _match_grounded_terms(combined, KNOWN_TECHNOLOGIES, case_sensitive=False)
    use_cases = _match_grounded_terms(combined, USE_CASE_TERMS, case_sensitive=False)
    dates = list(dict.fromkeys(DATE_REGEX.findall(combined)))
    developments = _extract_developments(t, b)
    article_type = _infer_article_type(t, b, cats)

    evidence_spans: list[dict[str, str]] = []
    for field_name, items in (
        ("organizations", orgs[:3]),
        ("models_or_tools", tools[:3]),
        ("technologies", techs[:3]),
        ("use_cases", use_cases[:3]),
    ):
        for val in items:
            m = re.search(re.escape(val), combined, re.IGNORECASE)
            if m:
                evidence_spans.append({"field": field_name, "quote": m.group(0)})

    return {
        "main_topic": t or None,
        "article_type": article_type,
        "organizations": orgs,
        "models_or_tools": tools,
        "technologies": techs,
        "use_cases": use_cases,
        "key_developments": developments,
        "dates_mentioned": dates,
        "evidence_spans": evidence_spans,
    }
