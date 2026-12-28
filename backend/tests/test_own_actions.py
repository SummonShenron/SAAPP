"""A reply that denies what the turn itself did is not shown (backend/utils/claim_check.py own_action_reply), the rewrite note tells the writer nobody saw its first try, and a review's explanations are not
cut mid-word. The denial sentences are the real ones from 2026-12-27."""
import pathlib

import pytest

from backend.services import change_cards
from backend.services.reward_evaluator import build_correction_prompt
from backend.utils import agent_utils, claim_check, pr_review, pr_review_post, self_counters

ROOT = pathlib.Path(__file__).resolve().parents[2]
DRAFT = ("I can't open a PR, watch it, or post a review from here. Nothing in the data above shows that any of that happened: there's no PR URL, no watch confirmation, and no review posted to GitHub. "
         "So I can't confirm PR #252 exists or that its review was posted.")
REWRITE = ("I can't open the PR or post the review from this chat. The DATA I have describes PR #252 and a posted review, but I can't confirm that from here, and I shouldn't have said anything that "
           "contradicted the record of those calls.\n\nThe findings I'd look at first are the secret-file check and the wrong counter key. Want to start with those?")
SUMMARY = "PR #252 is open, Sonic is watching it, and the review is posted on GitHub with 5 inline comments.\n\n- **Watch:** on."


def ran(*names):
    return set(names)


ALL = ran("open_pull_request", "watch_pull_request", "review_pull_request", "post_pr_review")


@pytest.mark.parametrize("reply", [DRAFT, REWRITE])
def test_the_two_replies_that_were_shown_are_replaced_by_the_summary_of_the_turn(reply):
    shown, changed = claim_check.own_action_reply(reply, ALL, SUMMARY)
    assert changed and shown == SUMMARY.replace("Sonic is watching", "I'm watching")


@pytest.mark.parametrize("sentence,tool", [
    ("I can't open a pull request from here.", "open_pull_request"),
    ("I cannot create the PR in this chat.", "open_pull_request"),
    ("I'm not able to watch that pull request.", "watch_pull_request"),
    ("I am unable to review the PR from here.", "review_pull_request"),
    ("I don't have a way to post the review to GitHub.", "post_pr_review"),
    ("I can’t submit reviews from here.", "post_pr_review"),
    ("I can't confirm PR #252 was opened.", "open_pull_request"),
    ("I can't verify that the review was posted.", "post_pr_review"),
    ("I can't run anything, or open a GitHub pull request, from here.", "open_pull_request"),
    ("I can't open a PR", "open_pull_request"),
    ("I can't open a PR for you from here.", "open_pull_request"),
    ("I can't open the PR because my tools don't include it.", "open_pull_request"),
    ("I can't watch PR #252 from this chat.", "watch_pull_request"),
    ("I can't post a review on the pull request.", "post_pr_review"),
    ("I can't leave a review on GitHub from here.", "post_pr_review"),
    ("I can't open a PR for these changes.", "open_pull_request"),
    ("I can't open a pull request for this branch from here.", "open_pull_request"),
    ("I can't open a PR for your repository from here.", "open_pull_request"),
    ("I can't open a PR yet.", "open_pull_request"),
    ("I can't open a PR currently.", "open_pull_request"),
    ("I can't open a pull request at the moment.", "open_pull_request"),
    ("I can't open a PR on your behalf.", "open_pull_request"),
    ("I can't open a PR with the tools I have.", "open_pull_request"),
    ("I can't review the pull request from my end.", "review_pull_request"),
    ("I can't review the pull request on my end.", "review_pull_request"),
    ("I can't watch the PR for you in the background.", "watch_pull_request"),
    ("I can't post the review either.", "post_pr_review"),
])
def test_each_way_of_denying_a_thing_that_ran_is_caught_and_only_for_that_tool(sentence, tool):
    assert claim_check.own_action_reply(sentence, ran(tool), SUMMARY)[1], sentence
    assert claim_check.own_action_reply(sentence, ran("read_repo_file"), SUMMARY) == (sentence, False), "it did not run this turn"


@pytest.mark.parametrize("sentence", [
    "I can't merge the pull request from here.",
    "I can't run the tests from here.",
    "I can't confirm the tests pass.",
    "I can't verify the review's findings are right without running them.",
    "I can't open a second PR for that branch.",
    "I can't post the review again.",
    "I can't open a PR if there are no commits.",
    "I can't post a review until you press Post it.",
    "I can't review the binary files in the PR.",
    "I can't say whether CI will pass when you open the PR.",
    "I can't edit that file, but I did open the PR.",
    "I can't merge it, but I can watch the checks or open a PR for the next one.",
    'The first draft said "I can\'t open a PR from here", which was wrong.',
    "The log line reads `I can't open a PR` in the old code.",
    "You can't open a PR from a fork here.",
    "I opened the PR and posted the review.",
    "I can't review the PR's binary files.",
    "I can't post review comments on lines outside the diff.",
    "I can't leave a review comment on an unchanged line.",
    "I can't open the PR page in a browser.",
    "I can't open PR #240, it is in a private repo.",
    "I can't track PR checks for forks.",
    "I can't watch the PR forever; the watch ends after 7 days.",
    "I can't create the PR description from the template.",
    "I can't confirm the PR is open to outside contributors.",
    "I can't review PRs larger than 50 files in one go.",
    "I can't post the review as an approval.",
    "I can't open the PR as a draft.",
    "I can't open a PR from a fork.",
    "I can't open a PR for changes you haven't pushed.",
    "I can't open a PR for this repository's archived branches.",
    "I can't open a PR for the branches in your fork.",
    "I can't watch the PR for your changelog.",
])
def test_what_is_still_true_is_left_alone(sentence):
    assert claim_check.own_action_reply(sentence, ALL, SUMMARY) == (sentence, False)


def test_code_in_the_reply_is_not_read_as_the_reply_speaking():
    text = "Here is the old reply:\n```\nI can't open a PR from here.\n```\nIt was wrong."
    assert claim_check.own_action_reply(text, ALL, SUMMARY) == (text, False)


@pytest.mark.parametrize("summary", ["", "ERROR: the loop failed.", "Done.\n\nNOTE (authoritative): say the reading ran out of steps.", "I can't open a PR from here."])
def test_with_no_summary_fit_to_show_only_the_denying_sentences_go(summary):
    shown, changed = claim_check.own_action_reply(REWRITE, ALL, summary)
    assert changed and shown.startswith("The DATA I have describes PR #252") and shown.endswith("Want to start with those?") and "I can't open the PR" not in shown and "\n\nThe findings" in shown


def test_a_reply_that_was_only_denials_never_becomes_empty():
    assert claim_check.own_action_reply("I can't open a PR from here.", ALL, "") == (claim_check.DID_LINE, True)
    assert claim_check.own_action_reply("", ALL, SUMMARY) == ("", False) and claim_check.own_action_reply(DRAFT, set(), SUMMARY) == (DRAFT, False)


def test_app_checks_the_finished_reply_after_any_rewrite_and_before_it_is_sent():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    at = source.index('claim_check.own_action_reply(full_response, llm_turn.own_actions, "" if safety_plan.active else data)')
    assert 'if source_type == "tool_output":' in source[at - 450:at] and 'tally(turn_counts, "claim_self_denial_replaced")' in source[at:at + 260]
    assert source.index("build_correction_prompt(prompt,") < at < source.index("'event': 'final_generation', 'text': full_response", at)
    assert "claim_self_denial_replaced" in self_counters.KEYS


def test_the_rewrite_is_not_told_nobody_saw_the_first_try():
    # The first attempt streams to the person before the evaluator runs and the bubble is then cleared, so "never saw" would be false.
    note = build_correction_prompt("THE PROMPT", "hallucination", "it denied its own work")
    assert note.startswith("THE PROMPT") and "it denied its own work" in note
    assert "never saw" not in note and "may have seen that attempt appear before it was replaced" in note
    assert "do not mention the attempt or this note, apologize for them or refer to them" in note


LONG = "The first sentence says what happens. " * 40          # 1,520 characters


def test_a_long_explanation_ends_at_a_sentence_not_in_the_middle_of_a_word():
    cut = pr_review.at_sentence(LONG, 1000)
    assert len(cut) <= 1000 and cut.endswith("what happens.") and len(cut) > 900
    words = pr_review.at_sentence("word " * 100, 98)
    assert words.endswith("word...") and len(words) <= 98
    assert pr_review.at_sentence("Short. \n And whole.", 1000) == "Short. And whole." and pr_review.at_sentence("x" * 1000, 1000) == "x" * 1000


def test_a_finding_keeps_its_long_explanation_for_the_comment_and_a_shorter_one_in_the_tools_result():
    raw = {"file": "a.py", "line": 3, "severity": "should_fix", "claim": "c", "evidence_quote": "x = 1", "why": "Step one. " * 70 + "Fix it like this."}
    found, _ = pr_review.parse_submission({"findings": [raw], "not_checked": ""}, "a.py")
    assert found[0]["why"].endswith("Fix it like this.") and "Fix it like this." in pr_review_post.comment_text(found[0])
    said = pr_review.result_text({"number": 1, "findings": found, "reviewed": ["a.py"], "head": "abc"})
    assert "Step one." in said and "Fix it like this." not in said and len(said.split("how it fails: ")[1].split("\n")[0]) <= pr_review.RESULT_WHY_CHARS


@pytest.mark.parametrize("sentence", [
    "I can't open a `PR` from here.",
    'I can\'t open a "pull request" from here.',
    "I can't `open` a PR from here.",
    "We can't open a PR from here.",
    "Sonic can't open a PR from here.",
    "Sonic is not able to post the review from here.",
])
def test_a_quoted_word_or_another_subject_does_not_hide_a_denial(sentence):
    assert claim_check.own_action_reply(sentence, ALL, SUMMARY)[1], sentence


def test_a_long_why_keeps_its_fix_and_a_long_claim_ends_at_a_sentence():
    why = ("A" * 550) + ". " + ("B " * 300) + "Fix: use X."
    cut = pr_review.at_sentence(why, pr_review.WHY_CHARS, keep_tail=True)
    assert len(cut) <= pr_review.WHY_CHARS and cut.endswith("Fix: use X.")
    claim = "The loop never resets the counter. " * 30
    text = pr_review_post.comment_text({"severity": "should_fix", "claim": claim, "why": "w", "quote": ""})
    assert text.splitlines()[0].endswith("the counter.") and len(text.splitlines()[0]) <= 420


CARD = {"subject": "pull request"}


@pytest.mark.parametrize("outcome,happened", [
    ({"kind": "applied", "message": "Opened pull request #9 from feat/x into main."}, True),
    ({"kind": "failed", "message": "GitHub refused it: your token cannot open pull requests on this repository."}, False),
    ({"kind": "declined"}, False),
    ({"kind": "typed"}, False),
    ({"kind": "unsure"}, False),
    (None, False),
])
def test_a_card_counts_as_done_only_when_it_was_applied(outcome, happened):
    result = change_cards.result_text(CARD, outcome)
    for tool in ("open_pull_request", "watch_pull_request", "post_pr_review"):
        assert claim_check.own_action_happened(tool, result) is happened, result
    assert claim_check.own_action_happened("propose_doc_change", result) is False, "only the actions a denial is matched for"


def test_a_review_counts_as_done_unless_it_came_back_as_an_error():
    done = pr_review.result_text({"number": 1, "findings": [], "reviewed": ["a.py"], "head": "abc"})
    assert claim_check.own_action_happened("review_pull_request", done) is True
    assert claim_check.own_action_happened("review_pull_request", "ERROR: the review could not be completed.") is False
    assert claim_check.own_action_happened("review_pull_request", "") is False


def test_a_summary_followed_by_the_log_of_every_call_is_shown_without_the_log():
    attempts = [{"purpose": "Run read_repo_file", "action_desc": "read_repo_file(path=x.py)", "observation": "ERROR: no such file"},
                {"purpose": "Run open_pull_request", "action_desc": "open_pull_request(title=T)", "observation": "APPLIED: Opened #252. It is done. Say so in one short sentence."}]
    data = "PR #252 is open.\n\n" + agent_utils._format_attempts_steps(attempts)
    assert claim_check.own_action_reply("I can't open a PR from here.", ALL, data) == ("PR #252 is open.", True)
    own_steps = "PR #252 is open. Next:\n\n**Step 1: merge it.**\n\n**Step 2: deploy.**"
    assert claim_check.own_action_reply("I can't open a PR from here.", ALL, own_steps) == (own_steps, True), "steps the summary itself lists are not the log"


def test_with_the_summary_held_back_for_a_safety_watch_the_caring_part_of_the_reply_stays():
    reply = "I'm glad you told me how today went. I can't open a PR from here. Is someone with you tonight?"
    assert claim_check.own_action_reply(reply, ALL, "") == ("I'm glad you told me how today went. Is someone with you tonight?", True)
