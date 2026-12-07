from pipeline.decision import DecisionConfig, run_decision_policy


def test_rejects_irrelevant_article_even_if_softmax_is_borderline():
    # Simulates weather/sports scoring 0.65 on 2-label softmax but near 0 on all 13 AI categories
    outcome = run_decision_policy(
        "Premier League weekend match results",
        "Arsenal defeated Chelsea 2-1 after two second-half goals.",
        zeroshot_rel_fn=lambda _t: (0.65, None),
        zeroshot_cat_fn=lambda _t: ({"Model Releases and Updates": 0.10}, None),
    )
    assert outcome.processing_status == "rejected"
    assert outcome.relevance_status == "irrelevant"
    assert outcome.categories == []


def test_rejects_placeholder_and_very_short_inputs():
    for title, body in [("string", "string"), ("null", ""), ("Update", ""), ("", "")]:
        outcome = run_decision_policy(title, body)
        assert outcome.processing_status == "insufficient_content"
        assert outcome.categories == []


def test_uncertain_relevant_article_goes_to_needs_review_without_forcing_category():
    outcome = run_decision_policy(
        "New AI research note from team",
        "An AI team shared brief remarks on upcoming experiments.",
        baseline_fn=lambda _t, _b: {"Research and Breakthroughs": 0.30},
        zeroshot_rel_fn=lambda _t: (0.85, None),
        zeroshot_cat_fn=lambda _t: ({"Research and Breakthroughs": 0.38}, None),
    )
    assert outcome.processing_status == "needs_review"
    assert outcome.relevance_status == "relevant"
    assert outcome.categories == []
    assert outcome.fallback_used is True


def test_zeroshot_unavailable_fallback_rejects_non_ai_and_handles_ai():
    cfg = DecisionConfig(enable_zeroshot=False)

    non_ai = run_decision_policy(
        "Weather forecast for tomorrow",
        "Expect sunny skies across the valley.",
        config=cfg,
    )
    assert non_ai.processing_status == "rejected"
    assert non_ai.categories == []
    assert non_ai.fallback_used is True

    ai_article = run_decision_policy(
        "OpenAI releases a new GPT model",
        "The new generative AI model improves language generation.",
        config=cfg,
        baseline_fn=lambda _t, _b: {"Large Language Models": 0.72, "Generative AI": 0.58},
    )
    assert ai_article.processing_status == "completed"
    assert ai_article.fallback_used is True
    assert [c["category"] for c in ai_article.categories] == [
        "Large Language Models",
        "Generative AI",
    ]


def test_zeroshot_runtime_error_falls_back_safely():
    outcome = run_decision_policy(
        "New humanoid robot powered by AI",
        "The robotics lab trained an AI policy for physical manipulation.",
        baseline_fn=lambda _t, _b: {"Research and Breakthroughs": 0.61},
        zeroshot_rel_fn=lambda _t: (None, "RuntimeError: Model file missing"),
    )
    assert outcome.processing_status == "completed"
    assert outcome.fallback_used is True
    assert outcome.errors


def test_both_models_fail_returns_failed_status():
    def _boom(_t, _b):
        raise RuntimeError("baseline missing")

    outcome = run_decision_policy(
        "OpenAI releases GPT-6",
        "New model with improved reasoning.",
        baseline_fn=_boom,
        zeroshot_rel_fn=lambda _t: (None, "RuntimeError: zeroshot unavailable"),
    )
    assert outcome.processing_status == "failed"
    assert outcome.categories == []
    assert len(outcome.errors) == 2


def test_detects_model_disagreement():
    outcome = run_decision_policy(
        "OpenAI launches AgentKit for Codex",
        "Developers can build AI agents with new workflow tools.",
        baseline_fn=lambda _t, _b: {"AI Companies and Industry": 0.78},
        zeroshot_rel_fn=lambda _t: (0.95, None),
        zeroshot_cat_fn=lambda _t: ({"AI Agents": 0.88}, None),
    )
    assert outcome.processing_status == "completed"
    assert outcome.disagreement_detected is True
    cats = {c["category"] for c in outcome.categories}
    assert cats == {"AI Companies and Industry", "AI Agents"}
