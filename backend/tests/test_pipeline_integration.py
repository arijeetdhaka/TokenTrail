import os

# Ensure Settings() can load without a live Postgres .env in isolated CI/local test runs
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.db.database import Base
from app.models import Article, ArticleCategory, Category
from app.schemas.ingest import ArticleIn
from app.schemas.nlp import NLPPipelineResult
from app.services.ingest import ingest_articles
from app.services.nlp import process_article, run_nlp_pipeline


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(element, compiler, **kw):
    return "JSON"


def _make_sqlite_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine)


def test_run_nlp_pipeline_completed_and_schema_valid():
    res = run_nlp_pipeline(
        title="OpenAI introduces AgentKit for coding agents",
        text="Today we are releasing AgentKit and reinforcement fine-tuning for autonomous agents.",
        article_id=101,
        zeroshot_rel_fn=lambda _t: (0.94, None),
        zeroshot_cat_fn=lambda _t: (
            {"AI Agents": 0.91, "AI Tools and Frameworks": 0.79, "Model Releases and Updates": 0.72},
            None,
        ),
    )
    assert isinstance(res, NLPPipelineResult)
    assert res.processing_status == "completed"
    assert res.schema_version == "1.0.0"
    assert len(res.classification.categories) >= 2
    assert "AgentKit" in res.key_information.models_or_tools
    assert "OpenAI" in res.key_information.organizations
    assert res.content_source == "rss_snippet"
    assert res.summary.method == "rss_passthrough"
    # Verify JSON serialization works cleanly
    dumped = res.model_dump(mode="json")
    assert dumped["article_id"] == 101


def test_run_nlp_pipeline_rejected_clears_outputs():
    res = run_nlp_pipeline(
        title="Weather forecast for tomorrow",
        text="Expect sunny skies and warm afternoon temperatures.",
        zeroshot_rel_fn=lambda _t: (0.21, None),
        zeroshot_cat_fn=lambda _t: ({"Research and Breakthroughs": 0.05}, None),
    )
    assert res.processing_status == "rejected"
    assert res.classification.categories == []
    assert res.keywords == []
    assert res.summary.text == ""


def test_backward_compatible_process_article():
    out = process_article(
        "OpenAI releases GPT-6 Astra",
        "New generative AI model improves reasoning.",
        zeroshot_rel_fn=lambda _t: (0.95, None),
        zeroshot_cat_fn=lambda _t: ({"Large Language Models": 0.89, "Model Releases and Updates": 0.85}, None),
    )
    assert out["processing_status"] == "completed"
    assert isinstance(out["categories"], list)
    assert isinstance(out["keywords"], list)
    assert isinstance(out["summary"], str)


def test_sqlite_ingestion_dedup_and_category_storage():
    db = _make_sqlite_session()
    try:
        for name in ["AI Agents", "AI Tools and Frameworks", "Large Language Models", "Research and Breakthroughs"]:
            db.add(Category(name=name))
        db.commit()

        items = [
            ArticleIn(
                title="<p>OpenAI &amp; Codex AgentKit</p>",
                url="https://example.com/agentkit",
                source="OpenAI",
                source_url="https://openai.com/rss.xml",
                summary="<p>Build autonomous coding agents with AgentKit.</p>",
            ),
            ArticleIn(
                title="Weather forecast for tomorrow",
                url="https://example.com/weather",
                source="Weather",
                source_url="https://weather.example.com/rss.xml",
                summary="Expect sunny skies.",
            ),
        ]
        inserted, skipped = ingest_articles(db, items)
        db.commit()
        assert inserted == 2
        assert skipped == 0

        # Idempotent re-ingest skips duplicates
        inserted2, skipped2 = ingest_articles(db, items)
        assert inserted2 == 0
        assert skipped2 == 2

        cat_by_name = {c.name: c.id for c in db.scalars(select(Category)).all()}
        articles = db.scalars(select(Article).order_by(Article.id)).all()
        assert articles[0].raw_text == "Build autonomous coding agents with AgentKit."

        # Process article 1 (accepted) and article 2 (rejected)
        res1 = run_nlp_pipeline(
            articles[0].title,
            articles[0].raw_text,
            article_id=articles[0].id,
            zeroshot_rel_fn=lambda _t: (0.96, None),
            zeroshot_cat_fn=lambda _t: ({"AI Agents": 0.90, "AI Tools and Frameworks": 0.78}, None),
        )
        for pred in res1.classification.categories:
            if pred.category in cat_by_name:
                db.add(
                    ArticleCategory(
                        article_id=articles[0].id,
                        category_id=cat_by_name[pred.category],
                        confidence=pred.confidence,
                    )
                )

        res2 = run_nlp_pipeline(
            articles[1].title,
            articles[1].raw_text,
            article_id=articles[1].id,
            zeroshot_rel_fn=lambda _t: (0.25, None),
            zeroshot_cat_fn=lambda _t: ({"Research and Breakthroughs": 0.09}, None),
        )
        assert res2.processing_status == "rejected"
        db.commit()

        stored_links_1 = db.scalars(
            select(ArticleCategory).where(ArticleCategory.article_id == articles[0].id)
        ).all()
        stored_links_2 = db.scalars(
            select(ArticleCategory).where(ArticleCategory.article_id == articles[1].id)
        ).all()
        assert len(stored_links_1) >= 2
        assert len(stored_links_2) == 0
    finally:
        db.close()
