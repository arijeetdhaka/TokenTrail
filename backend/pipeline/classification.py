"""Baseline TF-IDF + OneVsRest(LogisticRegression) multi-label classifier."""
from pathlib import Path

import joblib

BASE_DIR = Path(__file__).resolve().parents[1]
MODEL_PATH = BASE_DIR / "models" / "article_classifier.joblib"

_model_data = None


def load_classifier():
    """Load the trained baseline classifier only when needed."""
    global _model_data

    if _model_data is None:
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                "Trained model not found. Run pipeline.train_classifier first."
            )
        _model_data = joblib.load(MODEL_PATH)

    return _model_data


def predict_baseline_scores(title: str, text: str) -> dict[str, float]:
    """Return raw model probability-like scores for every trained baseline class."""
    content = f"{title or ''} {text or ''}".strip()
    if not content:
        return {}

    data = load_classifier()
    model = data["model"]
    vectorizer = data["vectorizer"]
    mlb = data["mlb"]

    features = vectorizer.transform([content])
    probabilities = model.predict_proba(features)[0]

    return {
        str(category): round(float(probability), 4)
        for category, probability in zip(mlb.classes_, probabilities)
    }


def classify_article(title: str, text: str, threshold: float = 0.5) -> list[dict]:
    """Predict categories using the preserved TF-IDF + LogisticRegression baseline."""
    scores = predict_baseline_scores(title, text)
    if not scores:
        return []

    return [
        {"category": category, "confidence": score}
        for category, score in scores.items()
        if score >= threshold
    ]
