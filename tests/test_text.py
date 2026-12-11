import pytest

from diakrisis.text import (
    analyze_fluff,
    condense,
    infer_action,
    infer_goal,
    sentence_split,
    strip_filler,
)

CLEAN = (
    "Refund for order 44119 exceeds the 500 USD agent limit; needs human approval."
)
WALL = (
    "So I've been thinking about this a lot and I just wanted to reach out because "
    "I feel like there's something really important here that we should probably "
    "circle back on. Basically it seems the pricing page is kind of a mess and I "
    "think maybe we should perhaps consider having a discussion about the "
    "enterprise tier. At the end of the day we should double click on this and "
    "take it offline. I've been thinking about this and I feel like we should "
    "circle back and touch base because there's a lot of nuance."
)


class TestFluff:
    def test_clean_fact_scores_full(self):
        assert analyze_fluff(CLEAN).score == pytest.approx(100.0)
        assert analyze_fluff(CLEAN).verdict == "clean"

    def test_wall_of_text_collapses(self):
        rep = analyze_fluff(WALL)
        assert rep.score < 25
        assert rep.verdict == "noise"
        assert rep.meta_hits and rep.hedge_hits and rep.filler_hits

    def test_wall_is_far_below_fact(self):
        assert analyze_fluff(WALL).score < analyze_fluff(CLEAN).score - 50

    def test_single_hedge_stays_above_threshold(self):
        # one "maybe" should not condemn an otherwise factual sentence
        rep = analyze_fluff("Maybe we should review the pricing page tomorrow.")
        assert rep.score > 55

    def test_substring_false_positives_are_not_hits(self):
        # 'um' in 'human', 'etc' in 'fetch', 'just' in 'adjust'
        rep = analyze_fluff("The human wants to fetch and adjust a document.")
        assert rep.voice_hits == []
        assert rep.filler_hits == []

    def test_longest_phrase_shadows_short_one(self):
        rep = analyze_fluff("I just wanted to ask about the deploy window.")
        assert any("just wanted to" in h for h in rep.filler_hits)
        # 'just' must not be counted twice on top of the longer phrase
        assert "just" not in rep.filler_hits

    def test_word_boundary_on_hedges(self):
        assert analyze_fluff("Mightily improved latency by 40%.").hedge_hits == []

    def test_repetition_is_detected(self):
        text = ("we should circle back on the pricing page " * 4).strip()
        assert analyze_fluff(text).repeated_phrases

    def test_empty_input(self):
        rep = analyze_fluff("")
        assert rep.words == 0
        assert rep.score == pytest.approx(100.0)


class TestCondense:
    def test_short_text_is_untouched(self):
        assert condense("Fix the login bug.", 240) == "Fix the login bug."

    def test_hard_cap_never_exceeded(self):
        long = "The checkout API fails for eleven percent of sessions. " * 20
        for cap in (40, 80, 120, 240):
            assert len(condense(long, cap)) <= cap

    def test_cuts_on_sentence_boundary(self):
        text = "First fact here. Second fact here. Third fact is much longer than the rest."
        out = condense(text, 45)
        assert len(out) <= 45
        assert out.startswith("First fact here.")

    def test_strips_filler(self):
        out = condense("I just wanted to reach out to say the deploy failed.", 240)
        assert "just wanted to" not in out.lower()
        assert "deploy failed" in out.lower()

    def test_zero_cap(self):
        assert condense("anything", 0) == ""


class TestInference:
    def test_sentence_split_keeps_urls(self):
        s = sentence_split("See https://example.com/a.b for detail. Then act.")
        assert len(s) == 2

    def test_infer_action(self):
        assert infer_action("Please approve the pricing page") == "approve"
        assert infer_action("Please reschedule the architecture review") == "schedule"
        assert infer_action("The weather is nice") == "read"

    def test_infer_goal(self):
        g = infer_goal("We need to unblock the Friday launch before Thursday.")
        assert g.lower().startswith("we need to")

    def test_strip_filler_preserves_content(self):
        out = strip_filler("I just wanted to confirm the rollback is ready.")
        assert "rollback" in out and "just wanted to" not in out
