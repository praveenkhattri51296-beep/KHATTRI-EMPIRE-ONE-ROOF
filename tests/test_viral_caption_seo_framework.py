import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import viral_caption_seo_framework as framework  # noqa: E402


class TestViralCaptionSeoFramework(unittest.TestCase):
    def test_all_five_supported_profiles_build_offline_packages(self):
        examples = {
            "CH2": ("Toonbaazi: The Lost ID Card", "CH2"),
            "Facebook": ("Toonbaazi clip: The Lost ID Card", "CH2"),
            "CH3": ("Source-led explainer on a local topic", "CH3"),
            "Instagram": ("Three creator workflow ideas", None),
        }
        for channel, (title, source_channel) in examples.items():
            with self.subTest(channel=channel):
                package = framework.build_caption_seo(
                    channel,
                    title=title,
                    hook=title,
                    body=f"A short source-grounded note about {title}.",
                    source_channel=source_channel,
                )
                report = framework.validate_caption_seo_package(package, expected_channel=channel)
                self.assertTrue(report["ok"], report["failures"])
                self.assertEqual(package["channel_id"], channel)
                self.assertTrue(package["caption"].strip())
                self.assertTrue(package["search_terms"])
                self.assertFalse(package["viral_outcome_guaranteed"])
                self.assertFalse(package["external_trend_data_used"])
                self.assertFalse(package["analytics_used"])
                self.assertEqual(package["external_network_calls"], 0)
                self.assertFalse(package["publish_authorized"])
                self.assertTrue(package["review_required"])

    def test_channel_profile_rejects_wrong_source_and_keeps_instagram_original_only(self):
        with self.assertRaisesRegex(ValueError, "not allowed"):
            framework.build_caption_seo(
                "Facebook", caption="A CH3 research note", source_channel="CH3"
            )
        with self.assertRaisesRegex(ValueError, "not allowed"):
            framework.build_caption_seo(
                "Instagram", caption="A Toonbaazi clip", source_channel="CH2"
            )
        with self.assertRaisesRegex(ValueError, "requires an explicit source-channel"):
            framework.build_caption_seo("CH3", title="A topic")

    def test_ch1_emits_twenty_to_twenty_five_source_grounded_keywords(self):
        import json

        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        topic = json.loads((root / "config" / "ch1-topic-bank.json").read_text(encoding="utf-8"))["topics"][0]
        context = " ".join(
            [topic["id"], topic["title"], topic["hook"], topic["core_concept"],
             *topic["mechanism_points"], topic["real_world_cue"], topic["cta_line"]]
        )
        package = framework.build_caption_seo(
            "CH1",
            title=f"{topic['title']}: {topic['hook']}",
            hook=topic["hook"],
            body=context,
            caption=topic["hook"],
            source_channel="CH1",
        )
        self.assertGreaterEqual(len(package["search_terms"]), 20)
        self.assertLessEqual(len(package["search_terms"]), 25)
        self.assertEqual(package["primary_keyword"], topic["title"])
        self.assertIn("dark psychology", package["search_terms"])
        self.assertTrue(framework.validate_caption_seo_package(package, expected_channel="CH1")["ok"])

    def test_ch1_requires_a_source_binding_and_validates_the_minimum_keyword_count(self):
        with self.assertRaisesRegex(ValueError, "explicit source-channel"):
            framework.build_caption_seo("CH1", title="Gaslighting")
        package = framework.build_caption_seo(
            "CH1",
            title="Gaslighting",
            hook="Gaslighting changes how people remember events.",
            body="Gaslighting.",
            caption="Gaslighting changes how people remember events.",
            source_channel="CH1",
        )
        self.assertGreaterEqual(len(package["search_terms"]), 20)
        self.assertLessEqual(len(package["search_terms"]), 25)
        tampered = {**package, "search_terms": package["search_terms"][:19]}
        self.assertFalse(framework.validate_caption_seo_package(tampered, expected_channel="CH1")["ok"])

    def test_facebook_recommendation_removes_generic_opener_without_mutating_release_copy(self):
        source_copy = "New video: Golu solves the campus ID mystery. Which clue did you spot first?"
        recommendation = framework.build_facebook_post_recommendation(source_copy)
        self.assertEqual(recommendation["state"], "READY_FOR_REVIEW")
        self.assertEqual(recommendation["hook"], "Golu solves the campus ID mystery.")
        self.assertEqual(recommendation["post_text"].splitlines()[0], recommendation["hook"])
        self.assertTrue(recommendation["generic_opener_removed"])
        self.assertTrue(recommendation["page_post_text_preserved"])
        self.assertEqual(len(recommendation["source_copy_sha256"]), 64)
        self.assertFalse(framework.has_generic_opener(recommendation["post_text"].splitlines()[0]))

    def test_facebook_recommendation_fails_closed_when_only_generic_copy_exists(self):
        recommendation = framework.build_facebook_post_recommendation("Welcome back to our new clip.")
        self.assertEqual(recommendation["state"], "EDITORIAL_REWRITE_REQUIRED")
        self.assertIsNone(recommendation["hook"])
        self.assertIsNone(recommendation["post_text"])

    def test_generic_opening_detector_covers_old_ch3_template_phrases(self):
        for opening in (
            "You need to see what NASA just revealed.",
            "Here is what you probably missed from the report.",
            "Look closely at this new update.",
            "What can you verify about this topic?",
        ):
            with self.subTest(opening=opening):
                self.assertTrue(framework.has_generic_opener(opening))
                self.assertFalse(framework.is_strong_first_line(opening))

    def test_instagram_source_caption_is_preserved_and_no_extra_cta_is_injected(self):
        source_caption = (
            "A source-backed creator workflow note.\n\n"
            "Disclosed AI visual storydesk by Veloce Desk.\n\n"
            "Save this checklist.\n\n#VeloceDesk #DisclosedAI"
        )
        package = framework.build_caption_seo(
            "Instagram",
            title="Creator workflow",
            hook="A source-backed creator workflow note.",
            caption=source_caption,
        )
        self.assertEqual(package["caption"], source_caption)
        self.assertIn("#VeloceDesk", package["hashtags"])
        self.assertNotIn("follow Veloce Desk", package["caption"])

    def test_preferred_search_phrases_are_source_bound_and_prioritized(self):
        context = "nostalgia POV | childhood memories | golden hour"
        package = framework.build_caption_seo(
            "Instagram",
            title="A quiet summer evening",
            hook="POV: childhood memories return at golden hour.",
            caption="An AI-assisted nostalgia visual.",
            search_context=context,
            preferred_search_terms=["nostalgia POV", "childhood memories", "golden hour"],
        )
        self.assertEqual(
            package["search_terms"][:3],
            ["nostalgia POV", "childhood memories", "golden hour"],
        )
        with self.assertRaisesRegex(ValueError, "must occur in the supplied source text"):
            framework.build_caption_seo(
                "Instagram",
                title="A quiet summer evening",
                caption="An AI-assisted nostalgia visual.",
                search_context=context,
                preferred_search_terms=["unrelated trending phrase"],
            )

    def test_facebook_adds_a_native_cta_and_bounded_tags_without_changing_source_binding(self):
        package = framework.build_caption_seo(
            "Facebook",
            title="Toonbaazi EP01",
            hook="A Toonbaazi moment worth a second look.",
            caption="A Toonbaazi moment worth a second look.",
            source_channel="CH2",
        )
        self.assertIn("Tell us in the comments", package["caption"])
        self.assertIn("#Toonbaazi", package["caption"])
        self.assertRegex(package["caption"], r"AI-generated visual elements")
        self.assertEqual(package["caption"].count("AI-generated"), 1)
        self.assertEqual(package["source_channel"], "CH2")
        self.assertLessEqual(len(package["hashtags"]), 4)
        self.assertNotIn("#viral", [tag.casefold() for tag in package["hashtags"]])

    def test_source_caption_is_digest_bound_and_package_validation_detects_tampering(self):
        package = framework.build_caption_seo(
            "CH3",
            hook="What can you verify about this topic?",
            body="AI-assisted CH3 Research Desk commentary.",
            source_channel="CH3",
        )
        self.assertEqual(len(package["source_sha256"]), 64)
        self.assertTrue(framework.validate_caption_seo_package(package, expected_channel="CH3")["ok"])
        self.assertFalse(framework.validate_caption_seo_package(package, expected_channel="Instagram")["ok"])
        self.assertFalse(
            framework.validate_caption_seo_package(
                package, expected_channel="CH3", expected_caption="edited copy"
            )["ok"]
        )
        tampered = {**package, "viral_outcome_guaranteed": True}
        self.assertFalse(framework.validate_caption_seo_package(tampered, expected_channel="CH3")["ok"])

    def test_no_new_stat_or_trend_claim_is_added_by_framework(self):
        package = framework.build_caption_seo(
            "CH3",
            hook="What can you verify about this topic?",
            body="The source brief contains no engagement statistics.",
            source_channel="CH3",
        )
        self.assertNotIn("90%", package["caption"])
        self.assertNotIn("trending now", package["caption"].casefold())
        self.assertFalse(package["external_trend_data_used"])
        self.assertFalse(package["analytics_used"])


if __name__ == "__main__":
    unittest.main()
