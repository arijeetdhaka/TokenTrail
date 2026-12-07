from pipeline.information_extraction import extract_key_information


def test_extracts_grounded_entities_and_evidence():
    title = "Hebbia sees improvements in financial research with GPT-6 Astra"
    text = (
        "Hebbia tested GPT-6 Astra for financial research. "
        "Its prerelease evaluations found gains in source coverage."
    )
    info = extract_key_information(title, text, categories=["Large Language Models"])

    assert info["main_topic"] == title
    assert "Hebbia" in info["organizations"]
    assert any("GPT-6" in t for t in info["models_or_tools"])
    assert "financial research" in info["use_cases"]
    assert len(info["evidence_spans"]) > 0
    combined = f"{title} {text}".lower()
    for span in info["evidence_spans"]:
        assert span["quote"].lower() in combined


def test_missing_content_returns_empty_nullable_structure():
    info = extract_key_information("", "")
    assert info["main_topic"] is None
    assert info["article_type"] is None
    assert info["organizations"] == []
    assert info["models_or_tools"] == []
    assert info["evidence_spans"] == []


def test_does_not_hallucinate_unmentioned_organizations():
    info = extract_key_information(
        "New neural network quantization method",
        "Researchers improved 4-bit inference speed on consumer GPUs.",
    )
    assert info["organizations"] == []
    assert info["models_or_tools"] == []
