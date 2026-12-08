"""Heuristic cross-conference area classification and deterministic 2D layout."""

from __future__ import annotations

import hashlib
import math
import re

CATEGORIES: tuple[str, ...] = (
    "Language models",
    "Agents & RL",
    "Vision & multimodal",
    "Generative models",
    "Safety & evaluation",
    "AI for science",
    "Optimization & theory",
    "Graphs & structured data",
    "Data & systems",
    "Other research",
)

# Ordered classification rules. Earlier matches win; title + source topic are
# inspected before falling back to the abstract prefix.
TAXONOMY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (category, re.compile(pattern))
    for category, pattern in (
        (
            "AI for science",
            r"protein|molecul|drug discover|genom|biolog|chemical|material|quantum|physics|scientific|medical|clinical|healthcare|pathology|radiolog|mri\b|ct scan|microscop",
        ),
        (
            "Safety & evaluation",
            r"safety|security|jailbreak|hallucinat|fairness|privacy|interpretability|explainab|uncertainty|calibrat|watermark|deepfake|unlearning|adversarial",
        ),
        (
            "Graphs & structured data",
            r"graph neural|graph learn|gnn\b|knowledge graph|heterophil|graph represent",
        ),
        (
            "Agents & RL",
            r"reinforcement|\brl\b|robot|agentic|\bagent\b|agents\b|policy learning|embodied|world model|planning|humanoid|navigation|manipulation|autonomous driving|end.to.end driving",
        ),
        (
            "Generative models",
            r"diffusion|flow matching|mean\s?flow|generative model|image generation|video generation|motion generation|text.to.image|text.to.video|text.to.3d|synthesis|score.based|inpainting|virtual try.on|style transfer|image editing|video editing",
        ),
        (
            "Vision & multimodal",
            r"vision|visual|image|video|multimodal|multi.modal|\b3d\b|\b4d\b|segmentation|object detection|scene understanding|gaussian splat|\b3dgs\b|\bnerf\b|radiance field|point cloud|lidar|depth estimation|depth map|optical flow|pose estimation|object tracking|tracking|\bslam\b|super.resolution|denoising|deblurring|avatar|mesh|voxel|reconstruct|camera|stereoscop|captioning|anomaly detection|re.id|panoptic|open.vocabulary|fisheye|motion forecast|event camera",
        ),
        (
            "Language models",
            r"language model|\bllm\b|\bvlm\b|transformer|reasoning|chain.of.thought|retrieval|\brag\b|prompt|token|text generation|machine translation",
        ),
        (
            "Optimization & theory",
            r"optimiz|convergence|theor|generaliz|gradient|sample complexity|bandit|causal|statistical|learning rate|neural collapse",
        ),
        (
            "Safety & evaluation",
            r"benchmark|evaluat|audit|bias|robustness",
        ),
        (
            "Data & systems",
            r"dataset|data quality|training efficiency|inference efficiency|compression|quantiz|distill|distributed|serving|hardware|memory|cache|pruning|on.device",
        ),
    )
)

CATEGORY_CENTERS: dict[str, tuple[float, float]] = {
    "Language models": (0.18, 0.23),
    "Agents & RL": (0.49, 0.18),
    "Safety & evaluation": (0.79, 0.22),
    "Vision & multimodal": (0.17, 0.51),
    "Generative models": (0.49, 0.49),
    "AI for science": (0.81, 0.52),
    "Graphs & structured data": (0.17, 0.80),
    "Optimization & theory": (0.49, 0.79),
    "Data & systems": (0.80, 0.79),
    "Other research": (0.50, 0.99),
}


def classify_paper(title: str, topic: str = "", abstract: str = "") -> str:
    """Assign an exploratory cross-conference broad area from paper metadata."""
    short_text = f"{title} {topic}".lower()
    for category, pattern in TAXONOMY_RULES:
        if pattern.search(short_text):
            return category
    if abstract:
        abstract_prefix = abstract[:1200].lower()
        for category, pattern in TAXONOMY_RULES:
            if pattern.search(abstract_prefix):
                return category
    return "Other research"


def compute_map_position(paper_id: str, category: str) -> tuple[float, float]:
    """Compute a deterministic 2D coordinate clustered around the category center."""
    digest = hashlib.blake2b(paper_id.encode("utf-8"), digest_size=16).digest()
    angle = (int.from_bytes(digest[:8], "big") / (1 << 64)) * 2.0 * math.pi
    radius = math.sqrt(int.from_bytes(digest[8:], "big") / (1 << 64))
    cx, cy = CATEGORY_CENTERS.get(category, CATEGORY_CENTERS["Other research"])
    return (
        round(cx + math.cos(angle) * radius * 0.125, 5),
        round(cy + math.sin(angle) * radius * 0.11, 5),
    )
