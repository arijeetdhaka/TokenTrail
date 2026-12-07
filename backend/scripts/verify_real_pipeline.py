"""Comprehensive real-model verification script (NO mocks)."""
import ctypes
import ctypes.wintypes
import json
import os
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.services.nlp import run_nlp_pipeline
from pipeline.classification import classify_article
from pipeline.decision import VALID_CATEGORIES, DecisionConfig
from pipeline.zeroshot import ZEROSHOT_MODEL_NAME, load_zeroshot_pipeline, reset_zeroshot_cache


def get_rss_mb() -> float | None:
    if os.name != "nt":
        return None

    class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.wintypes.DWORD),
            ("PageFaultCount", ctypes.wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
            ("PrivateUsage", ctypes.c_size_t),
        ]

    pmc = PROCESS_MEMORY_COUNTERS_EX()
    pmc.cb = ctypes.sizeof(pmc)
    handle = ctypes.windll.kernel32.GetCurrentProcess()
    if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
        return round(pmc.WorkingSetSize / (1024 * 1024), 2)
    return None


def main() -> None:
    print("=== 1. CACHE INSPECTION ===")
    hf_cache = Path.home() / ".cache" / "huggingface" / "hub" / "models--valhalla--distilbart-mnli-12-3"
    print("Cache path:", hf_cache, "| exists:", hf_cache.exists())
    if hf_cache.exists():
        total_bytes = 0
        for p in sorted(hf_cache.rglob("*")):
            if p.is_file():
                sz = p.stat().st_size
                total_bytes += sz
                print(f"  {p.relative_to(hf_cache)} ({sz / (1024*1024):.2f} MB)")
        print(f"Total cached size: {total_bytes / (1024*1024):.2f} MB")

    print("\n=== 2. REAL MODEL LOAD (OFFLINE CACHE) ===")
    rss_before = get_rss_mb()
    reset_zeroshot_cache()
    t0 = time.perf_counter()
    clf = load_zeroshot_pipeline(local_files_only=True)
    load_offline_sec = round(time.perf_counter() - t0, 3)
    rss_after_load = get_rss_mb()
    print(f"Loaded {ZEROSHOT_MODEL_NAME} offline in {load_offline_sec}s | model_class={type(clf.model).__name__}")
    print(f"RSS before={rss_before} MB -> after_load={rss_after_load} MB")

    # Verify second load uses in-process singleton cache (0s)
    t1 = time.perf_counter()
    clf2 = load_zeroshot_pipeline(local_files_only=False)
    print(f"Singleton reuse: same_object={clf is clf2} in {round(time.perf_counter() - t1, 6)}s")

    print("\n=== 3. REAL ARTICLE INFERENCE (UNMOCKED) ===")
    ua = {a["id"]: a for a in json.loads((BACKEND_DIR / "data" / "unclassified_articles.json").read_text(encoding="utf-8"))}
    # Simulated seeded DB category ID map (1..14 matching app/seed.py order)
    cat_id_map = {name: idx for idx, name in enumerate(VALID_CATEGORIES, start=1)}

    test_cases = [
        ("real_1386", ua[1386]["title"], ua[1386]["summary"]),
        ("real_1241_robotics", ua[1241]["title"], ua[1241]["summary"]),
        ("real_1415_codex", ua[1415]["title"], ua[1415]["summary"]),
        ("irrelevant_sports", "Premier League weekend match results", "Arsenal defeated Chelsea 2-1 after two late second-half goals."),
        ("placeholder_1445", ua[1445]["title"], ua[1445]["summary"]),
    ]

    for label, title, body in test_cases:
        res = run_nlp_pipeline(title, body, article_id=label, config=DecisionConfig(zeroshot_local_only=True))
        mapped_ids = [
            {"category_id": cat_id_map[c.category], "name": c.category, "confidence": c.confidence, "src": c.source_model}
            for c in res.classification.categories
        ]
        print(f"\n--- {label} ---")
        print("  Title:", title)
        print("  Status:", res.processing_status, "| Decision:", res.classification.decision_method, "| Duration(ms):", res.processing_duration_ms)
        print("  Relevance:", res.relevance.model_dump())
        print("  Mapped DB Categories:", mapped_ids)
        print("  Top3 Baseline:", sorted(res.classification.baseline_candidates.items(), key=lambda x: x[1], reverse=True)[:3])
        print("  Top3 ZeroShot:", sorted(res.classification.zeroshot_candidates.items(), key=lambda x: x[1], reverse=True)[:3])
        print("  Summary:", res.summary.model_dump())
        print("  Keywords:", res.keywords)
        print("  KIE:", res.key_information.model_dump())
        print("  Analysis:", res.content_analysis.model_dump())

    print("\n=== 4. REAL BASELINE & FALLBACK VERIFICATION ===")
    base_only = classify_article(ua[1386]["title"], ua[1386]["summary"])
    print("Baseline classify_article(1386):", base_only)
    fb_ai = run_nlp_pipeline(ua[1386]["title"], ua[1386]["summary"], config=DecisionConfig(enable_zeroshot=False))
    fb_neg = run_nlp_pipeline("Weather forecast for tomorrow", "Expect sunny skies.", config=DecisionConfig(enable_zeroshot=False))
    print("Fallback AI (1386):", fb_ai.processing_status, fb_ai.classification.fallback_used, fb_ai.classification.fallback_reason, [(c.category, c.confidence) for c in fb_ai.classification.categories])
    print("Fallback Weather:", fb_neg.processing_status, fb_neg.relevance.rejection_reason, fb_neg.classification.categories)
    print("Final RSS:", get_rss_mb(), "MB")


if __name__ == "__main__":
    main()
