"""TeX and HTML text normalization helpers for readable paper metadata."""

from __future__ import annotations

import html
import re

_TAG_RE = re.compile(r"<[^>]*>")
_WHITESPACE_RE = re.compile(r"\s+")

_BLACKBOARD_MAP = {"R": "ℝ", "N": "ℕ", "C": "ℂ", "Z": "ℤ"}
_BLACKBOARD_RE = re.compile(r"\\mathbb\{([RNCZ])\}")

_TEX_SYMBOLS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(r"\\" + cmd + r"(?![A-Za-z])"), sym)
    for cmd, sym in (
        ("alpha", "α"),
        ("beta", "β"),
        ("gamma", "γ"),
        ("delta", "δ"),
        ("epsilon", "ε"),
        ("theta", "θ"),
        ("lambda", "λ"),
        ("mu", "μ"),
        ("pi", "π"),
        ("sigma", "σ"),
        ("tau", "τ"),
        ("phi", "φ"),
        ("omega", "ω"),
        ("infty", "∞"),
        ("partial", "∂"),
        ("ell", "ℓ"),
        ("times", "×"),
        ("pm", "±"),
        ("rightarrow", "→"),
        ("leq", "≤"),
        ("geq", "≥"),
    )
)

_STYLED_MACRO_BRACED_RE = re.compile(
    r"\\(?:texttt|textbf|textit|textrm|text|mathrm|mathbf|boldsymbol|mathsf|mathcal|emph|operatorname)\s*\{([^{}]*)\}"
)
# PMLR HTML indices occasionally drop TeX braces while keeping the macro name
# (e.g. ``\textttMetaDistill``). Strip the macro prefix and keep the identifier.
_STYLED_MACRO_BARE_RE = re.compile(
    r"\\(?:texttt|textbf|textit|textrm|text|mathrm|mathbf|boldsymbol|mathsf|mathcal|emph|operatorname)(?=[A-Z])"
)
_LAYOUT_MACRO_RE = re.compile(r"\\(?:left|right|displaystyle|mathit|bf|it)\b")
_SUBSCRIPT_RE = re.compile(r"_\{?(\d+)\}?")
_SUPERSCRIPT_RE = re.compile(r"\^\{?(\d+)\}?")
_REMAINING_CMD_RE = re.compile(r"\\([A-Za-z]+)")

_SUBSCRIPT_DIGITS = "₀₁₂₃₄₅₆₇₈₉"
_SUPERSCRIPT_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"


def strip_html_tags(value: str) -> str:
    """Remove HTML markup, decode entities, and collapse whitespace."""
    return _WHITESPACE_RE.sub(" ", html.unescape(_TAG_RE.sub("", value))).strip()


def normalize_title(value: str) -> str:
    """Convert common inline TeX and HTML markup into clean plain text."""
    title = html.unescape(value)
    title = _BLACKBOARD_RE.sub(lambda m: _BLACKBOARD_MAP[m.group(1)], title)
    for pattern, symbol in _TEX_SYMBOLS:
        title = pattern.sub(symbol, title)
    title = _STYLED_MACRO_BRACED_RE.sub(r"\1", title)
    title = _STYLED_MACRO_BARE_RE.sub("", title)
    title = _LAYOUT_MACRO_RE.sub("", title)
    title = title.replace(r"\_", "_").replace(r"\&", "&").replace(r"\%", "%")
    title = title.replace(r"\(", "").replace(r"\)", "").replace("$", "")
    title = _SUBSCRIPT_RE.sub(
        lambda m: "".join(_SUBSCRIPT_DIGITS[int(ch)] for ch in m.group(1)),
        title,
    )
    title = _SUPERSCRIPT_RE.sub(
        lambda m: "".join(_SUPERSCRIPT_DIGITS[int(ch)] for ch in m.group(1)),
        title,
    )
    title = _REMAINING_CMD_RE.sub(r"\1", title)
    title = title.replace("{", "").replace("}", "")
    title = title.replace("``", "“").replace("'’", "”").replace("''", "”")
    # Some virtual-conference records omit a styled acronym preceding a colon.
    return _WHITESPACE_RE.sub(" ", title).strip().lstrip(": ")
