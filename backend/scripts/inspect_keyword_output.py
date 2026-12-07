import sys
from pathlib import Path

import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from pipeline.keyword_extraction import extract_keywords


def main() -> None:
    df = pd.read_csv(BACKEND_DIR / "data" / "tokentrail_training_data.csv")

    for _, row in df.head(5).iterrows():
        title = row["title"]
        summary = row["summary"]
        keywords = extract_keywords(title, summary, top_n=8)
        print("\nArticle:", title)
        print("Keywords:", keywords)


if __name__ == "__main__":
    main()
