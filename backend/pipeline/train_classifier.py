
from pathlib import Path
from collections import Counter

import joblib
import pandas as pd

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.multiclass import OneVsRestClassifier
from sklearn.preprocessing import MultiLabelBinarizer


# 1. Find the CSV file
BASE_DIR = Path(__file__).resolve().parents[1]
DATA_PATH = BASE_DIR / "data" / "tokentrail_training_data.csv"

# 2. Read the labelled articles
df = pd.read_csv(DATA_PATH)

print("Total articles loaded:", len(df))

# 3. Prepare article text
df["text"] = (
    df["title"].fillna("") + " " +
    df["summary"].fillna("")
).str.strip()

# 4. Convert category strings into lists
df["labels"] = df["categories"].fillna("").apply(
    lambda value: [
        label.strip()
        for label in str(value).split(";")
        if label.strip() and label.strip() != "AI News"
    ]
)

# 5. Remove empty articles
df = df[
    (df["text"] != "") &
    (df["labels"].map(len) > 0)
].copy()

# 6. Count how many articles belong to each category
category_counts = Counter(
    category
    for labels in df["labels"]
    for category in labels
)

print("\nCategory distribution:")
for category, count in category_counts.items():
    print(category, ":", count)

# 7. Keep categories with at least 2 examples
usable_categories = [
    category
    for category, count in category_counts.items()
    if count >= 2
]

df["labels"] = df["labels"].apply(
    lambda labels: [
        category for category in labels
        if category in usable_categories
    ]
)

df = df[df["labels"].map(len) > 0].copy()

# 8. Convert multiple labels into binary values
mlb = MultiLabelBinarizer(classes=usable_categories)
y = mlb.fit_transform(df["labels"])

# 9. Convert article text into TF-IDF features
vectorizer = TfidfVectorizer(
    stop_words="english",
    ngram_range=(1, 2),
    max_features=5000
)

X = vectorizer.fit_transform(df["text"])

# 10. Build the multi-label classifier
model = OneVsRestClassifier(
    LogisticRegression(
        max_iter=1000,
        class_weight="balanced"
    )
)

# 11. Train the classifier
model.fit(X, y)

print("\nTraining completed successfully!")
print("Articles used:", len(df))
print("Categories trained:", list(mlb.classes_))

# 12. Save the trained model
MODEL_DIR = BASE_DIR / "models"
MODEL_DIR.mkdir(exist_ok=True)

joblib.dump(
    {
        "model": model,
        "vectorizer": vectorizer,
        "mlb": mlb
    },
    MODEL_DIR / "article_classifier.joblib"
)

print("\nModel saved successfully!")
print("Location:", MODEL_DIR / "article_classifier.joblib")
