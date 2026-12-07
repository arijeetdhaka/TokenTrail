
from pathlib import Path

import pandas as pd

from iterstrat.ml_stratifiers import MultilabelStratifiedShuffleSplit
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.multiclass import OneVsRestClassifier
from sklearn.preprocessing import MultiLabelBinarizer
from sklearn.metrics import classification_report


# 1. Load dataset
BASE_DIR = Path(__file__).resolve().parents[1]
DATA_PATH = BASE_DIR / "data" / "tokentrail_training_data.csv"

df = pd.read_csv(DATA_PATH)

# 2. Prepare article text
df["text"] = (
    df["title"].fillna("") + " " +
    df["summary"].fillna("")
).str.strip()

# 3. Prepare labels
df["labels"] = df["categories"].fillna("").apply(
    lambda value: [
        label.strip()
        for label in str(value).split(";")
        if label.strip() and label.strip() != "AI News"
    ]
)

df = df[
    (df["text"] != "") &
    (df["labels"].map(len) > 0)
].copy()

# 4. Count categories
category_counts = {}

for labels in df["labels"]:
    for category in labels:
        category_counts[category] = (
            category_counts.get(category, 0) + 1
        )

# Exclude categories with fewer than 5 examples
usable_categories = [
    category for category, count in category_counts.items()
    if count >= 5
]

df["labels"] = df["labels"].apply(
    lambda labels: [
        category for category in labels
        if category in usable_categories
    ]
)

df = df[df["labels"].map(len) > 0].copy()

# 5. Convert labels to binary format
mlb = MultiLabelBinarizer(classes=usable_categories)
y = mlb.fit_transform(df["labels"])

# 6. Split data using multi-label stratification
splitter = MultilabelStratifiedShuffleSplit(
    n_splits=1,
    test_size=0.25,
    random_state=42
)

train_index, test_index = next(
    splitter.split(df["text"], y)
)

X_train_text = df["text"].iloc[train_index]
X_test_text = df["text"].iloc[test_index]

y_train = y[train_index]
y_test = y[test_index]

# 7. Fit TF-IDF only on training articles
vectorizer = TfidfVectorizer(
    stop_words="english",
    ngram_range=(1, 2),
    max_features=5000
)

X_train = vectorizer.fit_transform(X_train_text)
X_test = vectorizer.transform(X_test_text)

# 8. Train model
model = OneVsRestClassifier(
    LogisticRegression(
        max_iter=1000,
        class_weight="balanced"
    )
)

model.fit(X_train, y_train)

#
# 9. Get prediction probabilities
probabilities = model.predict_proba(X_test)

# 10. Compare different thresholds
thresholds = [0.2, 0.3, 0.4, 0.5]

print("Training articles:", len(train_index))
print("Testing articles:", len(test_index))

for threshold in thresholds:

    predictions = (probabilities >= threshold).astype(int)

    print("\nThreshold:", threshold)

    print(
        classification_report(
            y_test,
            predictions,
            target_names=mlb.classes_,
            zero_division=0
        )
    )

