"""Synthetic gzipped fixture builders for deterministic, offline testing."""

from __future__ import annotations

import gzip
import json
from pathlib import Path


def _write_gz_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write(content)


def write_sample_seeds(seed_dir: Path) -> None:
    """Populate seed_dir with valid compressed fixtures for NeurIPS, ICLR, ICML, and CVPR."""
    seed_dir.mkdir(parents=True, exist_ok=True)

    # Official NeurIPS 2026 MiniConf papers & abstracts (main + Datasets track + 1 Oral duplicate + 1 journal event skipped)
    neurips_payload = {
        "results": [
            {
                "id": 1001,
                "name": "Chain-of-Thought Scaling in Frontier Language Models",
                "sourceurl": "https://openreview.net/group?id=NeurIPS.cc/2026/Conference",
                "authors": [{"fullname": "Alice Chen"}, {"fullname": "Bob Patel"}],
                "topic": "Reasoning",
                "virtualsite_url": "/virtual/2026/poster/1001",
                "paper_url": "https://openreview.net/forum?id=abc123",
                "paper_pdf_url": "https://openreview.net/pdf?id=abc123",
                "decision": "Accept (oral)",
                "session": "Sydney Poster Session 1",
                "keywords": ["reasoning", "llm"],
            },
            {
                "id": 1002,
                "name": "Chain-of-Thought Scaling in Frontier Language Models",
                "sourceurl": "https://openreview.net/group?id=NeurIPS.cc/2026/Conference",
                "authors": [{"fullname": "Alice Chen"}, {"fullname": "Bob Patel"}],
                "topic": "Reasoning",
                "virtualsite_url": "/virtual/2026/oral/1002",
                "paper_url": "https://openreview.net/forum?id=abc123",
                "decision": "Accept (oral)",
                "session": "Orals 1A Reasoning",
            },
            {
                "id": 1003,
                "name": "=SUM(A1:A2) Formula Title Safety Check",
                "sourceurl": "https://openreview.net/group?id=NeurIPS.cc/2026/Evaluations_and_Datasets_Track",
                "authors": [{"fullname": "Dana Lin"}],
                "topic": "Safety",
                "virtualsite_url": "/virtual/2026/poster/1003",
                "paper_url": "https://openreview.net/forum?id=def456",
                "decision": "Accept (poster)",
                "session": "Poster Session 2",
            },
            {
                "id": 1004,
                "name": "External Journal Track Poster Should Be Skipped",
                "sourceurl": "journal-track/NeurIPS_2026-Posters_TMLR.xlsx",
                "authors": [{"fullname": "External Author"}],
                "virtualsite_url": "/virtual/2026/poster/1004",
            },
        ]
    }
    _write_gz_text(seed_dir / "neurips-papers.json.gz", json.dumps(neurips_payload))
    _write_gz_text(
        seed_dir / "neurips-abstracts.json.gz",
        json.dumps(
            {
                "1001": "Investigates reasoning accuracy under compute-optimal chain-of-thought budgets.",
                "1002": "Investigates reasoning accuracy under compute-optimal chain-of-thought budgets.",
                "1003": "Auditing alignment and jailbreak robustness across frontier benchmarks.",
            }
        ),
    )

    # ICLR papers & abstracts (includes one workshop event that must be filtered out
    # AND one synthetic Oral duplicate that must be deduplicated with the real OpenReview record)
    iclr_payload = {
        "results": [
            {
                "id": 42,
                "name": r": \textbf{FlowAlign}: Rectified Flow Matching for Video Generation",
                "sourceurl": "https://openreview.net/group?id=ICLR.cc/2026/Conference",
                "authors": [{"fullname": "Claire Novak"}, {"fullname": "Evan Kim"}],
                "topic": "Generative Models",
                "virtualsite_url": "/virtual/2026/poster/42",
                "paper_url": "https://openreview.net/forum?id=iclr42",
                "decision": "Accept (Oral)",
                "session": "Poster Session 1",
            },
            {
                "id": 43,
                "name": r": \textbf{FlowAlign}: Rectified Flow Matching for Video Generation",
                "sourceurl": "https://openreview.net/group?id=ICLR.cc/2026/Conference",
                "authors": [{"fullname": "Claire Novak"}, {"fullname": "Evan Kim"}],
                "topic": "Generative Models",
                "virtualsite_url": "/virtual/2026/oral/43",
                "paper_url": "https://openreview.net/forum?id=2026-Oral--42-deadbeef",
                "decision": "Accept (Oral)",
                "session": "Oral Session 1A",
            },
            {
                "id": 99,
                "name": "Workshop Talk Should Be Skipped",
                "sourceurl": "https://openreview.net/group?id=ICLR.cc/2026/Workshop/Foo",
                "authors": [{"fullname": "Ignored Author"}],
                "virtualsite_url": "/virtual/2026/workshop/99",
            },
        ]
    }
    _write_gz_text(seed_dir / "iclr-papers.json.gz", json.dumps(iclr_payload))
    _write_gz_text(
        seed_dir / "iclr-abstracts.json.gz",
        json.dumps({"42": "We propose FlowAlign for fast video synthesis with rectified flows."}),
    )

    # ICML index & BibTeX
    icml_html = """
    <div class="paper">
      <p class="title">\\textttMetaDistill: Convergence Bounds in $\\mathbb{R}^2$</p>
      <p class="details"><span class="authors">Farah Diaz, George Wu</span></p>
      <p class="links">
        [<a href="https://proceedings.mlr.press/v306/diaz26a.html">abs</a>]
        [<a href="https://openreview.net/forum?id=icml1">OpenReview</a>]
      </p>
    </div>
    """
    icml_bib = """
@InProceedings{pmlr-v306-diaz26a,
  title = {MetaDistill},
  author = {Diaz, Farah and Wu, George},
  url = {https://proceedings.mlr.press/v306/diaz26a.html},
  abstract = {We prove sharp {O(1/T)} convergence bounds for bilevel optimization.}
}
"""
    _write_gz_text(seed_dir / "icml-index.html.gz", icml_html)
    _write_gz_text(seed_dir / "icml-bibliography.bib.gz", icml_bib)

    # CVPR OpenAccess HTML (one with arXiv + zip supp, one with pdf supp and no arXiv)
    cvpr_html = """
<html><body><dl>
<dt class="ptitle"><br><a href="/content/CVPR2026/html/Yang_DirectFisheye-GS_CVPR_2026_paper.html">DirectFisheye-GS: Native Fisheye Gaussian Splatting for 3D Scene Reconstruction</a></dt>
<dd>
<form class="authsearch"><input type="hidden" name="query_author" value="Zhengxian Yang"><a href="#">Zhengxian Yang</a>,</form>
<form class="authsearch"><input type="hidden" name="query_author" value="Tao Yu"><a href="#">Tao Yu</a></form>
</dd>
<dd>
[<a href="/content/CVPR2026/papers/Yang_DirectFisheye-GS_CVPR_2026_paper.pdf">pdf</a>]
[<a href="/content/CVPR2026/supplemental/Yang_DirectFisheye-GS_CVPR_2026_supplemental.zip">supp</a>]
[<a href="https://arxiv.org/abs/2604.00648">arXiv</a>]
<div class="link2"><div class="bibref pre-white-space">@InProceedings{Yang_2026_CVPR,
    author    = {Yang, Zhengxian and Yu, Tao},
    title     = {DirectFisheye-GS: Native Fisheye Gaussian Splatting for 3D Scene Reconstruction},
    booktitle = {Proceedings of the IEEE/CVF Conference on Computer Vision and Pattern Recognition (CVPR)},
    year      = {2026},
    pages     = {4942-4952}
}</div></div>
</dd>
<dt class="ptitle"><br><a href="/content/CVPR2026/html/Xiao_Tracking3D_CVPR_2026_paper.html">Category-Unified 3D Single Object Tracking &amp; Pose Estimation</a></dt>
<dd>
<form class="authsearch"><input type="hidden" name="query_author" value="Jie Xiao"><a href="#">Jie Xiao</a></form>
</dd>
<dd>
[<a href="/content/CVPR2026/papers/Xiao_Tracking3D_CVPR_2026_paper.pdf">pdf</a>]
[<a href="/content/CVPR2026/supplemental/Xiao_Tracking3D_CVPR_2026_supplemental.pdf">supp</a>]
<div class="link2"><div class="bibref pre-white-space">@InProceedings{Xiao_2026_CVPR,
    author    = {Xiao, Jie},
    title     = {Category-Unified 3D Single Object Tracking},
    year      = {2026},
    pages     = {28156-28166}
}</div></div>
</dd>
</dl></body></html>
"""
    _write_gz_text(seed_dir / "cvpr-index.html.gz", cvpr_html)
