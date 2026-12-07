"""Objective side-by-side comparison of Baseline TF-IDF+LogReg, Zero-Shot,
and Relevance-Gated Hybrid policies on validation_benchmark.json.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
from sklearn.metrics import (
    classification_report,
    f1_score,
    hamming_loss,
    precision_score,
    recall_score,
)
from sklearn.preprocessing import MultiLabelBinarizer

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from pipeline.classification import load_classifier
from pipeline.preprocessing import clean_text

BENCHMARK_PATH = BACKEND_DIR / "data" / "validation_benchmark.json"
ZS_SCORES_PATH = BACKEND_DIR / "data" / "val_zeroshot_scores.json"
REPORT_OUT_PATH = BACKEND_DIR / "data" / "model_comparison_report.json"

ALL_13_CATEGORIES = [
    "Machine Learning",
    "Deep Learning",
    "Generative AI",
    "Large Language Models",
    "AI Agents",
    "Research and Breakthroughs",
    "Open Source AI",
    "AI Tools and Frameworks",
    "Computer Vision",
    "Natural Language Processing",
    "Robotics",
    "AI Companies and Industry",
    "Model Releases and Updates",
]

PLACEHOLDER_TITLES = {"string", "null", "none", "test", "untitled"}


def is_insufficient_content(title: str, summary: str) -> bool:
    t = clean_text(title)
    s = clean_text(summary)
    if not t or t.lower() in PLACEHOLDER_TITLES:
        return True
    combined = f"{t} {s}".strip()
    return len(combined) < 12 or len(combined.split()) < 2


def compute_metrics(y_true: np.ndarray, y_pred: np.ndarray, relevant_mask: np.ndarray, negative_mask: np.ndarray) -> dict:
    # Multi-label metrics on all relevant articles
    yt_rel = y_true[relevant_mask]
    yp_rel = y_pred[relevant_mask]

    # False positive rate on negative articles (assigning >=1 category to a non-AI article)
    neg_fp = int((y_pred[negative_mask].sum(axis=1) > 0).sum()) if negative_mask.any() else 0
    neg_total = int(negative_mask.sum())
    coverage = float((yp_rel.sum(axis=1) > 0).mean()) if len(yp_rel) else 0.0

    return {
        "micro_precision": round(float(precision_score(yt_rel, yp_rel, average="micro", zero_division=0)), 4),
        "micro_recall": round(float(recall_score(yt_rel, yp_rel, average="micro", zero_division=0)), 4),
        "micro_f1": round(float(f1_score(yt_rel, yp_rel, average="micro", zero_division=0)), 4),
        "macro_f1": round(float(f1_score(yt_rel, yp_rel, average="macro", zero_division=0)), 4),
        "weighted_f1": round(float(f1_score(yt_rel, yp_rel, average="weighted", zero_division=0)), 4),
        "hamming_loss_relevant": round(float(hamming_loss(yt_rel, yp_rel)), 4),
        "exact_match_accuracy": round(float(np.mean(np.all(yt_rel == yp_rel, axis=1))), 4),
        "hamming_accuracy": round(float(1.0 - hamming_loss(yt_rel, yp_rel)), 4),
        "coverage_relevant": round(coverage, 4),
        "negative_fp_count": neg_fp,
        "negative_total": neg_total,
        "negative_rejection_rate": round(1.0 - (neg_fp / max(1, neg_total)), 4),
    }


def main() -> None:
    bench = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
    zs_data = json.loads(ZS_SCORES_PATH.read_text(encoding="utf-8"))
    zs_by_id = {r["id"]: r for r in zs_data["records"]}

    items = bench["items"]
    mlb = MultiLabelBinarizer(classes=ALL_13_CATEGORIES)
    y_true = mlb.fit_transform([item["expected_categories"] for item in items])

    relevant_mask = np.array([item["expected_status"] == "relevant" for item in items])
    negative_mask = np.array([item["expected_status"] in {"rejected", "insufficient_content"} for item in items])

    # 1. Run Baseline TF-IDF + Logistic Regression
    clf_bundle = load_classifier()
    model = clf_bundle["model"]
    vectorizer = clf_bundle["vectorizer"]
    base_classes = list(clf_bundle["mlb"].classes_)
    base_to_all_idx = [ALL_13_CATEGORIES.index(c) for c in base_classes]

    base_probs = np.zeros((len(items), len(ALL_13_CATEGORIES)), dtype=float)
    t0 = time.perf_counter()
    for i, item in enumerate(items):
        text = clean_text(f"{item['title']} {item['summary']}")
        if text:
            probs = model.predict_proba(vectorizer.transform([text]))[0]
            for j, target_idx in enumerate(base_to_all_idx):
                base_probs[i, target_idx] = float(probs[j])
    base_total_sec = round(time.perf_counter() - t0, 4)

    # 2. Extract Zero-Shot score matrix
    zs_rel = np.array([zs_by_id[item["id"]]["relevance_ai"] for item in items])
    zs_probs = np.zeros((len(items), len(ALL_13_CATEGORIES)), dtype=float)
    for i, item in enumerate(items):
        sc = zs_by_id[item["id"]]["category_scores"]
        for j, cat in enumerate(ALL_13_CATEGORIES):
            zs_probs[i, j] = float(sc.get(cat, 0.0))

    print("=== THRESHOLD SWEEP: BASELINE (TF-IDF + LogReg) ===")
    baseline_sweep = {}
    for thr in [0.3, 0.4, 0.5, 0.6, 0.7]:
        yp = (base_probs >= thr).astype(int)
        m = compute_metrics(y_true, yp, relevant_mask, negative_mask)
        baseline_sweep[str(thr)] = m
        print(f"thr={thr:.1f} -> micro_F1={m['micro_f1']:.3f} macro_F1={m['macro_f1']:.3f} cov={m['coverage_relevant']:.2f} neg_rej={m['negative_rejection_rate']:.2f} ({m['negative_fp_count']}/{m['negative_total']} FP)")

    print("\n=== THRESHOLD SWEEP: ZERO-SHOT (No Relevance Gate) ===")
    zs_raw_sweep = {}
    for thr in [0.4, 0.5, 0.6, 0.7, 0.8]:
        yp = (zs_probs >= thr).astype(int)
        m = compute_metrics(y_true, yp, relevant_mask, negative_mask)
        zs_raw_sweep[str(thr)] = m
        print(f"thr={thr:.1f} -> micro_F1={m['micro_f1']:.3f} macro_F1={m['macro_f1']:.3f} cov={m['coverage_relevant']:.2f} neg_rej={m['negative_rejection_rate']:.2f} ({m['negative_fp_count']}/{m['negative_total']} FP)")

    print("\n=== THRESHOLD SWEEP: RELEVANCE-GATED ZERO-SHOT (rel >= 0.60 + content check) ===")
    zs_gated_sweep = {}
    valid_gate = np.array(
        [
            (not is_insufficient_content(item["title"], item["summary"])) and (zs_rel[i] >= 0.60)
            for i, item in enumerate(items)
        ]
    )
    for thr in [0.4, 0.5, 0.6, 0.7, 0.8]:
        yp = ((zs_probs >= thr) & valid_gate[:, None]).astype(int)
        m = compute_metrics(y_true, yp, relevant_mask, negative_mask)
        zs_gated_sweep[str(thr)] = m
        print(f"thr={thr:.1f} -> micro_F1={m['micro_f1']:.3f} macro_F1={m['macro_f1']:.3f} cov={m['coverage_relevant']:.2f} neg_rej={m['negative_rejection_rate']:.2f} ({m['negative_fp_count']}/{m['negative_total']} FP)")

    print("\n=== RELEVANCE-GATED HYBRID (Gate + ZS>=0.65 OR (ZS>=0.45 & Base>=0.45)) ===")
    hybrid_yp = np.zeros_like(y_true)
    for i in range(len(items)):
        if not valid_gate[i]:
            continue
        strong_zs = zs_probs[i] >= 0.65
        agreed = (zs_probs[i] >= 0.45) & (base_probs[i] >= 0.45)
        combined = strong_zs | agreed
        # Fallback if valid AI article got 0 labels above thresholds: take top-1 if >= 0.40
        if not combined.any():
            top_idx = int(np.argmax(zs_probs[i]))
            if zs_probs[i, top_idx] >= 0.40:
                combined[top_idx] = True
        hybrid_yp[i] = combined.astype(int)

    hybrid_metrics = compute_metrics(y_true, hybrid_yp, relevant_mask, negative_mask)
    print("Hybrid:", hybrid_metrics)
    

    # Detailed per-category report at best operating points
    best_base_yp = (base_probs >= 0.5).astype(int)
    best_zs_yp = ((zs_probs >= 0.6) & valid_gate[:, None]).astype(int)

    print("\n--- Per-Category Report: Baseline @ 0.5 (Relevant Articles) ---")
    print(classification_report(y_true[relevant_mask], best_base_yp[relevant_mask], target_names=ALL_13_CATEGORIES, zero_division=0))

    print("\n--- Per-Category Report: Gated Zero-Shot @ 0.6 (Relevant Articles) ---")
    print(classification_report(y_true[relevant_mask], best_zs_yp[relevant_mask], target_names=ALL_13_CATEGORIES, zero_division=0))

    print("\n--- Per-Category Report: Gated Hybrid (Relevant Articles) ---")
    print(classification_report(y_true[relevant_mask], hybrid_yp[relevant_mask], target_names=ALL_13_CATEGORIES, zero_division=0))

    # Inspect gate errors
    gate_fp = [items[i]["id"] for i in range(len(items)) if negative_mask[i] and valid_gate[i]]
    gate_fn = [items[i]["id"] for i in range(len(items)) if relevant_mask[i] and not valid_gate[i]]
    print(f"Relevance Gate errors -> FP IDs: {gate_fp}, FN IDs: {gate_fn}")

    report = {
        "benchmark_items": len(items),
        "relevant_items": int(relevant_mask.sum()),
        "negative_or_junk_items": int(negative_mask.sum()),
        "baseline_total_sec": base_total_sec,
        "zeroshot_avg_rel_sec": zs_data["avg_relevance_sec"],
        "zeroshot_avg_cat_sec": zs_data["avg_classification_sec"],
        "baseline_sweep": baseline_sweep,
        "zeroshot_raw_sweep": zs_raw_sweep,
        "zeroshot_gated_sweep": zs_gated_sweep,
        "hybrid_metrics": hybrid_metrics,
        "gate_fp_ids": gate_fp,
        "gate_fn_ids": gate_fn,
    }
    REPORT_OUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("\nSaved comparison report to:", REPORT_OUT_PATH)


if __name__ == "__main__":
    main()
