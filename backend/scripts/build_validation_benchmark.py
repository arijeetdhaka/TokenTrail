"""Build a leak-free, human-verified validation benchmark for TokenTrail NLP.

Combines 55 unseen live articles from backend/data/unclassified_articles.json
with 20 controlled non-AI negative and edge/junk examples.
"""
import json
from collections import Counter
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
UNCLASSIFIED_PATH = BACKEND_DIR / "data" / "unclassified_articles.json"
OUTPUT_PATH = BACKEND_DIR / "data" / "validation_benchmark.json"

VALID_CATEGORIES = {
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
}

# Human-verified multi-label annotations for 55 unseen live articles
# (all verified directly against title + RSS summary in unclassified_articles.json)
LIVE_ANNOTATIONS: list[tuple[int, str, list[str]]] = [
    # Generative AI / Vision / Video / Releases
    (32, "relevant", ["Generative AI", "Computer Vision", "Model Releases and Updates", "AI Tools and Frameworks"]),
    (135, "relevant", ["Generative AI", "Computer Vision", "AI Companies and Industry"]),
    (1408, "relevant", ["Generative AI", "Computer Vision", "Research and Breakthroughs"]),
    (1390, "relevant", ["Computer Vision", "Natural Language Processing", "Research and Breakthroughs"]),
    (1391, "relevant", ["Computer Vision", "Research and Breakthroughs"]),
    (1392, "relevant", ["Computer Vision", "Research and Breakthroughs"]),
    (1401, "relevant", ["Computer Vision", "Research and Breakthroughs"]),
    (1388, "relevant", ["Computer Vision", "Machine Learning", "Research and Breakthroughs"]),
    # Voice / NLP / LLMs
    (166, "relevant", ["AI Agents", "Natural Language Processing", "AI Tools and Frameworks"]),
    (169, "relevant", ["Natural Language Processing", "Generative AI", "Model Releases and Updates", "AI Tools and Frameworks"]),
    (1394, "relevant", ["Large Language Models", "Natural Language Models" if False else "Natural Language Processing", "Research and Breakthroughs"]),
    (1395, "relevant", ["Large Language Models", "Research and Breakthroughs"]),
    (1396, "relevant", ["Large Language Models", "Natural Language Processing", "Research and Breakthroughs"]),
    (1398, "relevant", ["Large Language Models", "AI Agents", "Research and Breakthroughs"]),
    (1402, "relevant", ["Large Language Models", "Natural Language Processing", "Machine Learning"]),
    (1412, "relevant", ["Large Language Models", "AI Companies and Industry"]),
    (1426, "relevant", ["Large Language Models", "Model Releases and Updates", "AI Tools and Frameworks"]),
    (1441, "relevant", ["Large Language Models", "Research and Breakthroughs"]),
    # Open Source AI
    (110, "relevant", ["Research and Breakthroughs", "Open Source AI"]),
    (305, "relevant", ["Open Source AI", "AI Tools and Frameworks", "AI Companies and Industry"]),
    (411, "relevant", ["Open Source AI", "AI Agents", "AI Tools and Frameworks"]),
    (422, "relevant", ["Open Source AI", "Natural Language Processing", "Model Releases and Updates"]),
    (1399, "relevant", ["Open Source AI", "Machine Learning", "AI Tools and Frameworks"]),
    (1404, "relevant", ["Open Source AI", "Machine Learning", "AI Tools and Frameworks"]),
    # Robotics + robots.txt trap
    (1241, "relevant", ["Robotics", "Deep Learning", "Machine Learning", "Research and Breakthroughs"]),
    (1250, "relevant", ["Robotics", "AI Companies and Industry"]),
    (1282, "relevant", ["Robotics", "Machine Learning", "Research and Breakthroughs"]),
    (45, "relevant", ["AI Companies and Industry"]),  # robots.txt policy - NOT Robotics!
    # AI Agents & Coding Tools
    (580, "relevant", ["AI Agents", "Machine Learning", "AI Companies and Industry"]),
    (693, "relevant", ["AI Agents", "AI Tools and Frameworks", "Model Releases and Updates"]),
    (822, "relevant", ["AI Agents", "Large Language Models", "Model Releases and Updates"]),
    (1415, "relevant", ["AI Tools and Frameworks", "AI Agents"]),
    (1416, "relevant", ["AI Tools and Frameworks"]),
    (1421, "relevant", ["AI Agents", "Research and Breakthroughs"]),
    (1428, "relevant", ["AI Tools and Frameworks", "Model Releases and Updates"]),
    (1437, "relevant", ["AI Agents", "AI Tools and Frameworks", "Model Releases and Updates"]),
    # Machine Learning / Deep Learning / Research
    (643, "relevant", ["Deep Learning", "Research and Breakthroughs"]),
    (1386, "relevant", ["Generative AI", "Machine Learning", "Research and Breakthroughs"]),  # weather forecasting with AI
    (1387, "relevant", ["Deep Learning", "Machine Learning", "Research and Breakthroughs"]),
    (1389, "relevant", ["Machine Learning", "Research and Breakthroughs"]),
    (1393, "relevant", ["Machine Learning", "Research and Breakthroughs"]),
    (1397, "relevant", ["Machine Learning", "Deep Learning", "AI Tools and Frameworks"]),
    (1403, "relevant", ["Machine Learning", "Research and Breakthroughs"]),
    (1405, "relevant", ["Deep Learning", "Machine Learning", "AI Tools and Frameworks"]),
    (1406, "relevant", ["Deep Learning", "Machine Learning", "Research and Breakthroughs"]),
    (1407, "relevant", ["Machine Learning", "Research and Breakthroughs"]),
    (1410, "relevant", ["Deep Learning", "Machine Learning", "Research and Breakthroughs"]),
    # AI Companies & Industry
    (1420, "relevant", ["AI Companies and Industry"]),
    (1430, "relevant", ["AI Companies and Industry"]),
    (1432, "relevant", ["AI Companies and Industry", "AI Tools and Frameworks"]),
    (1435, "relevant", ["AI Companies and Industry"]),
    (1439, "relevant", ["AI Companies and Industry"]),
    # Title-only (empty summary) real AI articles
    (295, "relevant", ["Research and Breakthroughs"]),
    (397, "relevant", ["Model Releases and Updates", "Large Language Models"]),
    (479, "relevant", ["AI Companies and Industry", "AI Tools and Frameworks"]),
    (1438, "relevant", ["AI Agents"]),
]

NEGATIVE_AND_EDGE_CASES: list[dict] = [
    {"id": "neg_01", "title": "Weather forecast for tomorrow", "summary": "Expect sunny skies and mild afternoon winds across the valley.", "source": "Local Weather", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_02", "title": "Premier League weekend match results", "summary": "Arsenal defeated Chelsea 2-1 after two late second-half goals at Emirates Stadium.", "source": "Sports Desk", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_03", "title": "Easy homemade sourdough bread recipe", "summary": "Mix flour, water, sea salt, and active starter, then bake in a preheated Dutch oven for 45 minutes.", "source": "Food Blog", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_04", "title": "Central bank keeps interest rates unchanged amid cooling inflation", "summary": "Policymakers voted to hold benchmark borrowing rates steady while monitoring housing costs and employment figures.", "source": "Finance Daily", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_05", "title": "Top 10 national parks to visit this autumn", "summary": "Plan a scenic road trip through colorful fall foliage, mountain trails, and lakeside campgrounds.", "source": "Travel Weekly", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_06", "title": "New ergonomic office chair review", "summary": "We tested lumbar support, breathable mesh, and adjustable armrests across eight hours of daily desk work.", "source": "Gear Review", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_07", "title": "Lithium battery recycling plant opens in Ohio", "summary": "The facility recovers nickel and cobalt from electric vehicle battery packs for domestic manufacturing.", "source": "Industry Wire", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_08", "title": "USB-C fast charger recall issued over overheating risk", "summary": "Consumers should stop using affected 65W wall adapters and contact the manufacturer for a free replacement.", "source": "Consumer Alert", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_09", "title": "Quarterly smartphone shipment numbers decline 3 percent", "summary": "Supply chain analysts report slower handset upgrades in Europe and North America during the third quarter.", "source": "Tech Market", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_10", "title": "Limited time 70% off flash sale on winter jackets", "summary": "Shop coats, boots, and accessories online today with free shipping on orders over fifty dollars.", "source": "Promo Feed", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_11", "title": "Mediterranean diet linked to better cardiovascular health", "summary": "A 10-year observational study tracked olive oil, fish, and whole grain consumption among 12,000 adults.", "source": "Health Digest", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_12", "title": "City council approves new downtown bike lane network", "summary": "Construction begins next spring to add twelve miles of protected cycling paths along major avenues.", "source": "Metro News", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_13", "title": "PostgreSQL 18 adds asynchronous I/O improvements", "summary": "Database engineers gain faster sequential scans and improved vacuum performance in the latest relational database release.", "source": "DB Weekly", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_14", "title": "Kubernetes 1.32 deprecates legacy ingress annotations", "summary": "Cluster administrators should migrate routing rules to Gateway API resources before upgrading production nodes.", "source": "Cloud Ops", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    {"id": "neg_15", "title": "NASA telescope captures high-resolution image of distant galaxy", "summary": "Astronomers analyzed infrared spectra to estimate star formation rates ten billion light-years away.", "source": "Space News", "origin": "negative_control", "expected_status": "rejected", "expected_categories": []},
    # Edge / junk / insufficient content
    {"id": 1445, "title": "string", "summary": "string", "source": "string", "origin": "edge_junk", "expected_status": "insufficient_content", "expected_categories": []},
    {"id": "edge_empty_1", "title": "", "summary": "", "source": "Unknown", "origin": "edge_junk", "expected_status": "insufficient_content", "expected_categories": []},
    {"id": "edge_null_1", "title": "null", "summary": "", "source": "Test", "origin": "edge_junk", "expected_status": "insufficient_content", "expected_categories": []},
    {"id": "edge_short_1", "title": "Update", "summary": "", "source": "OpenAI", "origin": "edge_junk", "expected_status": "insufficient_content", "expected_categories": []},
]


def main() -> None:
    raw = {a["id"]: a for a in json.loads(UNCLASSIFIED_PATH.read_text(encoding="utf-8"))}

    items = []
    seen_ids = set()
    for article_id, status, categories in LIVE_ANNOTATIONS:
        assert article_id in raw, f"Missing live article {article_id}"
        assert article_id not in seen_ids, f"Duplicate ID {article_id}"
        for cat in categories:
            assert cat in VALID_CATEGORIES, f"Invalid category {cat}"
        seen_ids.add(article_id)
        art = raw[article_id]
        items.append(
            {
                "id": article_id,
                "title": (art.get("title") or "").strip(),
                "summary": (art.get("summary") or "").strip(),
                "source": (art.get("source") or "").strip(),
                "url": art.get("url") or "",
                "origin": "live_rss",
                "expected_status": status,
                "expected_categories": categories,
            }
        )

    items.extend(NEGATIVE_AND_EDGE_CASES)

    cat_counts = Counter(c for item in items for c in item["expected_categories"])
    status_counts = Counter(item["expected_status"] for item in items)

    payload = {
        "schema_version": "1.0",
        "description": "Human-verified, leak-free TokenTrail evaluation dataset (unseen live RSS + negative/edge controls).",
        "total_items": len(items),
        "status_counts": dict(status_counts),
        "category_counts": dict(cat_counts.most_common()),
        "items": items,
    }
    OUTPUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {len(items)} benchmark items to {OUTPUT_PATH}")
    print("Status counts:", dict(status_counts))
    print("Categories covered:", len(cat_counts), "/ 13")
    for k, v in cat_counts.most_common():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
