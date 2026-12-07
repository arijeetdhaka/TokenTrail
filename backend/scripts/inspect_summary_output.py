import sys
from pathlib import Path

import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from pipeline.summarization import summarize_article


def main() -> None:
    data_path = BACKEND_DIR / "data" / "tokentrail_training_data.csv"
    df = pd.read_csv(data_path).fillna("")

    for _, row in df.head(5).iterrows():
        print("\n" + "=" * 60)
        print("TITLE:", row["title"])
        print("\nORIGINAL ARTICLE:")
        print(row["summary"])
        print("\nGENERATED SUMMARY:")
        print(summarize_article(row["title"], row["summary"], max_sentences=3))


if __name__ == "__main__":
    main()
