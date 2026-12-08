"""NeurIPS 2026 ingestion adapter (papers, research questions, and checked answers)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from conference_atlas.config import VENUE_BY_KEY
from conference_atlas.domain.models import FeedSpec, PaperRecord, QuestionRecord
from conference_atlas.ingestion.base import VenueAdapter, iter_gzip_jsonl


class NeurIPSAdapter(VenueAdapter):
    """Ingests NeurIPS 2026 papers, shared research questions, and verified answers."""

    venue = VENUE_BY_KEY["NeurIPS"]
    feeds = (
        FeedSpec(
            filename="neurips-papers.jsonl.gz",
            url="https://jalammar.github.io/neurips_2026/data/papers.jsonl",
            description="NeurIPS 2026 paper records and summaries",
        ),
        FeedSpec(
            filename="neurips-questions.jsonl.gz",
            url="https://jalammar.github.io/neurips_2026/data/questions.jsonl",
            description="NeurIPS 2026 shared research questions",
        ),
        FeedSpec(
            filename="neurips-answers.jsonl.gz",
            url="https://jalammar.github.io/neurips_2026/data/answers.jsonl",
            description="NeurIPS 2026 checked cross-paper question answers",
        ),
    )

    def iter_papers(self, seed_dir: Path) -> Iterator[PaperRecord]:
        for item in iter_gzip_jsonl(seed_dir / "neurips-papers.jsonl.gz"):
            openreview_id = item.get("openreview_id") or ""
            openreview_url = (
                f"https://openreview.net/forum?id={openreview_id}" if openreview_id else ""
            )
            yield PaperRecord(
                id=str(item["id"]),
                conference=self.venue.key,
                year=self.venue.year,
                title=str(item["title"]),
                authors=", ".join(item.get("authors") or ()),
                abstract="",
                summary=str(item.get("summary") or ""),
                source_topic=str(item.get("category") or ""),
                url=str(item.get("neurips_url") or ""),
                openreview_url=openreview_url,
                keywords=", ".join(item.get("keywords") or ()),
                extra={
                    "group": item.get("group"),
                    "problem": item.get("problem_statement"),
                    "method": item.get("methodology"),
                    "results": item.get("results"),
                    "contributions": item.get("contributions"),
                    "limitations": item.get("limitations_assumptions"),
                    "explain_simple": item.get("explain_to_a_5_year_old"),
                    "question_ids": item.get("question_ids") or [],
                    "alphaxiv_url": item.get("alphaxiv_url"),
                },
            )

    def iter_questions(self, seed_dir: Path) -> Iterator[QuestionRecord]:
        answers = {
            str(entry["question_id"]): entry
            for entry in iter_gzip_jsonl(seed_dir / "neurips-answers.jsonl.gz")
        }
        for item in iter_gzip_jsonl(seed_dir / "neurips-questions.jsonl.gz"):
            qid = str(item["id"])
            answer_payload = answers.get(qid, {}).get("answer") or {}
            yield QuestionRecord(
                id=qid,
                question=str(item["question"]),
                label=str(item.get("label") or ""),
                category=str(item.get("category") or ""),
                group_name=str(item.get("group") or ""),
                paper_count=int(item.get("n_papers") or 0),
                status=str(item.get("status") or ""),
                bottom_line=str(item.get("bottom_line") or ""),
                approaches=tuple(str(a) for a in (item.get("approaches") or ())),
                answer=answer_payload if isinstance(answer_payload, dict) else {},
                paper_ids=tuple(str(pid) for pid in (item.get("paper_ids") or ())),
            )
