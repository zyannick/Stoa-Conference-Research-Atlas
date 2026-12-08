"""Unit tests for broad-area classification and deterministic spatial layout."""

from __future__ import annotations

import unittest

from conference_atlas.domain.taxonomy import (
    CATEGORIES,
    CATEGORY_CENTERS,
    classify_paper,
    compute_map_position,
)


class TaxonomyTests(unittest.TestCase):
    def test_all_categories_have_map_centers(self) -> None:
        for category in CATEGORIES:
            self.assertIn(category, CATEGORY_CENTERS)

    def test_vision_and_cvpr_terminology_classified_accurately(self) -> None:
        self.assertEqual(
            classify_paper("DirectFisheye-GS: Native Fisheye Gaussian Splatting"),
            "Vision & multimodal",
        )
        self.assertEqual(
            classify_paper("DROID-SLAM in the Wild"),
            "Vision & multimodal",
        )
        self.assertEqual(
            classify_paper("Understanding MeanFlow Training for Video Generation"),
            "Generative models",
        )
        self.assertEqual(
            classify_paper("Whole-Body Humanoid Locomotion via Reinforcement Learning"),
            "Agents & RL",
        )

    def test_abstract_fallback_used_only_when_title_and_topic_unmatched(self) -> None:
        self.assertEqual(
            classify_paper("A Novel Method", "", "We evaluate protein folding on molecular graphs."),
            "AI for science",
        )
        self.assertEqual(
            classify_paper("Unrecognized Acronym Only", "", ""),
            "Other research",
        )

    def test_map_position_is_deterministic_and_near_center(self) -> None:
        pos1 = compute_map_position("CVPR-sample-1", "Vision & multimodal")
        pos2 = compute_map_position("CVPR-sample-1", "Vision & multimodal")
        self.assertEqual(pos1, pos2)
        cx, cy = CATEGORY_CENTERS["Vision & multimodal"]
        self.assertLessEqual(abs(pos1[0] - cx), 0.13)
        self.assertLessEqual(abs(pos1[1] - cy), 0.12)


if __name__ == "__main__":
    unittest.main()
