"""Run valhalla/distilbart-mnli-12-3 on validation_benchmark.json inside .venv-nlp.

Saves raw relevance and 13-category scores to backend/data/val_zeroshot_scores.json
so threshold sweeps and hybrid comparisons can be run without re-running inference.
"""
import json
import time
from pathlib import Path

from transformers import pipeline

BACKEND_DIR = Path(__file__).resolve().parents[1]
BENCHMARK_PATH = BACKEND_DIR / "data" / "validation_benchmark.json"
OUTPUT_PATH = BACKEND_DIR / "data" / "val_zeroshot_scores.json"

MODEL_NAME = "valhalla/distilbart-mnli-12-3"

RELEVANCE_POS = "artificial intelligence, machine learning, neural networks, or AI models and tools"
RELEVANCE_NEG = "general news unrelated to artificial intelligence such as weather, sports, cooking, finance, or databases"

# Disambiguated concise hypotheses mapped back to exact DB category names.
# Designed to avoid lexical traps seen in Step 1 (e.g., "OpenAI" -> "Open Source AI",
# "computer-use" -> "Computer Vision", or "autonomous" -> "Robotics").
CATEGORY_PROMPTS = {
    "Machine Learning": "machine learning algorithms, forecasting, tabular or statistical ML models",
    "Deep Learning": "deep neural networks, transformers, reinforcement learning, or training architectures",
    "Generative AI": "generative AI creating images, video, audio, or synthetic media",
    "Large Language Models": "large language models such as GPT, Gemini, Claude, or foundation text models",
    "AI Agents": "autonomous AI agents, coding agents, tool use, or multi-step agentic workflows",
    "Research and Breakthroughs": "scientific AI research paper, benchmark study, or novel technical discovery",
    "Open Source AI": "publicly released open-source code, open-weight model, or open dataset on GitHub",
    "AI Tools and Frameworks": "developer tools, SDKs, APIs, plugins, libraries, or software frameworks",
    "Computer Vision": "computer vision, images, video understanding, medical imaging, or 3D visual perception",
    "Natural Language Processing": "natural language processing, speech, voice, text understanding, or language tasks",
    "Robotics": "physical robots, robot hands, humanoid robotics, or embodied hardware",
    "AI Companies and Industry": "company partnerships, business adoption, policy, safety initiatives, or enterprise strategy",
    "Model Releases and Updates": "a new AI model release, version launch, or product feature announcement",
}


def main() -> None:
    bench = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
    items = bench["items"]

    t0 = time.perf_counter()
    clf = pipeline("zero-shot-classification", model=MODEL_NAME, device=-1)
    load_sec = round(time.perf_counter() - t0, 3)
    print(f"Loaded {MODEL_NAME} in {load_sec}s", flush=True)

    prompt_to_cat = {prompt: cat for cat, prompt in CATEGORY_PROMPTS.items()}
    candidate_prompts = list(CATEGORY_PROMPTS.values())

    records = []
    rel_times = []
    cat_times = []

    for idx, item in enumerate(items, start=1):
        title = (item.get("title") or "").strip()
        summary = (item.get("summary") or "").strip()
        text = f"{title}. {summary}".strip(". ") if summary else title

        if not text:
            records.append(
                {
                    "id": item["id"],
                    "relevance_ai": 0.0,
                    "relevance_non_ai": 1.0,
                    "category_scores": {cat: 0.0 for cat in CATEGORY_PROMPTS},
                    "latency_sec": {"relevance": 0.0, "classification": 0.0},
                }
            )
            continue

        t1 = time.perf_counter()
        rel = clf(text, candidate_labels=[RELEVANCE_POS, RELEVANCE_NEG], multi_label=False)
        dt_rel = round(time.perf_counter() - t1, 3)
        rel_times.append(dt_rel)
        rel_map = dict(zip(rel["labels"], rel["scores"]))

        t2 = time.perf_counter()
        cat_out = clf(
            text,
            candidate_labels=candidate_prompts,
            hypothesis_template="This article is about {}.",
            multi_label=True,
        )
        dt_cat = round(time.perf_counter() - t2, 3)
        cat_times.append(dt_cat)

        cat_scores = {
            prompt_to_cat[lbl]: round(float(sc), 4)
            for lbl, sc in zip(cat_out["labels"], cat_out["scores"])
        }

        records.append(
            {
                "id": item["id"],
                "relevance_ai": round(float(rel_map[RELEVANCE_POS]), 4),
                "relevance_non_ai": round(float(rel_map[RELEVANCE_NEG]), 4),
                "category_scores": cat_scores,
                "latency_sec": {"relevance": dt_rel, "classification": dt_cat},
            }
        )

        if idx % 10 == 0 or idx == len(items):
            top_cat = max(cat_scores.items(), key=lambda x: x[1])
            print(
                f"[{idx}/{len(items)}] id={item['id']} rel={records[-1]['relevance_ai']:.3f} "
                f"top1={top_cat[0]} ({top_cat[1]:.3f})",
                flush=True,
            )

    payload = {
        "model": MODEL_NAME,
        "load_seconds": load_sec,
        "avg_relevance_sec": round(sum(rel_times) / max(1, len(rel_times)), 3),
        "avg_classification_sec": round(sum(cat_times) / max(1, len(cat_times)), 3),
        "records": records,
    }
    OUTPUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Saved zero-shot scores to:", OUTPUT_PATH, flush=True)


if __name__ == "__main__":
    main()
