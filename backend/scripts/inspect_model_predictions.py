import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from pipeline.classification import classify_article, load_classifier


def main() -> None:
    data = load_classifier()
    model = data["model"]
    vectorizer = data["vectorizer"]
    mlb = data["mlb"]

    articles = [
        ("Weather forecast for tomorrow", "Expect sunny skies."),
        ("New humanoid robot introduced", "The robotics company developed an autonomous robot."),
        ("OpenAI releases a new GPT model", "The new generative AI model improves language generation."),
    ]

    for title, summary in articles:
        text = f"{title} {summary}".strip()
        features = vectorizer.transform([text])
        probabilities = model.predict_proba(features)[0]

        print("\nArticle:", title)
        for category, probability in sorted(
            zip(mlb.classes_, probabilities),
            key=lambda item: item[1],
            reverse=True,
        )[:5]:
            print(f"  {category}: {round(float(probability), 3)}")

        print("  Current prediction:", classify_article(title, summary))


if __name__ == "__main__":
    main()
