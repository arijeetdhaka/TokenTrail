
import fcntl
import logging
import signal
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from apscheduler.schedulers.blocking import BlockingScheduler

AUTOMATION_DIR = Path(__file__).resolve().parents[1]
if str(AUTOMATION_DIR) not in sys.path:
    sys.path.insert(0, str(AUTOMATION_DIR))

from main import (
    run_rss_collection,
    run_github_collection,
    run_huggingface_collection,
    run_arxiv_collection
)

LOG_DIR = AUTOMATION_DIR / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
SCHEDULER_LOG_PATH = LOG_DIR / "scheduler.log"
LOCK_FILE_PATH = LOG_DIR / "scheduler.lock"
TIMEZONE_NAME = "Asia/Kolkata"
IST = ZoneInfo(TIMEZONE_NAME)

logger = logging.getLogger(__name__)


def configure_scheduler_logging(log_path: Path = SCHEDULER_LOG_PATH) -> logging.Logger:
    """Attach a dedicated FileHandler for scheduler.log and ensure console output without duplicates."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")

    root_logger = logging.getLogger()
    has_console_handler = any(
        isinstance(handler, logging.StreamHandler)
        and not isinstance(handler, logging.FileHandler)
        for handler in root_logger.handlers
    )
    if not has_console_handler:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(logging.INFO)
        console_handler.setFormatter(formatter)
        root_logger.addHandler(console_handler)

    for target_name in (__name__, "apscheduler"):
        target_logger = logging.getLogger(target_name)
        target_logger.setLevel(logging.INFO)
        has_file_handler = any(
            isinstance(handler, logging.FileHandler)
            and Path(getattr(handler, "baseFilename", "")) == log_path.resolve()
            for handler in target_logger.handlers
        )
        if not has_file_handler:
            file_handler = logging.FileHandler(log_path, encoding="utf-8")
            file_handler.setLevel(logging.INFO)
            file_handler.setFormatter(formatter)
            target_logger.addHandler(file_handler)

    return logger


def execute_job(job_name, collection_function):
    """Run a scheduled job safely and report completion, partial errors, or failure."""
    logger.info("%s scheduled job started", job_name)

    try:
        result = collection_function()
        if isinstance(result, dict) and (
            not result.get("collection_ok", True)
            or not result.get("upload_ok", True)
        ):
            logger.warning(
                "%s scheduled job finished with errors "
                "(collection_ok=%s, upload_ok=%s, records=%s)",
                job_name,
                result.get("collection_ok"),
                result.get("upload_ok"),
                result.get("records", 0)
            )
        else:
            logger.info("%s scheduled job completed successfully", job_name)

    except Exception:
        logger.exception("%s scheduled job failed", job_name)


def create_scheduler(
    run_immediately: bool = True,
    job_functions: dict | None = None,
    interval_overrides: dict | None = None,
    scheduler_cls=BlockingScheduler
):
    """Create and configure the TokenTrail APScheduler instance with all four jobs."""
    functions = {
        "rss": run_rss_collection,
        "github": run_github_collection,
        "huggingface": run_huggingface_collection,
        "arxiv": run_arxiv_collection,
    }
    if job_functions:
        functions.update(job_functions)

    intervals = {
        "rss": {"minutes": 30},
        "github": {"hours": 6},
        "huggingface": {"hours": 6},
        "arxiv": {"hours": 24},
    }
    if interval_overrides:
        intervals.update(interval_overrides)

    scheduler = scheduler_cls(
        timezone=TIMEZONE_NAME,
        job_defaults={
            "coalesce": True,
            "max_instances": 1,
            "misfire_grace_time": 300,
        }
    )

    startup_time = datetime.now(IST) if run_immediately else None

    job_specs = [
        ("rss_collection", "RSS", functions["rss"], intervals["rss"]),
        ("github_collection", "GitHub", functions["github"], intervals["github"]),
        ("huggingface_collection", "Hugging Face", functions["huggingface"], intervals["huggingface"]),
        ("arxiv_collection", "arXiv", functions["arxiv"], intervals["arxiv"]),
    ]

    for job_id, job_name, func, trigger_kwargs in job_specs:
        add_kwargs = {
            "trigger": "interval",
            "args": [job_name, func],
            "id": job_id,
            "max_instances": 1,
            "coalesce": True,
            "misfire_grace_time": 300,
            **trigger_kwargs,
        }
        if startup_time is not None:
            add_kwargs["next_run_time"] = startup_time

        scheduler.add_job(execute_job, **add_kwargs)

    return scheduler


def acquire_scheduler_lock(lock_path: Path = LOCK_FILE_PATH):
    """Prevent two scheduler processes from running simultaneously on the same host."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_file = open(lock_path, "w", encoding="utf-8")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock_file.close()
        raise RuntimeError(
            f"Another TokenTrail scheduler instance is already running (lock: {lock_path})."
        )
    lock_file.write(str(sys.argv[0]))
    lock_file.flush()
    return lock_file


def main():
    configure_scheduler_logging()

    try:
        lock_file = acquire_scheduler_lock()
    except RuntimeError as error:
        logger.error("%s", error)
        print(error)
        sys.exit(1)

    scheduler = create_scheduler()

    def _handle_sigterm(signum, frame):
        raise SystemExit(0)

    previous_sigterm = signal.signal(signal.SIGTERM, _handle_sigterm)

    print("TokenTrail scheduler started.")
    print("RSS: Every 30 minutes")
    print("GitHub: Every 6 hours")
    print("Hugging Face: Every 6 hours")
    print("arXiv: Every 24 hours")

    logger.info("TokenTrail scheduler started")

    try:
        scheduler.start()

    except (KeyboardInterrupt, SystemExit):
        if scheduler.running:
            scheduler.shutdown(wait=False)
        logger.info("TokenTrail scheduler stopped")
        print("TokenTrail scheduler stopped")

    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        lock_file.close()


if __name__ == "__main__":
    main()
