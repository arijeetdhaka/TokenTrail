
import json
import logging
import sys
from pathlib import Path
from datetime import datetime, timezone

from services.backend_client import (
    send_articles,
    send_explore_items
)

from collectors.rss_collector import (
    collect_rss_news,
    remove_duplicates,
    normalize_articles
)

from collectors.github_collector import (
    collect_github_repositories,
    remove_duplicate_repositories
)

from collectors.huggingface_collector import (
    collect_huggingface_models,
    remove_duplicate_models
)

from collectors.arxiv_collector import (
    collect_arxiv_papers,
    remove_duplicate_papers
)


BASE_DIR = Path(__file__).resolve().parent

DATA_DIR = BASE_DIR / "data"
LOG_DIR = BASE_DIR / "logs"

DATA_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "automation.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ]
)

logger = logging.getLogger(__name__)


def save_data(filename, records):

    output_file = DATA_DIR / filename

    existing_records = []

    if output_file.exists():
        with open(output_file, "r", encoding="utf-8") as file:
            existing_records = json.load(file)

    unique_records = {}

    for record in existing_records:

        record_id = (
            record.get("url")
            or record.get("model_id")
            or record.get("name")
        )

        if record_id:
            unique_records[record_id] = record

    current_time = datetime.now(timezone.utc).isoformat()

    for record in records:

        record_id = (
            record.get("url")
            or record.get("model_id")
            or record.get("name")
        )

        if not record_id:
            continue

        old_record = unique_records.get(record_id)

        if old_record:
            record["first_discovered_at"] = (
                old_record.get("first_discovered_at")
                or old_record.get("collected_at")
                or current_time
            )
        else:
            record["first_discovered_at"] = current_time

        record["last_updated_at"] = current_time

        unique_records[record_id] = record

    final_records = list(unique_records.values())

    with open(output_file, "w", encoding="utf-8") as file:
        json.dump(
            final_records,
            file,
            indent=4,
            ensure_ascii=False
        )

    logger.info(
        "Received %s records. Total unique records: %s in %s",
        len(records),
        len(final_records),
        filename
    )

    print(
        f"Received {len(records)} records. "
        f"Total unique records: {len(final_records)} "
        f"in {filename}"
    )


def run_rss_collection():

    logger.info("RSS collection started")

    rss_sources = [
        {
            "name": "OpenAI",
            "url": "https://openai.com/news/rss.xml"
        },
        {
            "name": "Google AI",
            "url": "https://blog.research.google/feeds/posts/default"
        }
    ]

    all_news = []
    failed_sources = 0

    for source in rss_sources:

        try:
            news = collect_rss_news(
                source["url"],
                source["name"]
            )

            for article in news:
                article["source_url"] = source["url"]

            all_news.extend(news)

        except Exception:
            failed_sources += 1
            logger.exception(
                "RSS collection failed for %s",
                source["name"]
            )

    all_news = remove_duplicates(all_news)
    all_news = normalize_articles(all_news)

    for article in all_news:

        if not article.get("source_url"):

            article["source_url"] = next(
                (
                    source["url"]
                    for source in rss_sources
                    if source["name"] == article.get("source")
                ),
                None
            )

    save_data("raw_news.json", all_news)

    logger.info(
        "RSS collection completed. Articles: %s",
        len(all_news)
    )

    valid_articles = [
        article for article in all_news
        if (
            article.get("title")
            and article.get("url")
            and article.get("source")
            and article.get("source_url")
        )
    ]

    print(f"\n[RSS UPLOAD] Starting upload of {len(valid_articles)} articles to backend...")
    upload_ok = False
    try:
        result = send_articles(valid_articles)
        upload_ok = True

        logger.info(
            "RSS backend upload completed: %s",
            result
        )
        print(
            f"[RSS SUCCESS] Upload completed: "
            f"received={result.get('received', 0)}, "
            f"inserted={result.get('inserted', 0)}, "
            f"skipped={result.get('skipped', 0)}"
        )

    except Exception as error:
        logger.exception(
            "RSS backend upload failed. "
            "Local data remains saved."
        )
        print(f"[RSS FAILED] Upload failed: {error}")

    return {
        "collection_ok": failed_sources == 0,
        "upload_ok": upload_ok,
        "records": len(all_news)
    }


def run_github_collection():

    logger.info("GitHub collection started")

    github_topics = [
        "machine-learning",
        "generative-ai",
        "large-language-model",
        "ai-agents",
        "deep-learning"
    ]

    all_repositories = []
    failed_topics = 0

    for topic in github_topics:

        try:
            repositories = collect_github_repositories(
                topic,
                limit=10
            )

            all_repositories.extend(repositories)

        except Exception:
            failed_topics += 1
            logger.exception(
                "GitHub collection failed for topic: %s",
                topic
            )

    all_repositories = remove_duplicate_repositories(
        all_repositories
    )

    save_data(
        "github_repositories.json",
        all_repositories
    )

    logger.info(
        "GitHub collection completed. Repositories: %s",
        len(all_repositories)
    )

    explore_items = [
        {
            "type": "repo",
            "name": repository.get("name"),
            "url": repository.get("url"),
            "description": repository.get("description")
        }
        for repository in all_repositories
        if repository.get("name") and repository.get("url")
    ]

    print(f"\n[GitHub UPLOAD] Starting upload of {len(explore_items)} repositories to backend...")
    upload_ok = False
    try:
        result = send_explore_items(explore_items)
        upload_ok = True

        logger.info(
            "GitHub backend upload completed: %s",
            result
        )
        print(
            f"[GitHub SUCCESS] Upload completed: "
            f"received={result.get('received', 0)}, "
            f"inserted={result.get('inserted', 0)}, "
            f"skipped={result.get('skipped', 0)}"
        )

    except Exception as error:
        logger.exception(
            "GitHub backend upload failed. "
            "Local data remains saved."
        )
        print(f"[GitHub FAILED] Upload failed: {error}")

    return {
        "collection_ok": failed_topics == 0,
        "upload_ok": upload_ok,
        "records": len(all_repositories)
    }


def run_huggingface_collection():

    logger.info("Hugging Face collection started")

    huggingface_tasks = [
        "text-generation",
        "text-classification",
        "text-to-image",
        "image-classification",
        "sentence-similarity"
    ]

    all_models = []
    failed_tasks = 0

    for task in huggingface_tasks:

        try:
            models = collect_huggingface_models(
                task,
                limit=10
            )

            all_models.extend(models)

        except Exception:
            failed_tasks += 1
            logger.exception(
                "Hugging Face collection failed for task: %s",
                task
            )

    all_models = remove_duplicate_models(all_models)

    save_data(
        "huggingface_models.json",
        all_models
    )

    logger.info(
        "Hugging Face collection completed. Models: %s",
        len(all_models)
    )

    explore_items = [
        {
            "type": "model",
            "name": model.get("model_id"),
            "url": model.get("url"),
            "description": model.get("description")
        }
        for model in all_models
        if model.get("model_id") and model.get("url")
    ]

    print(f"\n[Hugging Face UPLOAD] Starting upload of {len(explore_items)} models to backend...")
    upload_ok = False
    try:
        result = send_explore_items(explore_items)
        upload_ok = True

        logger.info(
            "Hugging Face backend upload completed: %s",
            result
        )
        print(
            f"[Hugging Face SUCCESS] Upload completed: "
            f"received={result.get('received', 0)}, "
            f"inserted={result.get('inserted', 0)}, "
            f"skipped={result.get('skipped', 0)}"
        )

    except Exception as error:
        logger.exception(
            "Hugging Face backend upload failed. "
            "Local data remains saved."
        )
        print(f"[Hugging Face FAILED] Upload failed: {error}")

    return {
        "collection_ok": failed_tasks == 0,
        "upload_ok": upload_ok,
        "records": len(all_models)
    }


def run_arxiv_collection():

    logger.info("arXiv collection started")

    try:
        all_papers = collect_arxiv_papers(limit=50)

    except Exception:
        logger.exception("arXiv collection failed")
        return {
            "collection_ok": False,
            "upload_ok": False,
            "records": 0
        }

    all_papers = remove_duplicate_papers(all_papers)

    save_data(
        "arxiv_papers.json",
        all_papers
    )

    logger.info(
        "arXiv collection completed. Papers: %s",
        len(all_papers)
    )

    explore_items = [
        {
            "type": "paper",
            "name": paper.get("title"),
            "url": paper.get("url"),
            "description": paper.get("abstract")
        }
        for paper in all_papers
        if paper.get("title") and paper.get("url")
    ]

    print(f"\n[arXiv UPLOAD] Starting upload of {len(explore_items)} papers to backend...")
    upload_ok = False
    try:
        result = send_explore_items(explore_items)
        upload_ok = True

        logger.info(
            "arXiv backend upload completed: %s",
            result
        )
        print(
            f"[arXiv SUCCESS] Upload completed: "
            f"received={result.get('received', 0)}, "
            f"inserted={result.get('inserted', 0)}, "
            f"skipped={result.get('skipped', 0)}"
        )

    except Exception as error:
        logger.exception(
            "arXiv backend upload failed. "
            "Local data remains saved."
        )
        print(f"[arXiv FAILED] Upload failed: {error}")

    return {
        "collection_ok": True,
        "upload_ok": upload_ok,
        "records": len(all_papers)
    }


def run_all_collectors():

    print("\n========== TOKENTRAIL AUTOMATION STARTED ==========\n")

    logger.info("All collectors started")

    collection_jobs = [
        ("RSS", run_rss_collection),
        ("GitHub", run_github_collection),
        ("Hugging Face", run_huggingface_collection),
        ("arXiv", run_arxiv_collection)
    ]

    for job_name, job_function in collection_jobs:

        try:
            job_function()

        except Exception:
            logger.exception(
                "%s collection job failed",
                job_name
            )

    print("\n========== TOKENTRAIL AUTOMATION COMPLETED ==========\n")

    logger.info("All collection jobs finished")


if __name__ == "__main__":

    try:
        run_all_collectors()

    except Exception:
        logger.exception("TokenTrail automation failed")
