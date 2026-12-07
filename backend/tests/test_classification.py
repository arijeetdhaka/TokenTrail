from pipeline.classification import classify_article, predict_baseline_scores
from pipeline.decision import DecisionConfig, run_decision_policy


def _mock_zs_rel(score: float):
    def _fn(_text: str):
        return score, None
    return _fn


def _mock_zs_cats(scores: dict[str, float]):
    def _fn(_text: str):
        return scores, None
    return _fn


def test_baseline_empty_article():
    assert classify_article("", "") == []
    assert predict_baseline_scores("", "") == {}


def test_baseline_returns_valid_score_dict():
    scores = predict_baseline_scores(
        "OpenAI releases a new GPT model",
        "The new generative AI model improves language generation.",
    )
    assert isinstance(scores, dict)
    assert len(scores) > 0
    assert all(0.0 <= val <= 1.0 for val in scores.values())


def test_generates_multiple_categories_via_strategy4():
    outcome = run_decision_policy(
        "OpenAI releases a new GPT model",
        "The new generative AI model improves language generation.",
        zeroshot_rel_fn=_mock_zs_rel(0.97),
        zeroshot_cat_fn=_mock_zs_cats(
            {
                "Generative AI": 0.94,
                "Large Language Models": 0.88,
                "Model Releases and Updates": 0.82,
                "AI Companies and Industry": 0.71,
            }
        ),
    )
    categories = [item["category"] for item in outcome.categories]

    assert outcome.processing_status == "completed"
    assert "Generative AI" in categories
    assert "Large Language Models" in categories
    assert "AI Companies and Industry" in categories
    assert "Model Releases and Updates" in categories


def test_deep_learning_classification_via_strategy4():
    outcome = run_decision_policy(
        "New research on neural networks",
        "Researchers developed a deep learning model.",
        zeroshot_rel_fn=_mock_zs_rel(0.97),
        zeroshot_cat_fn=_mock_zs_cats(
            {
                "Deep Learning": 0.92,
                "Research and Breakthroughs": 0.91,
            }
        ),
    )
    categories = [item["category"] for item in outcome.categories]

    assert outcome.processing_status == "completed"
    assert "Deep Learning" in categories
    assert "Research and Breakthroughs" in categories


def test_robotics_classification_via_strategy4():
    outcome = run_decision_policy(
        "New humanoid robot introduced",
        "The robotics company developed an autonomous robot.",
        zeroshot_rel_fn=_mock_zs_rel(0.84),
        zeroshot_cat_fn=_mock_zs_cats({"Robotics": 0.98}),
    )
    categories = [item["category"] for item in outcome.categories]

    assert outcome.processing_status == "completed"
    assert "Robotics" in categories


def test_unmatched_article_rejected():
    outcome = run_decision_policy(
        "Weather forecast for tomorrow",
        "Expect sunny skies.",
        zeroshot_rel_fn=_mock_zs_rel(0.28),
        zeroshot_cat_fn=_mock_zs_cats({"Research and Breakthroughs": 0.12}),
    )

    assert outcome.processing_status == "rejected"
    assert outcome.categories == []


def test_empty_article_insufficient():
    outcome = run_decision_policy("", "")
    assert outcome.processing_status == "insufficient_content"
    assert outcome.categories == []
