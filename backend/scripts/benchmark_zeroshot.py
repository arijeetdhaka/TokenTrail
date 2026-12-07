"""Benchmark valhalla/distilbart-mnli-12-3 on CPU inside .venv-nlp.

Measures load time, RSS memory, per-article latency, raw category names vs.
descriptive labels, and relevance filtering on sample TokenTrail articles and
non-AI negative examples.
"""
import ctypes
import ctypes.wintypes
import json
import os
import sys
import time
from pathlib import Path

import torch
import transformers
from transformers import pipeline

BACKEND_DIR = Path(__file__).resolve().parents[1]
UNCLASSIFIED_PATH = BACKEND_DIR / "data" / "unclassified_articles.json"
OUTPUT_PATH = BACKEND_DIR / "data" / "zeroshot_benchmark.json"

MODEL_NAME = "valhalla/distilbart-mnli-12-3"

# Exact 14 categories seeded in backend/app/seed.py
CATEGORIES = [
    "AI News",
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

# Descriptive candidate phrases mapped back to exact DB category names
CATEGORY_DESCRIPTIONS = {
    "AI News": "general artificial intelligence news and announcements",
    "Machine Learning": "machine learning algorithms, training methods, and data science",
    "Deep Learning": "deep neural networks, representation learning, and model architectures",
    "Generative AI": "generative artificial intelligence creating text, images, audio, or video",
    "Large Language Models": "large language models, GPT, foundation text models, and prompting",
    "AI Agents": "autonomous AI agents, tool calling, multi-step planning, and workflows",
    "Research and Breakthroughs": "scientific AI research papers, benchmarks, and technical breakthroughs",
    "Open Source AI": "open-source AI models, open weights, public datasets, and community releases",
    "AI Tools and Frameworks": "AI developer tools, coding assistants, SDKs, APIs, and software frameworks",
    "Computer Vision": "computer vision, image recognition, object detection, and visual AI",
    "Natural Language Processing": "natural language processing, text understanding, translation, and speech",
    "Robotics": "robotics, humanoid robots, embodied AI, and autonomous physical machines",
    "AI Companies and Industry": "AI companies, partnerships, funding, enterprise adoption, and industry strategy",
    "Model Releases and Updates": "new AI model version releases, product launches, and capability updates",
}

RELEVANCE_LABELS = [
    "artificial intelligence, machine learning, or AI software and research",
    "non-AI topic such as weather, sports, cooking, politics, or placeholder text",
]


def get_process_rss_mb() -> float | None:
    """Return current process working set RSS in MB on Windows."""
    if os.name != "nt":
        return None

    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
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
        ]

    counters = PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
    handle = ctypes.windll.kernel32.GetCurrentProcess()
    ok = ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
    if not ok:
        return None
    return round(counters.WorkingSetSize / (1024 * 1024), 2)


def select_sample_articles() -> list[dict]:
    """Build a small deterministic benchmark set: unit cases, negatives, and real TokenTrail items."""
    samples = [
        {
            "sample_id": "unit_gpt",
            "group": "unit_positive",
            "title": "OpenAI releases a new GPT model",
            "text": "OpenAI releases a new GPT model. The new generative AI model improves language generation.",
        },
        {
            "sample_id": "unit_dl",
            "group": "unit_positive",
            "title": "New research on neural networks",
            "text": "New research on neural networks. Researchers developed a deep learning model.",
        },
        {
            "sample_id": "unit_robotics",
            "group": "unit_positive",
            "title": "New humanoid robot introduced",
            "text": "New humanoid robot introduced. The robotics company developed an autonomous robot.",
        },
        {
            "sample_id": "neg_weather",
            "group": "negative",
            "title": "Weather forecast for tomorrow",
            "text": "Weather forecast for tomorrow. Expect sunny skies.",
        },
        {
            "sample_id": "neg_sports",
            "group": "negative",
            "title": "Premier League weekend match results",
            "text": "Premier League weekend match results. Arsenal defeated Chelsea 2-1 after two second-half goals.",
        },
        {
            "sample_id": "neg_cooking",
            "group": "negative",
            "title": "Easy homemade sourdough bread recipe",
            "text": "Easy homemade sourdough bread recipe. Mix flour, water, salt, and starter and bake in a Dutch oven.",
        },
    ]

    if UNCLASSIFIED_PATH.exists():
        raw = json.loads(UNCLASSIFIED_PATH.read_text(encoding="utf-8"))
        # Pick placeholder, empty-summary, Google AI, and OpenAI articles
        picked = []
        seen_ids = set()

        def pick_first(predicate, count=1):
            found = 0
            for item in raw:
                if item["id"] in seen_ids:
                    continue
                if predicate(item):
                    picked.append(item)
                    seen_ids.add(item["id"])
                    found += 1
                    if found >= count:
                        break

        pick_first(lambda a: (a.get("title") or "").strip().lower() == "string", count=1)
        pick_first(lambda a: not (a.get("summary") or "").strip(), count=2)
        pick_first(lambda a: a.get("source") == "Google AI" and len(a.get("summary") or "") > 50, count=3)
        pick_first(lambda a: a.get("source") == "OpenAI" and len(a.get("summary") or "") > 50, count=4)

        for item in picked:
            title = (item.get("title") or "").strip()
            summary = (item.get("summary") or "").strip()
            samples.append(
                {
                    "sample_id": f"live_{item['id']}",
                    "group": "live_rss",
                    "source": item.get("source"),
                    "title": title,
                    "text": f"{title}. {summary}".strip(". ") if summary else title,
                }
            )

    return samples


def main() -> None:
    print(f"Python: {sys.version.split()[0]}")
    print(f"torch: {torch.__version__}, transformers: {transformers.__version__}")
    print(f"CUDA available: {torch.cuda.is_available()}")

    rss_before = get_process_rss_mb()
    t0 = time.perf_counter()
    classifier = pipeline(
        "zero-shot-classification",
        model=MODEL_NAME,
        device=-1,
    )
    load_seconds = round(time.perf_counter() - t0, 3)
    rss_after_load = get_process_rss_mb()
    print(f"Loaded {MODEL_NAME} in {load_seconds}s | RSS before={rss_before} MB, after={rss_after_load} MB")

    samples = select_sample_articles()
    desc_to_cat = {desc: cat for cat, desc in CATEGORY_DESCRIPTIONS.items()}
    desc_labels = list(CATEGORY_DESCRIPTIONS.values())

    results = []
    rel_latencies = []
    raw_latencies = []
    desc_latencies = []

    for idx, sample in enumerate(samples, start=1):
        text = sample["text"]

        t1 = time.perf_counter()
        rel_out = classifier(text, candidate_labels=RELEVANCE_LABELS, multi_label=False)
        rel_dt = round(time.perf_counter() - t1, 3)
        rel_latencies.append(rel_dt)

        t2 = time.perf_counter()
        raw_out = classifier(text, candidate_labels=CATEGORIES, multi_label=True)
        raw_dt = round(time.perf_counter() - t2, 3)
        raw_latencies.append(raw_dt)

        t3 = time.perf_counter()
        desc_out = classifier(text, candidate_labels=desc_labels, multi_label=True)
        desc_dt = round(time.perf_counter() - t3, 3)
        desc_latencies.append(desc_dt)

        rel_scores = dict(zip(rel_out["labels"], [round(float(s), 4) for s in rel_out["scores"]]))
        raw_top5 = [
            {"category": lbl, "score": round(float(sc), 4)}
            for lbl, sc in list(zip(raw_out["labels"], raw_out["scores"]))[:5]
        ]
        desc_top5 = [
            {"category": desc_to_cat[lbl], "score": round(float(sc), 4)}
            for lbl, sc in list(zip(desc_out["labels"], desc_out["scores"]))[:5]
        ]

        record = {
            "sample_id": sample["sample_id"],
            "group": sample["group"],
            "title": sample["title"],
            "text_len": len(text),
            "relevance_ai_score": rel_scores[RELEVANCE_LABELS[0]],
            "relevance_non_ai_score": rel_scores[RELEVANCE_LABELS[1]],
            "raw_top5": raw_top5,
            "desc_top5": desc_top5,
            "latencies_sec": {"relevance": rel_dt, "raw_14": raw_dt, "desc_14": desc_dt},
        }
        results.append(record)
        print(
            f"[{idx}/{len(samples)}] {sample['sample_id']} | "
            f"ai_rel={record['relevance_ai_score']:.3f} | "
            f"raw_top1={raw_top5[0]['category']} ({raw_top5[0]['score']:.3f}) | "
            f"desc_top1={desc_top5[0]['category']} ({desc_top5[0]['score']:.3f}) | "
            f"dt_desc={desc_dt}s"
        )

    rss_after_infer = get_process_rss_mb()
    summary = {
        "model": MODEL_NAME,
        "python": sys.version.split()[0],
        "torch": torch.__version__,
        "transformers": transformers.__version__,
        "device": "cpu",
        "load_seconds": load_seconds,
        "rss_mb": {
            "before_load": rss_before,
            "after_load": rss_after_load,
            "after_inference": rss_after_infer,
        },
        "avg_latency_sec": {
            "relevance_2labels": round(sum(rel_latencies) / len(rel_latencies), 3),
            "raw_14labels": round(sum(raw_latencies) / len(raw_latencies), 3),
            "desc_14labels": round(sum(desc_latencies) / len(desc_latencies), 3),
        },
        "samples": results,
    }

    OUTPUT_PATH.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\nSaved benchmark report to:", OUTPUT_PATH)
    print("RSS after inference:", rss_after_infer, "MB")
    print("Avg latency (s):", summary["avg_latency_sec"])


if __name__ == "__main__":
    main()
