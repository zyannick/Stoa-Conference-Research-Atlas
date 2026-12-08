"""Unit tests for TeX and HTML text normalization."""

from __future__ import annotations

import unittest

from conference_atlas.domain.tex import normalize_title, strip_html_tags


class TexNormalizationTests(unittest.TestCase):
    def test_strip_html_tags_unescapes_and_collapses_whitespace(self) -> None:
        raw = "  <p>Hello <b>World</b> &amp;   Friends</p>\n"
        self.assertEqual(strip_html_tags(raw), "Hello World & Friends")

    def test_normalize_title_handles_symbols_blackboard_and_scripts(self) -> None:
        raw = r"Fast $\alpha$-Descent on $\mathbb{R}^{2}$ with $x_{10}$ \& $\leq \infty$"
        self.assertEqual(normalize_title(raw), "Fast α-Descent on ℝ² with x₁₀ & ≤ ∞")

    def test_normalize_title_handles_pmlr_bare_macros_and_leading_colon(self) -> None:
        self.assertEqual(normalize_title(r"\textttMetaDistill: Fast Pruning"), "MetaDistill: Fast Pruning")
        self.assertEqual(normalize_title(r": \textbf{FlowAlign}: Video"), "FlowAlign: Video")

    def test_normalize_title_converts_tex_quotes(self) -> None:
        self.assertEqual(normalize_title("``Smart'' Models"), "“Smart” Models")


if __name__ == "__main__":
    unittest.main()
