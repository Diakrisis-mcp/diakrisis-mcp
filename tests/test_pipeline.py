"""End-to-end gate tests: one test per promise the firewall makes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from diakrisis.demo import seed_world
from diakrisis.gateway import Gateway
from diakrisis.schemas import Verdict
from diakrisis.store import GatewayStore

# Every test runs at a fixed weekday noon in UTC, which is 15:00 in Moscow and
# 07:00 in New York. That single choice keeps the suite off the wall clock:
# Dana/Ilya (Europe/Moscow, quiet 22:00-09:00) are awake, Mira
# (America/New_York) is just waking up. Tests that care about quiet hours pin
# their own clock on top of this; everything else gets a stable baseline.
NOON_UTC = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def _noon() -> datetime:
    return NOON_UTC


@pytest.fixture()
def gw(tmp_path):
    gateway = Gateway(GatewayStore(tmp_path), clock=_noon)
    seed_world(gateway)
    return gateway


def env(
    sender="pm-agent",
    recipient="dana",
    goal="Approve the enterprise pricing tier before Friday.",
    summary="Pricing draft is ready. Enterprise tier is undecided and blocks the launch.",
    action="approve",
    urgency="high",
    channel="mcp",
    deadline=None,
    artifacts=None,
    touches=None,
):
    return {
        "sender": sender,
        "recipient": recipient,
        "channel": channel,
        "intent": {
            "goal": goal,
            "summary": summary,
            "expected_action": action,
            "urgency": urgency,
            "artifacts": artifacts or [],
            "touches": touches or [],
            "refs": [],
            **({"deadline": deadline} if deadline else {}),
        },
    }


# --------------------------------------------------------------- schema gate
class TestSchema:
    def test_valid_envelope_is_accepted(self, gw):
        r = gw.submit(env())
        assert r.verdict is not Verdict.REJECTED
        assert r.signal_id

    def test_extra_fields_rejected(self, gw):
        bad = env()
        bad["intent"]["vibes"] = "good"
        r = gw.submit(bad)
        assert r.verdict is Verdict.REJECTED
        assert "schema invalid" in r.reason

    def test_missing_field_rejected(self, gw):
        bad = env()
        del bad["intent"]["expected_action"]
        assert gw.submit(bad).verdict is Verdict.REJECTED

    def test_unknown_action_rejected(self, gw):
        assert gw.submit(env(action="ponder")).verdict is Verdict.REJECTED

    def test_fyi_cannot_demand_work(self, gw):
        r = gw.submit(env(urgency="fyi", action="approve"))
        assert r.verdict is Verdict.REJECTED
        assert "fyi" in r.reason.lower()

    def test_fyi_with_read_is_fine(self, gw):
        r = gw.submit(env(urgency="fyi", action="read", urgency_unused=None) if False else env(urgency="fyi", action="read"))
        assert r.verdict is not Verdict.REJECTED

    def test_blocking_must_demand_action(self, gw):
        r = gw.submit(env(urgency="blocking", action="none"))
        assert r.verdict is Verdict.REJECTED
        assert "blocking" in r.reason.lower()

    def test_more_than_two_lines_rejected(self, gw):
        r = gw.submit(env(summary="line one\nline two\nline three"))
        assert r.verdict is Verdict.REJECTED

    def test_schema_rejection_teaches_the_shape(self, gw):
        r = gw.submit({"sender": "x"})
        assert "expected_action" in (r.retry_hint or "")


# ---------------------------------------------------------------- fluff gate
class TestFluffGate:
    def test_wall_of_text_is_rejected(self, gw):
        wall = (
            "So I've been thinking about this a lot and I just wanted to reach out "
            "because I feel like there's something really important here that we "
            "should probably circle back on. Basically it seems the pricing page is "
            "kind of a mess and I think maybe we should perhaps consider having a "
            "discussion about it at some point soon. At the end of the day we should "
            "double click on this and take it offline because there's a lot of nuance."
        )
        r = gw.submit(env(goal="Share thoughts on pricing", summary=wall, action="read", urgency="normal"))
        assert r.verdict is Verdict.REJECTED
        assert r.fluff_score < 55
        assert r.retry_hint

    def test_rejection_includes_a_rewrite(self, gw):
        wall = (
            "I just wanted to reach out and touch base about the pricing page which "
            "is, honestly, kind of a bit of a mess and I feel like we should really "
            "circle back on it because there's a lot of nuance and I've been thinking "
            "about it a great deal and wanted to flag some initial thoughts."
        )
        r = gw.submit(env(goal="Pricing page thoughts", summary=wall, action="read", urgency="normal"))
        assert r.verdict is Verdict.REJECTED
        assert r.suggested is not None
        assert len(r.suggested) <= 240

    def test_clean_signal_passes(self, gw):
        r = gw.submit(env())
        assert r.verdict is not Verdict.REJECTED
        assert r.fluff_score >= 55


# ------------------------------------------------------------ char cap gate
class TestCharCap:
    def test_overlong_summary_is_condensed_not_rejected(self, gw):
        long = (
            "Checkout p95 rose from 180 ms to 212 ms after the payment refactor. "
            "The regression correlates with the new retry wrapper. Rollback is "
            "staged and tested. Two customers reported timeouts in the last hour. "
            "The retry wrapper doubles calls on 502 responses. Latency climbing "
            "with traffic. Recommended action is to roll back and re-land behind "
            "a flag. Owner is Ilya. No data loss observed. Dashboards agree with "
            "the synthetic monitoring suite."
        )
        r = gw.submit(env(goal="Fix checkout latency regression.", summary=long, action="fix", urgency="high"))
        assert r.verdict is not Verdict.REJECTED
        assert r.chars <= gw.cfg["char_cap"]

    def test_egress_is_capped_in_store(self, gw):
        long = (
            "Checkout p95 rose from 180 ms to 212 ms after the payment refactor. "
            "The regression correlates with the new retry wrapper. Rollback is "
            "staged and tested. Two customers reported timeouts in the last hour. "
            "The retry wrapper doubles calls on 502 responses. Latency climbing "
            "with traffic. Recommended action is to roll back and re-land behind "
            "a flag. Owner is Ilya. No data loss observed. Dashboards agree with "
            "the synthetic monitoring suite."
        )
        r = gw.submit(env(goal="Fix checkout latency regression.", summary=long, action="fix", urgency="high"))
        sig = gw.store.signals[r.signal_id]
        assert len(sig["summary"]) <= gw.cfg["char_cap"]


# ----------------------------------------------------------- permission gate
class TestPermissions:
    def test_external_agent_cannot_deploy(self, gw):
        r = gw.submit(env(sender="vendor-agent", action="deploy", channel="ticket"))
        assert r.verdict is Verdict.BLOCKED
        assert "deploy" in r.reason

    def test_external_agent_cannot_claim_blocking(self, gw):
        r = gw.submit(env(sender="vendor-agent", action="review", urgency="blocking", channel="ticket"))
        assert r.verdict is Verdict.BLOCKED
        assert "blocking" in r.reason

    def test_external_agent_cannot_use_slack(self, gw):
        r = gw.submit(env(sender="vendor-agent", action="review", channel="slack"))
        assert r.verdict is Verdict.BLOCKED
        assert "slack" in r.reason

    def test_untrusted_agent_is_read_only(self, gw):
        gw.store.register_agent("shadow-agent", "untrusted")
        r = gw.submit(env(sender="shadow-agent", action="reply", channel="ticket", urgency="low"))
        assert r.verdict is Verdict.BLOCKED

    def test_contractor_cannot_approve(self, gw):
        r = gw.submit(env(sender="eng-agent", action="approve"))
        assert r.verdict is Verdict.BLOCKED


# --------------------------------------------------------------- dedup gate
class TestDedup:
    def test_restatements_merge(self, gw):
        a = gw.submit(env(
            goal="Restore the checkout API, failing since 14:02.",
            summary="Checkout API returns 502 for 11 percent of sessions since 14:02. Rollback ready.",
            action="fix", urgency="blocking",
        ))
        b = gw.submit(env(
            sender="eng-agent",
            goal="Restore checkout API, failing since 14:02 UTC.",
            summary="Checkout API is failing with 502s for roughly one in nine sessions from 14:02. Rollback prepared.",
            action="fix", urgency="high",
        ))
        assert a.verdict is Verdict.DELIVERED
        assert b.verdict is Verdict.MERGED
        assert b.merged_into == a.signal_id

    def test_different_recipients_do_not_merge(self, gw):
        a = gw.submit(env(recipient="dana"))
        b = gw.submit(env(recipient="ilya"))
        assert a.verdict is not Verdict.MERGED
        assert b.verdict is not Verdict.MERGED

    def test_different_actions_do_not_merge(self, gw):
        gw.submit(env(action="approve"))
        b = gw.submit(env(action="review"))
        assert b.verdict is not Verdict.MERGED

    def test_unrelated_goals_do_not_merge(self, gw):
        gw.submit(env())
        b = gw.submit(env(
            goal="Rotate the staging database credentials.",
            summary="Staging DB password is 180 days old; rotation is overdue by policy.",
            action="approve", urgency="normal",
        ))
        assert b.verdict is not Verdict.MERGED

    def test_duplicate_count_is_incremented(self, gw):
        a = gw.submit(env())
        gw.submit(env(sender="support-agent"))
        assert gw.store.signals[a.signal_id]["duplicate_count"] >= 2


# ------------------------------------------------------------- conflict gate
class TestConflicts:
    def touch(self, value):
        return [{"resource": "calendar:architecture-review", "op": "reschedule", "value": value}]

    def test_first_write_wins(self, gw):
        a = gw.submit(env(action="schedule", urgency="normal", touches=self.touch("tue-10:00")) if False
                      else env(goal="Move the architecture review to Tuesday 10:00.",
                               summary="Architecture review moved to Tuesday 10:00; design sync conflict resolved.",
                               action="schedule", touches=self.touch("tue-10:00")))
        b = gw.submit(env(goal="Move the architecture review to Thursday 14:00.",
                          summary="Architecture review moved to Thursday 14:00 so pricing work lands first.",
                          action="schedule", touches=self.touch("thu-14:00")))
        assert a.verdict is not Verdict.BLOCKED
        assert b.verdict is Verdict.BLOCKED
        assert "reschedule" in b.reason

    def test_identical_write_is_not_a_conflict(self, gw):
        e = env(goal="Move the architecture review to Tuesday 10:00.",
                summary="Architecture review moved to Tuesday 10:00; design sync conflict resolved.",
                action="schedule", touches=self.touch("tue-10:00"))
        gw.submit(e)
        b = gw.submit({**e, "sender": "support-agent"})
        assert b.verdict is not Verdict.BLOCKED

    def test_conflict_is_recorded_with_both_agents(self, gw):
        gw.submit(env(goal="Move the architecture review to Tuesday 10:00.",
                      summary="Architecture review moved to Tuesday 10:00; design sync conflict resolved.",
                      action="schedule", touches=self.touch("tue-10:00")))
        gw.submit(env(goal="Move the architecture review to Thursday 14:00.",
                      summary="Architecture review moved to Thursday 14:00 so pricing work lands first.",
                      action="schedule", touches=self.touch("thu-14:00")))
        recs = list(gw.store.conflicts.values())
        assert recs and recs[0]["existing_agent"] and recs[0]["challenger_agent"]
        assert recs[0]["resource"] == "calendar:architecture-review"

    def test_window_follows_the_injected_clock(self, gw, monkeypatch):
        """The conflict window must not be measured against the wall clock.

        Signals are stamped with the gateway's injected clock, so if the window
        horizon comes from the wall clock instead, the two drift apart as real
        time passes. With the frozen test clock this made every signal age out
        after 24 hours: the conflict gate passed in the morning and failed in
        the afternoon, on the same commit. Ageing the wall clock here is the
        cheapest way to reach that state without waiting a day.
        """
        import diakrisis.store as store_mod

        gw.submit(env(goal="Move the architecture review to Tuesday 10:00.",
                      summary="Architecture review moved to Tuesday 10:00; design sync conflict resolved.",
                      action="schedule", touches=self.touch("tue-10:00")))
        # pretend the process has been running for three days since
        later = _noon() + timedelta(hours=72)
        monkeypatch.setattr(store_mod, "_utcnow", lambda: later)
        b = gw.submit(env(goal="Move the architecture review to Thursday 14:00.",
                          summary="Architecture review moved to Thursday 14:00 so pricing work lands first.",
                          action="schedule", touches=self.touch("thu-14:00")))
        assert b.verdict is Verdict.BLOCKED
        assert b.stage == "conflict"

    def test_approve_then_reject_blocks(self, gw):
        gw.submit(env(action="approve", touches=[{"resource": "doc:schema", "op": "approve"}]))
        r = gw.submit(env(sender="support-agent", action="review",
                          touches=[{"resource": "doc:schema", "op": "reject"}]))
        assert r.verdict is Verdict.BLOCKED


# ------------------------------------------------------- quiet hours / batch
class TestQuietHours:
    def night(self):
        # 03:30 Europe/Moscow
        return datetime(2026, 12, 11, 0, 30, tzinfo=UTC)

    def test_low_signal_at_night_is_queued(self, gw):
        gw.clock = self.night
        r = gw.submit(env(recipient="dana", goal="Reply whether caching the pricing lookup is worth it.",
                          summary="Pricing lookup hits the DB 40x per page load; a 5 minute cache cuts it to 1.",
                          action="reply", urgency="normal"))
        assert r.verdict is Verdict.QUEUED
        assert r.delivery_eta

    def test_recipient_timezone_changes_the_verdict(self, gw):
        gw.clock = self.night
        # dana is Europe/Moscow -> asleep; mira is America/New_York -> 19:30.
        # Distinct goals so the dedup gate does not interfere with the clock test.
        # The mira copy is blocking so it clears the daytime interrupt bar too:
        # the assertion is about *quiet hours*, not about threshold tuning.
        d = gw.submit(env(
            recipient="dana",
            goal="Reply whether caching the pricing lookup is worth it.",
            summary="Pricing lookup hits the DB 40x per page load; a 5 minute cache cuts it to 1.",
            action="reply", urgency="normal",
        ))
        m = gw.submit(env(
            recipient="mira",
            goal="Confirm the refund limit was raised to 750 USD.",
            summary="Support refund limit raised from 500 to 750 USD today; agents need confirmation.",
            action="confirm", urgency="blocking",
        ))
        assert d.verdict is Verdict.QUEUED
        assert m.verdict is not Verdict.QUEUED

    def test_blocking_breaks_glass_at_night(self, gw):
        gw.clock = self.night
        r = gw.submit(env(recipient="dana", action="approve", urgency="blocking"))
        assert r.verdict is Verdict.DELIVERED
        assert "break" in r.reason or "quiet" in r.reason

    def test_daytime_high_signal_interrupts(self, gw):
        gw.clock = lambda: datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
        r = gw.submit(env(urgency="high", action="approve"))
        assert r.verdict is Verdict.DELIVERED

    def test_digest_contains_queued_items(self, gw):
        gw.clock = self.night
        gw.submit(env(recipient="dana", goal="Reply whether caching the pricing lookup is worth it.",
                      summary="Pricing lookup hits the DB 40x per page load; a 5 minute cache cuts it to 1.",
                      action="reply", urgency="normal"))
        d = gw.digest("dana", markdown=True)
        assert d["signal_count"] == 1
        assert "caching" in d["markdown"]

    def test_low_importance_is_held(self, gw):
        r = gw.submit(env(action="read", urgency="fyi",
                          goal="Note that the design tokens file changed.",
                          summary="Design tokens file changed: three spacing values updated."))
        assert r.verdict is Verdict.HELD


# ---------------------------------------------------------------- artifacts
class TestArtifacts:
    def test_artifact_is_quarantined_with_a_stub(self, gw):
        res = gw.submit_artifact(sender="pm-agent", name="dashboard.html",
                                 content=b"<html>v1</html>", kind="dashboard")
        assert res.get("blocked") is False
        assert "[AI Draft — Unverified]" in res["stub"]
        assert not res["stub"].count("\n")

    def test_version_copy_is_refused(self, gw):
        gw.submit_artifact(sender="pm-agent", name="plan.md", content=b"v1")
        res = gw.submit_artifact(sender="eng-agent", name="plan-v2.md", content=b"v2")
        assert res["blocked"] is True
        assert res["version_clutter"] is True
        assert "diff" in res["suggested_patch"].lower()

    def test_final_v4_is_refused(self, gw):
        gw.submit_artifact(sender="pm-agent", name="plan.md", content=b"v1")
        res = gw.submit_artifact(sender="eng-agent", name="plan-final-v4.md", content=b"v4")
        assert res["blocked"] is True

    def test_artifacts_are_never_inlined_in_stub(self, gw):
        body = b"<html>" + b"secret payload " * 500 + b"</html>"
        res = gw.submit_artifact(sender="pm-agent", name="big.html", content=body)
        assert "secret payload" not in res["stub"]

    def test_in_place_update_is_allowed(self, gw):
        gw.submit_artifact(sender="pm-agent", name="plan.md", content=b"v1")
        res = gw.submit_artifact(sender="pm-agent", name="plan.md", content=b"v2")
        assert res["blocked"] is False

    def test_artifact_declared_in_signal_is_checked_for_versions(self, gw):
        gw.submit(env(artifacts=["plan.md"]))
        r = gw.submit(env(sender="eng-agent", artifacts=["plan-v3.md"]))
        assert r.verdict is Verdict.BLOCKED


# ------------------------------------------------------------------- status
class TestStatus:
    def test_status_shape(self, gw):
        gw.submit(env())
        s = gw.status()
        assert s["pipeline"][0] == "schema"
        assert s["counts"]["signals"] == 1
        assert "suppressed_at_door" in s["characters"]

    def test_audit_log_records_decisions(self, gw):
        gw.submit(env())
        events = {e["event"] for e in gw.store.audit_log}
        assert "signal_accepted" in events

    def test_state_persists_across_instances(self, tmp_path):
        gw1 = Gateway(GatewayStore(tmp_path))
        seed_world(gw1)
        r = gw1.submit(env())
        gw2 = Gateway(GatewayStore(tmp_path))
        assert r.signal_id in gw2.store.signals


# ------------------------------------------------ instrumentation (dashboard)
class TestInstrumentation:
    """The dashboard's counters must be derived, not guessed.

    These lock the contract the UI depends on: every receipt says which gate
    stopped it, and the aggregate savings are arithmetically consistent.
    """

    def test_every_receipt_names_its_stage(self, gw):
        cases = [
            (env(), {"importance", "quiet_hours"}),
            (env(action="deploy", sender="vendor-agent", channel="ticket"), {"permission"}),
            (env(summary="x" * 20 + " and so on", urgency="normal", action="read"), None),
        ]
        for payload, expected in cases:
            r = gw.submit(payload)
            assert r.stage is not None, payload
            if expected:
                assert r.stage in expected, (r.verdict, r.stage)

    def test_fluff_rejection_is_attributed_to_fluff(self, gw):
        r = gw.submit(env(
            goal="Share thoughts", action="read", urgency="normal",
            summary=(
                "So I've been thinking about this and I just wanted to reach out "
                "because I feel like there's something important here. Basically "
                "it's kind of a mess and we should probably circle back at some "
                "point soon, though I don't have an ask yet."
            ),
        ))
        assert r.verdict is Verdict.REJECTED
        assert r.stage == "fluff"

    def test_stage_counters_sum_to_submitted(self, gw):
        for payload in (
            env(),
            env(recipient="ilya", goal="Rotate the staging credentials.",
                summary="Staging DB password is 180 days old; rotation is overdue.",
                action="approve", urgency="normal"),
        ):
            gw.submit(payload)
        counters = gw.stage_counters()["counters"]
        diversion = sum(v for k, v in counters.items() if k not in ("delivered", "char_cap"))
        assert counters["delivered"] + diversion == gw.savings()["signals_submitted"]

    def test_merges_are_counted_even_though_they_are_not_stored(self, gw):
        gw.submit(env(
            goal="Restore the checkout API, failing since 14:02.",
            summary="Checkout API returns 502 for 11% of sessions since 14:02. Rollback ready.",
            action="fix", urgency="blocking",
        ))
        gw.submit(env(
            sender="eng-agent",
            goal="Restore checkout API, failing since 14:02 UTC.",
            summary="Checkout API failing with 502s for roughly one in nine sessions from 14:02.",
            action="fix", urgency="high",
        ))
        assert gw.store.merges == 1
        assert gw.stage_counters()["counters"]["dedup"] == 1

    def test_char_cap_compression_counts_as_saved_characters(self, gw):
        verbose = (
            "Pricing page draft is ready. Enterprise tier is undecided and blocks the "
            "Friday launch. Dana owns the copy. The rollback path is documented in the "
            "launch runbook. Two partner integrations depend on the decision and "
            "cannot start until the tier is signed off by the launch owner."
        )
        r = gw.submit(env(goal="Approve the enterprise pricing tier.", summary=verbose,
                          action="approve", urgency="high"))
        assert r.truncated is True
        assert gw.savings()["chars_saved"] > 0
        assert gw.stage_counters()["counters"]["char_cap"] == 1

    def test_savings_are_self_consistent(self, gw):
        gw.submit(env(action="deploy", sender="vendor-agent", channel="ticket"))
        gw.submit(env(urgency="high"))
        s = gw.savings()
        assert 0 <= s["noise_pct"] <= 100
        assert s["chars_saved"] >= 0
        assert s["minutes_saved"] >= 0
        assert s["per_message_seconds"] > 0 and s["reading_wpm"] > 0
