import logging
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.blocking import BlockingScheduler

AUTOMATION_DIR = Path(__file__).resolve().parents[1]
if str(AUTOMATION_DIR) not in sys.path:
    sys.path.insert(0, str(AUTOMATION_DIR))

import main
from scheduler import scheduler as sched_mod


class TestTokenTrailScheduler(unittest.TestCase):
    def test_01_scheduler_initialization_and_job_registration(self):
        scheduler = sched_mod.create_scheduler()
        self.assertIsInstance(scheduler, BlockingScheduler)
        self.assertEqual(str(scheduler.timezone), "Asia/Kolkata")

        jobs = {job.id: job for job in scheduler.get_jobs()}
        self.assertEqual(
            set(jobs.keys()),
            {
                "rss_collection",
                "github_collection",
                "huggingface_collection",
                "arxiv_collection",
            },
        )

        self.assertEqual(jobs["rss_collection"].trigger.interval, timedelta(minutes=30))
        self.assertEqual(jobs["github_collection"].trigger.interval, timedelta(hours=6))
        self.assertEqual(jobs["huggingface_collection"].trigger.interval, timedelta(hours=6))
        self.assertEqual(jobs["arxiv_collection"].trigger.interval, timedelta(hours=24))

        for job in jobs.values():
            self.assertEqual(job.max_instances, 1)
            self.assertTrue(job.coalesce)
            self.assertEqual(job.misfire_grace_time, 300)
            self.assertIsNotNone(job.next_run_time)
            self.assertEqual(str(job.next_run_time.tzinfo), "Asia/Kolkata")

    def test_02_utc_host_startup_jobs_do_not_misfire(self):
        old_tz = os.environ.get("TZ")
        os.environ["TZ"] = "UTC"
        if hasattr(time, "tzset"):
            time.tzset()

        try:
            ran = []
            scheduler = sched_mod.create_scheduler(
                run_immediately=True,
                job_functions={
                    "rss": lambda: ran.append("rss"),
                    "github": lambda: ran.append("github"),
                    "huggingface": lambda: ran.append("huggingface"),
                    "arxiv": lambda: ran.append("arxiv"),
                },
                scheduler_cls=BackgroundScheduler,
            )
            scheduler.start()
            time.sleep(0.5)
            scheduler.shutdown(wait=True)

            self.assertEqual(set(ran), {"rss", "github", "huggingface", "arxiv"})
        finally:
            if old_tz is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old_tz
            if hasattr(time, "tzset"):
                time.tzset()

    def test_03_logging_and_failure_isolation_in_short_interval_run(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "scheduler.log"
            sched_mod.configure_scheduler_logging(log_path)

            counts = {"rss": 0, "github": 0, "huggingface": 0, "arxiv": 0}

            def ok_rss():
                counts["rss"] += 1
                return {"collection_ok": True, "upload_ok": True, "records": 5}

            def failing_github():
                counts["github"] += 1
                raise RuntimeError("Simulated GitHub API failure")

            def partial_hf():
                counts["huggingface"] += 1
                return {"collection_ok": True, "upload_ok": False, "records": 3}

            def ok_arxiv():
                counts["arxiv"] += 1
                return {"collection_ok": True, "upload_ok": True, "records": 2}

            scheduler = sched_mod.create_scheduler(
                run_immediately=True,
                job_functions={
                    "rss": ok_rss,
                    "github": failing_github,
                    "huggingface": partial_hf,
                    "arxiv": ok_arxiv,
                },
                interval_overrides={
                    "rss": {"seconds": 1},
                    "github": {"seconds": 1},
                    "huggingface": {"seconds": 1},
                    "arxiv": {"seconds": 1},
                },
                scheduler_cls=BlockingScheduler,
            )

            def stop_soon():
                time.sleep(1.5)
                if scheduler.running:
                    scheduler.shutdown(wait=True)

            stopper = threading.Thread(target=stop_soon, daemon=True)
            stopper.start()
            scheduler.start()
            stopper.join(timeout=2)

            # All four jobs should have executed at least twice (startup + 1s interval)
            for key, value in counts.items():
                self.assertGreaterEqual(value, 2, f"{key} ran {value} times")

            # Cleanly flush/remove temporary handler
            for target_name in (sched_mod.__name__, "apscheduler"):
                target_logger = logging.getLogger(target_name)
                for handler in list(target_logger.handlers):
                    if getattr(handler, "baseFilename", "") == str(log_path.resolve()):
                        handler.flush()
                        handler.close()
                        target_logger.removeHandler(handler)

            log_text = log_path.read_text(encoding="utf-8")
            self.assertIn("RSS scheduled job started", log_text)
            self.assertIn("RSS scheduled job completed successfully", log_text)
            self.assertIn("GitHub scheduled job failed", log_text)
            self.assertIn("Simulated GitHub API failure", log_text)
            self.assertIn("Hugging Face scheduled job finished with errors", log_text)
            self.assertIn("arXiv scheduled job completed successfully", log_text)

    def test_04_max_instances_prevents_overlapping_executions(self):
        active = 0
        max_active = 0
        lock = threading.Lock()

        def slow_job():
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
            time.sleep(1.4)
            with lock:
                active -= 1
            return {"collection_ok": True, "upload_ok": True, "records": 1}

        scheduler = sched_mod.create_scheduler(
            run_immediately=True,
            job_functions={
                "rss": slow_job,
                "github": lambda: {"collection_ok": True, "upload_ok": True, "records": 0},
                "huggingface": lambda: {"collection_ok": True, "upload_ok": True, "records": 0},
                "arxiv": lambda: {"collection_ok": True, "upload_ok": True, "records": 0},
            },
            interval_overrides={
                "rss": {"seconds": 1},
                "github": {"hours": 6},
                "huggingface": {"hours": 6},
                "arxiv": {"hours": 24},
            },
            scheduler_cls=BackgroundScheduler,
        )
        scheduler.start()
        time.sleep(1.6)
        scheduler.shutdown(wait=True)

        self.assertEqual(max_active, 1)

    def test_05_collector_integration_with_mocked_apis_and_temp_data_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_data_dir = Path(tmpdir)
            uploaded_articles = []
            uploaded_explore = []

            def fake_rss(url, source_name):
                return [{
                    "title": f"{source_name} Test Article",
                    "source": source_name,
                    "url": f"https://example.com/{source_name.lower().replace(' ', '-')}",
                    "published_at": "2026-12-06T10:00:00Z",
                    "summary": "Test summary",
                    "collected_at": "2026-12-06T10:00:00Z",
                }]

            def fake_github(topic, limit=10):
                return [{
                    "name": f"org/{topic}-repo",
                    "description": "Test repo",
                    "url": f"https://github.com/org/{topic}-repo",
                    "stars": 10,
                    "language": "Python",
                    "topics": [topic],
                    "updated_at": "2026-12-06T10:00:00Z",
                    "collected_at": "2026-12-06T10:00:00Z",
                }]

            def fake_hf(task, limit=10):
                return [{
                    "model_id": f"org/{task}-model",
                    "downloads": 100,
                    "likes": 5,
                    "task": task,
                    "url": f"https://huggingface.co/org/{task}-model",
                    "collected_at": "2026-12-06T10:00:00Z",
                }]

            def fake_arxiv(limit=50):
                return [{
                    "title": "Test AI Paper",
                    "abstract": "Test abstract",
                    "authors": ["Tester"],
                    "url": "http://arxiv.org/abs/2612.00001",
                    "published_at": "2026-12-06T10:00:00Z",
                    "updated_at": "2026-12-06T10:00:00Z",
                    "categories": ["cs.AI"],
                    "collected_at": "2026-12-06T10:00:00Z",
                }]

            def fake_send_articles(articles):
                uploaded_articles.extend(articles)
                return {"received": len(articles), "inserted": len(articles), "skipped": 0}

            def fake_send_explore(items):
                uploaded_explore.extend(items)
                return {"received": len(items), "inserted": len(items), "skipped": 0}

            with (
                patch.object(main, "DATA_DIR", temp_data_dir),
                patch.object(main, "collect_rss_news", side_effect=fake_rss),
                patch.object(main, "collect_github_repositories", side_effect=fake_github),
                patch.object(main, "collect_huggingface_models", side_effect=fake_hf),
                patch.object(main, "collect_arxiv_papers", side_effect=fake_arxiv),
                patch.object(main, "send_articles", side_effect=fake_send_articles),
                patch.object(main, "send_explore_items", side_effect=fake_send_explore),
            ):
                scheduler = sched_mod.create_scheduler(
                    run_immediately=True,
                    scheduler_cls=BackgroundScheduler,
                )
                scheduler.start()
                time.sleep(0.5)
                scheduler.shutdown(wait=True)

            self.assertTrue((temp_data_dir / "raw_news.json").exists())
            self.assertTrue((temp_data_dir / "github_repositories.json").exists())
            self.assertTrue((temp_data_dir / "huggingface_models.json").exists())
            self.assertTrue((temp_data_dir / "arxiv_papers.json").exists())

            self.assertEqual(len(uploaded_articles), 2)
            # 5 github topics + 5 hf tasks + 1 arxiv paper = 11 explore items
            self.assertEqual(len(uploaded_explore), 11)

    def test_06_single_instance_lock(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / "scheduler.lock"
            lock_handle = sched_mod.acquire_scheduler_lock(lock_path)
            try:
                with self.assertRaises(RuntimeError):
                    sched_mod.acquire_scheduler_lock(lock_path)
            finally:
                lock_handle.close()

            # Should succeed again once previous lock is closed
            lock_handle_2 = sched_mod.acquire_scheduler_lock(lock_path)
            lock_handle_2.close()

    def test_07_subprocess_sigint_and_sigterm_graceful_shutdown(self):
        harness = """
import sys, tempfile
from pathlib import Path
from unittest.mock import patch

automation_dir = Path({automation_dir!r})
sys.path.insert(0, str(automation_dir))

import main
from scheduler import scheduler as sched_mod

tmp = Path({tmpdir!r})
with (
    patch.object(main, "DATA_DIR", tmp / "data"),
    patch.object(main, "collect_rss_news", return_value=[]),
    patch.object(main, "collect_github_repositories", return_value=[]),
    patch.object(main, "collect_huggingface_models", return_value=[]),
    patch.object(main, "collect_arxiv_papers", return_value=[]),
    patch.object(main, "send_articles", return_value={{"received": 0, "inserted": 0, "skipped": 0}}),
    patch.object(main, "send_explore_items", return_value={{"received": 0, "inserted": 0, "skipped": 0}}),
    patch.object(sched_mod, "SCHEDULER_LOG_PATH", tmp / "scheduler.log"),
    patch.object(sched_mod, "LOCK_FILE_PATH", tmp / "scheduler.lock"),
):
    sched_mod.configure_scheduler_logging(tmp / "scheduler.log")
    # Re-patch main() defaults via monkeypatching function defaults
    sched_mod.acquire_scheduler_lock.__defaults__ = (tmp / "scheduler.lock",)
    sched_mod.configure_scheduler_logging.__defaults__ = (tmp / "scheduler.log",)
    sched_mod.main()
"""
        for sig in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=sig.name), tempfile.TemporaryDirectory() as tmpdir:
                code = harness.format(automation_dir=str(AUTOMATION_DIR), tmpdir=tmpdir)
                proc = subprocess.Popen(
                    [sys.executable, "-u", "-c", code],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                try:
                    time.sleep(1.0)
                    proc.send_signal(sig)
                    stdout, stderr = proc.communicate(timeout=5)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()

                self.assertEqual(proc.returncode, 0, f"{sig.name} stderr: {stderr}")
                self.assertIn("TokenTrail scheduler started.", stdout)
                self.assertIn("TokenTrail scheduler stopped", stdout)

                log_file = Path(tmpdir) / "scheduler.log"
                self.assertTrue(log_file.exists(), "scheduler.log was not created")
                log_text = log_file.read_text(encoding="utf-8")
                self.assertIn("TokenTrail scheduler started", log_text)
                self.assertIn("TokenTrail scheduler stopped", log_text)

                # Console output should include scheduler log lines exactly once (no duplicates)
                self.assertEqual(stdout.count("INFO - TokenTrail scheduler started"), 1)
                self.assertEqual(stdout.count("INFO - RSS collection started"), 1)

    def test_08_console_logging_and_traceback_visibility(self):
        harness = """
import sys
from pathlib import Path
from unittest.mock import patch

automation_dir = Path({automation_dir!r})
sys.path.insert(0, str(automation_dir))

import main
from scheduler import scheduler as sched_mod

tmp = Path({tmpdir!r})
sched_mod.configure_scheduler_logging(tmp / "scheduler.log")

def failing_collector():
    raise RuntimeError("Simulated Render console traceback check")

sched_mod.execute_job("TestJob", failing_collector)
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            code = harness.format(automation_dir=str(AUTOMATION_DIR), tmpdir=tmpdir)
            result = subprocess.run(
                [sys.executable, "-u", "-c", code],
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.count("INFO - TestJob scheduled job started"), 1)
            self.assertEqual(result.stdout.count("ERROR - TestJob scheduled job failed"), 1)
            self.assertIn("Traceback (most recent call last):", result.stdout)
            self.assertIn("RuntimeError: Simulated Render console traceback check", result.stdout)

            log_text = (Path(tmpdir) / "scheduler.log").read_text(encoding="utf-8")
            self.assertEqual(log_text.count("ERROR - TestJob scheduled job failed"), 1)
            self.assertIn("RuntimeError: Simulated Render console traceback check", log_text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
