"""Posting Sonic's saved review of a pull request as one GitHub review (the post_pr_review tool; docs/pr-review-plan.md, Phase 3): the pure half (utils/pr_review_post.py), the saved review (utils/pr_review_store.py),
the card and the write (services/pr_comment_service.py prepare_review / apply_review), and the tool in a turn.

The patch below is what GitHub's "list pull request files" returns for a file: hunks with `@@ -a,b +c,d @@` headers, ' ' for unchanged lines, '+' added, '-' removed. The review body is the documented shape
{commit_id, body, event, comments:[{path, line, side, body}]}."""
import ast
import pathlib
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import requests

from backend.services import agent_workflow as aw
from backend.services import change_cards as cards
from backend.services import pr_comment_service as svc
from backend.tests.fake_runner_db import FakeDB
from backend.tests.test_change_cards import _drive, press
from backend.tests.test_local_edits import run_async
from backend.utils import pr_review, pr_review_post, pr_review_store, self_counters
from backend.utils.change_error import ChangeError

ROOT = pathlib.Path(__file__).resolve().parents[2]
REPO = "SummonShenron/SAAPP"          # the repository tool_agent_node's test setup resolves
HEAD = "5aeadf3920f2e1b3b0a8c2c0d5d8f5a0cb0e6d9a"
PATCH = (
    "@@ -1,4 +1,5 @@\n import re\n-import os\n+import sys\n+import json\n \n def f():\n"
    "@@ -10,3 +11,4 @@ def g():\n     a = 1\n+    b = 2\n     return a\n"
    "\\ No newline at end of file\n"
)


def finding(file="backend/a.py", line=12, severity="should_fix", claim="the match is too loose", why="copyright.pdf becomes right.pdf", quote="b = 2"):
    return {"file": file, "line": line, "severity": severity, "claim": claim, "why": why, "quote": quote}


def card_finding(**over):
    item = finding(**over)
    item["id"] = pr_review.finding_id(REPO, item)
    return item


def reply(status=200, body=None):
    return SimpleNamespace(status_code=status, json=lambda: body)


# ---- which lines a comment may sit on ---------------------------------------------------------------------------------------------------------------

def test_a_comment_may_sit_on_an_added_line_or_an_unchanged_line_inside_a_hunk_and_nowhere_else():
    assert pr_review_post.commentable_lines(PATCH) == {1, 2, 3, 4, 5, 11, 12, 13}


def test_removed_lines_the_no_newline_marker_and_text_before_the_first_hunk_have_no_line():
    assert pr_review_post.commentable_lines("-gone\n+new\n") == set()
    assert pr_review_post.commentable_lines("@@ -1,2 +1,2 @@\n-gone\n+new\n\\ No newline at end of file\n keep\n") == {1, 2}
    assert pr_review_post.commentable_lines(None) == set() and pr_review_post.commentable_lines("") == set()


def test_each_hunk_restarts_the_count_from_its_own_header():
    assert pr_review_post.commentable_lines("@@ -5 +50 @@\n x\n+y\n@@ -90,1 +200,1 @@\n z\n") == {50, 51, 200}


# ---- the text ---------------------------------------------------------------------------------------------------------------------------------------

def test_a_comment_names_the_weight_the_claim_how_it_fails_and_the_quoted_code():
    text = pr_review_post.comment_text(finding())
    assert text == "**Should fix** - the match is too loose\n\nHow it fails: copyright.pdf becomes right.pdf\n\n```\nb = 2\n```"
    assert pr_review_post.comment_text(finding(severity="blocking", why="")).startswith("**Blocking** - ") and "How it fails" not in pr_review_post.comment_text(finding(why=""))
    assert pr_review_post.comment_text(finding(severity="whatever")).startswith("**Note** - ")


def test_a_quote_that_holds_a_code_fence_cannot_break_out_of_the_comments_own():
    text = pr_review_post.comment_text(finding(quote="x = '''a'''\n```\n# [click](http://evil)"))
    assert text.count("```") == 2 and text.endswith("```")


def test_control_characters_and_long_text_in_a_finding_are_flattened_and_cut():
    text = pr_review_post.comment_text(finding(claim="a\x00b\nc" + "x" * 900, why="w" * 1900))
    assert "\x00" not in text and "**Should fix** - a b c" in text and len(text.split("\n\n")[0]) <= 420 and len(text.split("\n\n")[1]) <= pr_review.WHY_CHARS + 20


@pytest.mark.parametrize("keep_tail", [False, True])
def test_a_long_run_without_spaces_is_cut_where_the_room_ends_not_thrown_away(keep_tail):
    out = pr_review.at_sentence("a b c" + "x" * 900, 100, keep_tail)
    assert out.startswith("a b c" + "x" * 20) and 90 <= len(out) <= 100
    assert pr_review.at_sentence("alpha " * 100, 100).endswith("alpha...")          # ordinary words still end at a whole one


def test_control_characters_in_a_quote_are_flattened_too():
    text = pr_review_post.comment_text(finding(quote="a\x00b = 2\x07"))
    assert "\x00" not in text and "\x07" not in text and "```\na b = 2\n```" in text


def test_split_sends_a_finding_on_a_changed_line_to_the_code_and_any_other_to_the_text_in_order():
    lines = {"backend/a.py": {11, 12, 13}, "backend/b.py": {1}}
    a, b, c, d = finding(line=12), finding(line=99), finding(file="backend/b.py", line=1), finding(file="other.py", line=1)
    inline, loose = pr_review_post.split_findings([a, b, c, d], lines)
    assert inline == [a, c] and loose == [b, d]
    assert pr_review_post.split_findings([finding(line="12")], lines) == ([], [finding(line="12")])           # a line that is not a number is never a comment


def test_the_body_counts_the_findings_lists_the_ones_not_on_the_code_and_says_what_was_not_checked():
    inline, loose = [finding(line=12)], [finding(line=99, claim="another")]
    body = pr_review_post.review_body(231, HEAD, inline, loose, ["file x was too big", "", "b"])
    assert body.startswith(f"Review of pull request #231 at commit {HEAD[:12]} by Sonic, an AI assistant: 2 findings.")
    assert "1 is left as comments on the code." in body and "Not on a changed line, so listed here:\n- backend/a.py:99 - Should fix: another" in body
    assert body.endswith("Not checked: file x was too big; b")
    everything = pr_review_post.review_body(231, HEAD, inline, loose, [], everything_here=True)
    assert "Findings:\n- backend/a.py:12 - Should fix: the match is too loose\n- backend/a.py:99" in everything and "left as comments" not in everything
    assert "1 finding." in pr_review_post.review_body(1, HEAD, [], [finding()], [])
    assert len(pr_review_post.review_body(1, HEAD, [], [finding(claim="x" * 400)] * 200, [])) <= pr_review_post.MAX_BODY_CHARS


def test_a_name_after_an_at_sign_is_put_in_code_so_github_mentions_nobody():
    item = finding(claim="the @dataclass default is shared", why="@app.get runs it twice; see `@kept` and me@example.com")
    text = pr_review_post.comment_text(item) + "\n" + pr_review_post.one_line(item) + "\n" + pr_review_post.review_body(5, HEAD, [], [item], ["@pytest.fixture was not run"])
    assert "`@dataclass`" in text and "`@app.get`" in text and "`@pytest.fixture`" in text
    assert "`@kept`" in text and "``" not in text.replace("```", ""), "a name already in code is left as it is"
    assert "me@example.com" in text, "an address is not a mention"
    assert not re.search(r"(?<![`\w])@\w", text)


def test_the_comments_are_on_the_new_side_of_their_file_and_line():
    assert pr_review_post.review_comments([finding(line=12)]) == [{"path": "backend/a.py", "line": 12, "side": "RIGHT", "body": pr_review_post.comment_text(finding(line=12))}]


# ---- the saved review -------------------------------------------------------------------------------------------------------------------------------

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def test_a_review_is_saved_by_person_repository_and_number_and_read_back_with_its_findings_in_order():
    db = FakeDB()
    items = [card_finding(line=12), card_finding(line=13, quote="return a")]
    assert pr_review_store.save(db, "jack", REPO, 231, HEAD, items, ["not checked: x"], now=NOW)
    got = pr_review_store.load(db, "jack", REPO, 231, now=NOW)
    assert got["head"] == HEAD and [f["id"] for f in got["findings"]] == [f["id"] for f in items] and got["notes"] == ["not checked: x"]
    assert pr_review_store.load(db, "jack", REPO.lower(), 231, now=NOW) is not None, "the repository's case does not matter"
    assert pr_review_store.load(db, "jack", REPO, 232, now=NOW) is None, "another pull request"
    assert pr_review_store.load(db, "jack", "other/repo", 231, now=NOW) is None, "another repository"
    assert pr_review_store.load(db, "sam", REPO, 231, now=NOW) is None, "another person"


def test_a_newer_review_of_the_same_pull_request_replaces_the_older_one():
    db = FakeDB()
    pr_review_store.save(db, "jack", REPO, 231, "a" * 40, [card_finding(line=12)], now=NOW)
    pr_review_store.save(db, "jack", REPO, 231, "b" * 40, [card_finding(line=13, quote="other")], now=NOW)
    got = pr_review_store.load(db, "jack", REPO, 231, now=NOW)
    assert got["head"] == "b" * 40 and len(got["findings"]) == 1 and got["findings"][0]["line"] == 13


def test_a_review_is_only_used_for_fourteen_days():
    db = FakeDB()
    pr_review_store.save(db, "jack", REPO, 231, HEAD, [card_finding()], now=NOW)
    assert pr_review_store.load(db, "jack", REPO, 231, now=NOW + timedelta(days=13, hours=23)) is not None
    assert pr_review_store.load(db, "jack", REPO, 231, now=NOW + timedelta(days=14, minutes=1)) is None


def test_a_review_older_than_fourteen_days_is_deleted_not_just_ignored():
    db = FakeDB()
    pr_review_store.save(db, "jack", REPO, 1, HEAD, [card_finding()], now=NOW)
    pr_review_store.save(db, "sam", REPO, 1, HEAD, [card_finding()], now=NOW)
    pr_review_store.save(db, "jack", REPO, 2, HEAD, [card_finding()], now=NOW + timedelta(days=14, minutes=1))
    assert [row["number"] for row in db[pr_review_store.COLLECTION].find({"username": "jack"})] == [2], "the changelog says a review is kept for 14 days"
    assert db[pr_review_store.COLLECTION].find({"username": "sam"}), "only the saving person's old reviews are cleared then"


def test_erasing_a_person_erases_their_saved_reviews():
    from backend.utils import memory_erase

    assert pr_review_store.COLLECTION in memory_erase.ERASED_COLLECTIONS


def test_the_oldest_reviews_go_past_the_limit_for_one_person_and_nobody_elses_are_touched():
    db = FakeDB()
    pr_review_store.save(db, "sam", REPO, 1, HEAD, [card_finding()], now=NOW)
    for number in range(1, pr_review_store.MAX_PER_PERSON + 4):
        pr_review_store.save(db, "jack", REPO, number, HEAD, [card_finding()], now=NOW + timedelta(minutes=number))
    assert pr_review_store.load(db, "jack", REPO, 1, now=NOW + timedelta(hours=1)) is None and pr_review_store.load(db, "jack", REPO, 3, now=NOW + timedelta(hours=1)) is None
    assert pr_review_store.load(db, "jack", REPO, 4, now=NOW + timedelta(hours=1)) is not None
    assert pr_review_store.load(db, "sam", REPO, 1, now=NOW + timedelta(hours=1)) is not None


@pytest.mark.parametrize("number,repo,head,findings", [(0, REPO, HEAD, [card_finding()]), (True, REPO, HEAD, [card_finding()]), ("231", REPO, HEAD, [card_finding()]), (231, "not a repo", HEAD, [card_finding()]),
                                                       (231, REPO, "", [card_finding()]), (231, REPO, HEAD, [])])
def test_nothing_is_saved_without_a_real_pull_request_commit_and_findings(number, repo, head, findings):
    db = FakeDB()
    assert pr_review_store.save(db, "jack", repo, number, head, findings, now=NOW) is False and db.collections.get(pr_review_store.COLLECTION) is None or not db[pr_review_store.COLLECTION].find()
    assert pr_review_store.save(None, "jack", REPO, 231, HEAD, [card_finding()]) is False and pr_review_store.load(None, "jack", REPO, 231) is None


def test_only_the_findings_fields_are_kept():
    db = FakeDB()
    pr_review_store.save(db, "jack", REPO, 231, HEAD, [{**card_finding(), "fix": "Fix this: ...", "also": ["x"], "secret": "no"}], now=NOW)
    assert set(pr_review_store.load(db, "jack", REPO, 231, now=NOW)["findings"][0]) == set(pr_review_store._FIELDS)


# ---- the card ---------------------------------------------------------------------------------------------------------------------------------------

class Github:
    """Answers the reads a card makes (the pull request and its changed files) and records them."""

    def __init__(self, head=HEAD, state="open", patch=PATCH, files_status=200, extra_files=()):
        self.asked, self.head, self.state, self.patch, self.files_status, self.extra = [], head, state, patch, files_status, list(extra_files)

    def __call__(self, path, params=None):
        self.asked.append(path)
        if path.endswith("/pulls/231"):
            return reply(200, {"number": 231, "state": self.state, "title": "File reader", "head": {"sha": self.head}})
        if path.endswith("/pulls/231/files"):
            body = [{"filename": "backend/a.py", "patch": self.patch}, *self.extra]
            return reply(self.files_status, body if self.files_status == 200 else {})
        raise AssertionError(path)


def has_token(username):
    return True


def saved_review(findings=None, head=HEAD, notes=()):
    findings = findings if findings is not None else [card_finding(line=12), card_finding(line=99, quote="elsewhere", claim="not on a changed line"), card_finding(line=13, quote="return a", severity="note", claim="a nit")]
    return {"head": head, "findings": findings, "notes": list(notes), "at": NOW.isoformat()}


def card_rows(proposal):
    return {r["label"]: r["value"] for r in proposal["card"]["rows"]}


def test_the_card_shows_what_goes_on_the_code_what_goes_in_the_text_and_the_exact_review_and_changes_nothing():
    github = Github()
    proposal = svc.prepare_review("jack", {"number": 231}, REPO, github, saved_review(notes=["a.py: no tests run"]), set(), has_token)
    rows = card_rows(proposal)
    assert proposal["card"]["action"] == "post_pr_review" and proposal["card"]["apply_label"] == "Post it" and proposal["card"]["destructive"] is False
    assert rows["On the code (2)"] == "backend/a.py:12\n" + proposal["request"]["comments"][0]["body"] + "\n\nbackend/a.py:13\n" + proposal["request"]["comments"][1]["body"], "each comment exactly as it will be posted"
    assert rows["In the review's text (1)"] == "backend/a.py:99 - Should fix: not on a changed line"
    request = proposal["request"]
    assert rows["What I will post"] == request["body"] and request["body"].endswith(svc.SIGNATURE) and "Not checked: a.py: no tests run" in request["body"]
    assert request["commit_id"] == HEAD and [(c["path"], c["line"], c["side"]) for c in request["comments"]] == [("backend/a.py", 12, "RIGHT"), ("backend/a.py", 13, "RIGHT")]
    assert github.asked == ["/repos/SummonShenron/SAAPP/pulls/231", "/repos/SummonShenron/SAAPP/pulls/231/files"], "only reads"
    assert "everyone on the pull request sees it as you" in proposal["card"]["notice"]


def test_findings_can_be_picked_by_the_numbers_they_were_listed_with_and_a_dismissed_one_is_left_out_and_said_so():
    review = saved_review()
    proposal = svc.prepare_review("jack", {"number": 231, "findings": [3, 1, 1]}, REPO, Github(), review, set(), has_token)
    assert [c["line"] for c in proposal["request"]["comments"]] == [13, 12], "in the order asked, once each"
    dismissed = {review["findings"][0]["id"]}
    proposal = svc.prepare_review("jack", {"number": 231}, REPO, Github(), review, dismissed, has_token)
    assert [c["line"] for c in proposal["request"]["comments"]] == [13] and card_rows(proposal)["Left out"] == "1 finding you dismissed earlier"


@pytest.mark.parametrize("wanted,bad", [([4], "4"), ([0], "0"), (["x"], "x"), ([True], "True"), ([1, 9], "9")])
def test_a_finding_number_that_is_not_in_the_review_is_refused_with_the_range(wanted, bad):
    with pytest.raises(ChangeError) as refused:
        svc.prepare_review("jack", {"number": 231, "findings": wanted}, REPO, Github(), saved_review(), set(), has_token)
    assert "numbered 1 to 3" in str(refused.value) and bad in str(refused.value)


def test_no_saved_review_a_moved_head_a_closed_pull_request_and_nothing_left_are_each_refused_in_words_without_a_card():
    with pytest.raises(ChangeError, match="no saved review of pull request #231"):
        svc.prepare_review("jack", {"number": 231}, REPO, Github(), None, set(), has_token)
    with pytest.raises(ChangeError, match="no saved review"):
        svc.prepare_review("jack", {"number": 231}, REPO, Github(), saved_review(findings=[]), set(), has_token)
    with pytest.raises(ChangeError, match=f"new commits since I reviewed it \\(I reviewed {HEAD[:7]}, it is now at {'f' * 7}\\)"):
        svc.prepare_review("jack", {"number": 231}, REPO, Github(head="f" * 40), saved_review(), set(), has_token)
    with pytest.raises(ChangeError, match="closed or merged"):
        svc.prepare_review("jack", {"number": 231}, REPO, Github(state="closed"), saved_review(), set(), has_token)
    review = saved_review()
    with pytest.raises(ChangeError, match="every finding of that review was dismissed"):
        svc.prepare_review("jack", {"number": 231}, REPO, Github(), review, {f["id"] for f in review["findings"]}, has_token)
    with pytest.raises(ChangeError, match="could not read the changed files"):
        svc.prepare_review("jack", {"number": 231}, REPO, Github(files_status=500), saved_review(), set(), has_token)
    with pytest.raises(ChangeError, match="pull request number is needed"):
        svc.prepare_review("jack", {"number": "x"}, REPO, Github(), saved_review(), set(), has_token)
    with pytest.raises(ChangeError, match="own GitHub token"):
        svc.prepare_review("jack", {"number": 231}, REPO, Github(), saved_review(), set(), lambda name: False)


def test_a_review_with_no_finding_on_a_changed_line_is_all_text_and_still_a_card():
    proposal = svc.prepare_review("jack", {"number": 231}, REPO, Github(patch=""), saved_review(), set(), has_token)
    assert proposal["request"]["comments"] == [] and card_rows(proposal)["On the code (0)"] == "none" and "In the review's text (3)" in card_rows(proposal)


# ---- the write --------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def writer(monkeypatch):
    monkeypatch.setattr(svc, "_own_token", lambda username: "own-token")
    audits = []
    monkeypatch.setattr(svc, "_audit", lambda *a: audits.append(a))
    return audits


def proposal_for(**kwargs):
    return svc.prepare_review("jack", {"number": 231}, REPO, Github(**kwargs), saved_review(), set(), has_token)


def test_apply_posts_one_comment_only_review_on_the_reviewed_commit_with_exactly_the_shown_text(writer):
    proposal = proposal_for()
    sent = []

    def post(token, path, payload):
        sent.append((token, path, payload))
        return reply(200, {"id": 1})

    said = svc.apply_review(proposal, post)
    [(token, path, payload)] = sent
    assert token == "own-token" and path == f"/repos/{REPO}/pulls/231/reviews"
    assert payload == {"commit_id": HEAD, "body": proposal["request"]["body"], "event": "COMMENT", "comments": proposal["request"]["comments"]}
    assert said == "Posted your review on #231, with 2 comments on the code and 1 more finding in its text (not on a changed line)." and writer == [("jack", REPO, "pr_review_post")]


def test_the_result_names_every_finding_so_none_looks_dropped(writer):
    def said(findings):
        return svc.apply_review(svc.prepare_review("jack", {"number": 231}, REPO, Github(), saved_review(findings), set(), has_token), lambda *a: reply(200, {"id": 1}))

    assert said([card_finding(line=12)]) == "Posted your review on #231, with 1 comment on the code."
    assert said([card_finding(line=12), card_finding(line=99, claim="one"), card_finding(line=98, claim="two")]).endswith("with 1 comment on the code and 2 more findings in its text (not on a changed line).")


def test_if_github_will_not_take_the_comments_the_same_findings_are_posted_once_more_in_the_text(writer):
    proposal = proposal_for()
    sent = []

    def post(token, path, payload):
        sent.append(payload)
        return reply(422 if payload.get("comments") else 200, {})

    said = svc.apply_review(proposal, post)
    assert len(sent) == 2 and sent[1] == {"commit_id": HEAD, "body": proposal["request"]["fallback_body"], "event": "COMMENT"}
    assert "- backend/a.py:12 - Should fix" in sent[1]["body"] and "- backend/a.py:99" in sent[1]["body"] and "- backend/a.py:13" in sent[1]["body"]
    assert said == "Posted your review on #231, with the findings in its text."


def test_a_second_refusal_a_missing_right_a_bad_token_and_a_dead_network_each_say_so_and_post_nothing_more(writer):
    proposal = proposal_for()
    with pytest.raises(ChangeError, match="would not take that review"):
        svc.apply_review(proposal, lambda *a: reply(422, {}))
    with pytest.raises(ChangeError, match="may not be allowed to write"):
        svc.apply_review(proposal, lambda *a: reply(403, {}))
    with pytest.raises(ChangeError, match="did not accept your token"):
        svc.apply_review(proposal, lambda *a: reply(401, {}))

    def down(*a):
        raise requests.ConnectionError("x")

    with pytest.raises(ChangeError, match="cannot tell whether the review was posted") as lost:
        svc.apply_review(proposal, down)
    assert "nothing was posted" not in str(lost.value)          # a request that timed out may still have gone through: do not say it did not

    # a commit that is not the saved review's refuses; the right one (a few characters are enough, any case) does not
    with pytest.raises(ChangeError, match=f"newer review, of commit {HEAD[:7]}"):
        svc.prepare_review("jack", {"number": 231, "commit": "abcdef1"}, REPO, Github(), saved_review(), set(), has_token)
    assert svc.prepare_review("jack", {"number": 231, "commit": HEAD[:8].upper()}, REPO, Github(), saved_review(), set(), has_token)["request"]["commit_id"] == HEAD
    assert svc.prepare_review("jack", {"number": 231, "commit": ""}, REPO, Github(), saved_review(), set(), has_token)         # none named: the saved review


def test_apply_without_a_saved_token_posts_nothing(monkeypatch):
    monkeypatch.setattr(svc, "_own_token", lambda username: None)
    sent = []
    with pytest.raises(ChangeError, match="own GitHub token"):
        svc.apply_review(proposal_for(), lambda *a: sent.append(a))
    assert sent == []


# ---- the tool in a turn -----------------------------------------------------------------------------------------------------------------------------

ASK = "Post those findings to pull request 231 on GitHub as a review"


@pytest.fixture(autouse=True)
def _clean_cards():
    cards._waiting.clear()
    yield
    cards._waiting.clear()


class Posted(list):
    pass


def serve(monkeypatch, github=None, db=None, saved=True, review_status=200):
    """GitHub's reads for pull request 231 on top of the tool agent's own setup, a database holding the saved review, and a record of every write."""
    github = github or Github()
    db = db if db is not None else FakeDB()
    if saved:
        pr_review_store.save(db, "jack", REPO, 231, HEAD, saved_review()["findings"], [])
    monkeypatch.setattr("backend.utils.db_utils.get_db", lambda: db)
    sent = Posted()

    def before():
        previous = aw.requests.get

        def get(url, headers=None, params=None, **kwargs):
            if f"/repos/{REPO}/pulls/231" in url:
                return github(url.split("https://api.github.com")[1], params)
            return previous(url, headers=headers, params=params, **kwargs)

        def post(url, headers=None, json=None, timeout=None, **kwargs):
            sent.append((url, json))
            return reply(review_status, {})

        monkeypatch.setattr(aw.requests, "get", get)
        monkeypatch.setattr(aw.requests, "post", post)

    return before, sent, db


@pytest.fixture()
def loop_writer(monkeypatch):
    monkeypatch.setattr(svc, "_own_token", lambda username: "own-token")
    monkeypatch.setattr(svc, "_audit", lambda *a: None)
    # the review is posted through the service's own `requests.post`, which the loop test replaces here and records
    return None


def shown(seen):
    return [c.args[1] for c in seen["emit"].call_args_list if c.args[0] == "change_card"]


def tool(**args):
    return {"tool_action": "post_pr_review", "args": {"number": 231, **args}}


def record_service_posts(monkeypatch, status=200):
    sent = Posted()

    def post(token, path, payload):
        sent.append((path, payload))
        return reply(status, {})

    monkeypatch.setattr(svc, "_post", post)
    monkeypatch.setattr(svc.apply_review, "__defaults__", (post,))
    return sent


@run_async
async def test_post_it_posts_exactly_the_shown_review_once_and_only_after_the_press(monkeypatch, loop_writer):
    before, _, _ = serve(monkeypatch)
    sent = record_service_posts(monkeypatch)
    during = {}

    async def say_yes(card):
        during["sent"] = list(sent)
        await cards.decide("jack", card["proposal_id"], "apply")

    seen = await _drive(monkeypatch, None, say_yes, calls=[tool()], question=ASK, before=before)
    [card] = shown(seen)
    posted = {r["label"]: r["value"] for r in card["rows"]}["What I will post"]
    assert card["action"] == "post_pr_review" and during["sent"] == [], "nothing is posted while the card waits"
    [(path, payload)] = sent
    assert path == f"/repos/{REPO}/pulls/231/reviews" and payload["body"] == posted and payload["event"] == "COMMENT" and payload["commit_id"] == HEAD
    assert [c["line"] for c in payload["comments"]] == [12, 13] and posted.endswith(svc.SIGNATURE)
    assert seen["observations"][0].startswith("APPLIED: Posted your review on #231, with 2 comments on the code and 1 more finding in its text (not on a changed line).")
    assert {"pr_review_post_shown": 1} in seen["counts"] and {"pr_review_post_applied": 1} in seen["counts"]


@run_async
async def test_dont_post_and_no_answer_post_nothing(monkeypatch, loop_writer):
    before, _, _ = serve(monkeypatch)
    sent = record_service_posts(monkeypatch)
    declined = await _drive(monkeypatch, None, press("decline"), calls=[tool()], question=ASK, before=before)
    assert declined["observations"][0].startswith("DECLINED") and sent == [] and {"pr_review_post_declined": 1} in declined["counts"]
    monkeypatch.setattr(cards, "WAIT_SECONDS", 0.05)

    async def nobody(card):
        return None

    quiet = await _drive(monkeypatch, None, nobody, calls=[tool()], question=ASK, before=before)
    assert quiet["observations"][0].startswith("NO DECISION") and sent == [] and cards.waiting_count() == 0 and {"pr_review_post_timeout": 1} in quiet["counts"]


@run_async
async def test_with_no_saved_review_of_that_number_there_is_no_card_and_sonic_is_told_to_review_first(monkeypatch, loop_writer):
    before, _, db = serve(monkeypatch, saved=False)
    pr_review_store.save(db, "jack", REPO, 11, HEAD, [card_finding()], [])          # a review of ANOTHER pull request is not this one's
    sent = record_service_posts(monkeypatch)
    seen = await _drive(monkeypatch, None, press("apply"), calls=[tool()], question=ASK, before=before)
    assert shown(seen) == [] and sent == [] and "no saved review of pull request #231" in seen["observations"][0] and "review it first" in seen["observations"][0]
    assert {"pr_review_post_refused": 1} in seen["counts"]


@run_async
async def test_findings_the_person_dismissed_after_the_review_are_not_posted(monkeypatch, loop_writer):
    from backend.utils import pr_review_dismissals

    before, _, db = serve(monkeypatch)
    pr_review_dismissals.dismiss(db, "jack", REPO, saved_review()["findings"][0]["id"])
    sent = record_service_posts(monkeypatch)
    seen = await _drive(monkeypatch, None, press("apply"), calls=[tool()], question=ASK, before=before)
    [(path, payload)] = sent
    assert [c["line"] for c in payload["comments"]] == [13] and seen["observations"][0].startswith("APPLIED")


@run_async
async def test_a_review_is_not_posted_in_a_message_that_read_someone_elses_text(monkeypatch, loop_writer):
    before, _, _ = serve(monkeypatch)
    sent = record_service_posts(monkeypatch)

    class NoMail:
        def get_valid_access_token(self, username):
            raise aw.GoogleCalendarConnectionError("none")

    def setup():
        before()
        monkeypatch.setattr(aw, "GoogleCalendarOAuth", NoMail)

    calls = [{"tool_action": "search_gmail", "args": {"query": "from:anyone"}}, tool()]
    seen = await _drive(monkeypatch, None, press("apply"), calls=calls, question=ASK, before=setup)
    assert shown(seen) == [] and sent == [] and seen["observations"][1].startswith("ERROR: this message already read content written by someone else")
    assert "in a new message" in seen["observations"][1]
    alone = await _drive(monkeypatch, None, press("apply"), calls=[tool()], question=ASK, before=before)       # the same call with nothing read first is not refused
    assert len(shown(alone)) == 1 and len(sent) == 1


@run_async
async def test_a_review_in_the_same_message_does_not_block_posting_it(monkeypatch):
    from backend.tests import test_pr_review_service as rs

    db = FakeDB()
    monkeypatch.setattr("backend.utils.db_utils.get_db", lambda: db)
    seen = await rs.drive(monkeypatch, review=rs.good_result(head_full=rs.HEAD), calls=[("review_pull_request", {"number": 7}), ("post_pr_review", {"number": 7})])
    assert not seen["observations"][1].startswith("ERROR: this message already read content written by someone else"), "review PR 7 and post it is one request"


@run_async
async def test_a_database_that_cannot_be_read_is_a_refusal_in_words_with_no_card(monkeypatch, loop_writer):
    before, _, _ = serve(monkeypatch)
    sent = record_service_posts(monkeypatch)

    def setup():
        before()

        def broken():
            raise RuntimeError("no database")

        monkeypatch.setattr("backend.utils.db_utils.get_db", broken)

    seen = await _drive(monkeypatch, None, press("apply"), calls=[tool()], question=ASK, before=setup)
    assert shown(seen) == [] and sent == [] and "could not read the saved review just now" in seen["observations"][0] and {"pr_review_post_refused": 1} in seen["counts"]


@run_async
async def test_a_card_of_an_older_review_cannot_post_the_newer_one_that_replaced_it(monkeypatch, loop_writer):
    before, _, db = serve(monkeypatch)
    sent = record_service_posts(monkeypatch)
    seen = await _drive(monkeypatch, None, press("apply"), calls=[tool(commit="abcdef1")], question=ASK, before=before)
    assert shown(seen) == [] and sent == [] and "newer review" in seen["observations"][0] and {"pr_review_post_refused": 1} in seen["counts"]
    same = await _drive(monkeypatch, None, press("apply"), calls=[tool(commit=HEAD[:8])], question=ASK, before=before)
    assert len(shown(same)) == 1 and len(sent) == 1


@run_async
async def test_the_tool_is_offered_only_to_a_signed_in_person_on_a_page_that_can_show_the_card(monkeypatch, loop_writer):
    from backend.services.local_workspace import _GUEST_USERNAMES

    before, _, _ = serve(monkeypatch)
    yes = await _drive(monkeypatch, None, press("decline"), calls=[tool()], question=ASK, before=before)
    assert "post_pr_review" in yes["tools"]
    old = await _drive(monkeypatch, None, press("apply"), calls=[tool()], question=ASK, change_cards=False, before=before)
    assert "post_pr_review" not in old["tools"] and shown(old) == []
    guest = await _drive(monkeypatch, None, press("apply"), calls=[tool()], question=ASK, username=sorted(_GUEST_USERNAMES)[0], before=before)
    assert "post_pr_review" not in guest["tools"] and shown(guest) == []


# ---- a review is saved when it is made --------------------------------------------------------------------------------------------------------------

@run_async
async def test_a_finished_pull_request_review_is_saved_for_the_person_and_counted(monkeypatch):
    from backend.tests import test_pr_review_service as rs

    db = FakeDB()
    monkeypatch.setattr("backend.utils.db_utils.get_db", lambda: db)
    seen = await rs.drive(monkeypatch, review=rs.good_result(head_full=rs.HEAD))
    saved = pr_review_store.load(db, "jack", "SummonShenron/SAAPP", 7)
    [card] = [c.args[1] for c in seen["emit"].call_args_list if c.args[0] == "pr_review_card"]
    assert saved["head"] == rs.HEAD and [f["id"] for f in saved["findings"]] == [f["id"] for f in card["findings"]]
    assert {k: v for c in seen["counts"] for k, v in c.items()}["pr_review_saved"] == 1
    assert "These findings are saved" in seen["observations"][0] and "call post_pr_review with number 7" in seen["observations"][0]


@run_async
async def test_a_review_of_working_changes_or_without_a_commit_or_a_database_is_not_saved_and_never_stops_the_review(monkeypatch):
    from backend.tests import test_pr_review_service as rs

    db = FakeDB()
    monkeypatch.setattr("backend.utils.db_utils.get_db", lambda: db)
    working = await rs.drive(monkeypatch, tool="review_working_changes", review=rs.good_result(number=None, title="Working", head="feat/x", working=True, branch="feat/x", head_full=rs.HEAD))
    assert not db.collections.get(pr_review_store.COLLECTION) or not db[pr_review_store.COLLECTION].find()
    assert "post_pr_review" not in working["observations"][0]
    await rs.drive(monkeypatch, review=rs.good_result())                    # no full commit id (an older result shape)
    assert not db.collections.get(pr_review_store.COLLECTION) or not db[pr_review_store.COLLECTION].find()

    def broken():
        raise RuntimeError("no database")

    monkeypatch.setattr("backend.utils.db_utils.get_db", broken)
    seen = await rs.drive(monkeypatch, review=rs.good_result(head_full=rs.HEAD))
    assert seen["observations"][0].startswith("REVIEW OF PULL REQUEST #7") and "pr_review_saved" not in {k for c in seen["counts"] for k in c}
    assert "These findings are saved" not in seen["observations"][0] and "post_pr_review" not in seen["observations"][0], "the review was not kept, so Sonic is not told it can be posted"


# ---- the places a tool has to be known --------------------------------------------------------------------------------------------------------------

def test_the_tool_is_in_every_set_and_list_that_has_to_know_about_it():
    from backend.services import native_loop, native_tools

    assert "post_pr_review" in aw._REPO_ONLY_TOOLS and "post_pr_review" in native_tools.REGISTRY and "post_pr_review" in native_tools.NATIVE_DESCRIPTIONS
    assert [d["name"] for d in native_tools.declarations_from_menu(["- post_pr_review — args: number"])] == ["post_pr_review"]
    for key in ("pr_review_post_shown", "pr_review_post_applied", "pr_review_post_declined", "pr_review_post_failed", "pr_review_post_timeout", "pr_review_post_refused", "pr_review_post_typed"):
        assert key in self_counters.PR_REVIEW_POST_KEYS and key in self_counters._PLAIN_KEYS
    assert "pr_review_saved" in self_counters.PR_REVIEW_KEYS


def test_the_new_modules_and_service_calls_log_nothing_from_the_pull_request():
    for name in ("backend/utils/pr_review_post.py", "backend/utils/pr_review_store.py"):
        tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
        assert not [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") in ("info", "warning", "error", "exception", "debug")], name
        assert "logging" not in (ROOT / name).read_text(encoding="utf-8")
    source = (ROOT / "backend/services/pr_comment_service.py").read_text(encoding="utf-8")
    assert "logger." not in source[source.index("# ---- post a saved review"):]


# ---- the request reaches the tool agent -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["post those findings on PR 231 on GitHub as a review", "Can you publish your review to GitHub?", "leave the review comments on pull request 12", "comment the findings on the pr",
                                  "post your findings to #231", "Post the findings of your review of pull request #227 in SummonShenron/SAAPP (commit 5aeadf39) to GitHub as a review.",
                                  "review it and post to github", "can you conduct your review and post it to github?", "now do your review and submit it to GitHub", "review PR 260 and post it"])
def test_a_request_to_post_the_review_is_recognised(text):
    from backend.utils import pr_questions

    assert pr_questions.asks_post_review(text)


@pytest.mark.parametrize("text", ["what did dana comment on PR 4?", "post a photo of my dog", "summarize PR 231", "review PR 231 with Sonic", "", None, "the review was posted yesterday on slack",
                                  "Submit PR #5 for review", "send PR 231 back for review", "put pull request 12 up for code review", "push the pr to github, I am awaiting review"])
def test_other_messages_are_not_taken_for_a_request_to_post_the_review(text):
    from backend.utils import pr_questions

    assert not pr_questions.asks_post_review(text)


@pytest.mark.parametrize("flags,intent", [({"needs_pr_summary": True}, "pr_summary"), ({"needs_github_search": True}, "conversational"), ({}, "conversational")])
def test_posting_the_review_goes_to_the_tool_agent_not_the_one_shot_overview_and_the_reason_is_counted(monkeypatch, flags, intent):
    from backend.tests.test_pr_review_service import plan
    from backend.utils import llm_turns

    seen = []
    monkeypatch.setattr(aw.llm_turns, "note_route", lambda reasons: seen.append(list(reasons)))
    result = plan("post those findings on PR 231 on GitHub as a review", flags, intent)
    assert "tool_agent" in result["agents"] and "pr_summary" not in result["agents"] and "pr_review_post" in seen[0]
    assert "pr_review_post" in llm_turns.ROUTE_REASONS and "route_alone_pr_review_post_turns" in llm_turns.FIELDS


@pytest.mark.parametrize("flags,intent", [({"needs_pr_summary": True, "needs_github_search": True}, "pr_summary"), ({"needs_pr_summary": True, "needs_web_search": True}, "conversational")])
@pytest.mark.parametrize("text", ["review it and post to github", "review the pr and post it to github", "look at PR 4 and search the web for the error"])
def test_the_one_shot_overview_never_runs_beside_the_tool_agent_and_replaces_its_reply(monkeypatch, text, flags, intent):
    from backend.tests.test_pr_review_service import plan

    monkeypatch.setattr(aw.llm_turns, "note_route", lambda reasons: None)
    agents = plan(text, flags, intent)["agents"]
    assert "tool_agent" in agents and "pr_summary" not in agents, agents


def test_a_person_who_said_the_talk_is_outside_the_repo_is_not_routed_to_post_a_review(monkeypatch):
    from langchain_core.messages import HumanMessage

    state = {"username": "jack", "messages": [HumanMessage(content="post those findings on PR 231 on GitHub")]}
    monkeypatch.setattr(aw, "_outside_repo", lambda s: True)
    assert aw._pr_post_wanted(state) is False
    monkeypatch.setattr(aw, "_outside_repo", lambda s: False)
    assert aw._pr_post_wanted(state) is True


def test_no_more_than_the_cap_go_on_the_code_and_the_rest_are_listed_in_the_text():
    cap = pr_review_post.MAX_COMMENTS
    many = [finding(line=i + 1) for i in range(cap + 5)]
    inline, loose = pr_review_post.split_findings(many, {"backend/a.py": set(range(1, cap + 6))})
    assert inline == many[:cap] and loose == many[cap:]


# ---- asking for the card a second time (2026-12-30) --------------------------------------------------------------------------------------------------

ASKED = "Review pull request #269 with Sonic: a full review, file by file."
REVIEWED = "I reviewed PR #269: 3 findings, one worth fixing. The card has each one. Want me to post them on GitHub?"


@pytest.mark.parametrize("text", ["post it", "yes post it", "yes please post the review", "post those findings", "post your review on 269", "can you post that to the PR", "go ahead and post it on the pr",
                                  "post the comments", "put your comments up", "post the review card", "yes", "yes please", "go ahead", "sure, do it"])
def test_a_short_follow_up_after_a_review_asks_for_it_to_be_posted(text):
    from backend.utils import pr_questions

    assert pr_questions.asks_post_review(text, [ASKED, REVIEWED])
    assert not pr_questions.asks_post_review(text), "with no review before it, it names nothing to post"
    assert not pr_questions.asks_post_review(text, ["what should I cook tonight?", "Soup. Want me to post the recipe?"])


@pytest.mark.parametrize("text", ["don't post it", "not yet, do not post the review", "show me the findings before you post them", "did you post it?", "why was the review not there", "post it to linkedin",
                                  "ask muse to post it", "what is the second finding?", "fix it", "thanks", "ok"])
def test_not_every_message_after_a_review_asks_for_it(text):
    from backend.utils import pr_questions

    assert not pr_questions.asks_post_review(text, [ASKED, REVIEWED])


def test_a_yes_answers_only_an_offer_to_post_in_the_reply_just_before():
    from backend.utils import pr_questions

    assert not pr_questions.asks_post_review("yes please", [ASKED, "PR #269 review: 3 findings. Want me to fix the first one?"])
    assert not pr_questions.asks_post_review("yes please", [REVIEWED, "what else is there?", "Your calendar is free. Want me to add it?"])
    assert not pr_questions.asks_post_review("post it", [REVIEWED, "a", "b", "c"]), "the review is too far back"


@pytest.mark.parametrize("text", ["don't post it to github", "review PR 5 but do not post it to github yet"])
def test_a_request_not_to_post_is_not_one(text):
    from backend.utils import pr_questions

    assert not pr_questions.asks_post_review(text)


def test_the_routing_reads_the_talk_before_the_message(monkeypatch):
    from langchain_core.messages import AIMessage, HumanMessage

    monkeypatch.setattr(aw, "_outside_repo", lambda s: False)
    talk = [HumanMessage(content=ASKED), AIMessage(content=REVIEWED)]
    assert aw._pr_post_wanted({"username": "jack", "messages": talk + [HumanMessage(content="post it")]}) is True
    assert aw._pr_post_wanted({"username": "jack", "messages": [HumanMessage(content="post it")]}) is False


@run_async
@pytest.mark.parametrize("question, told_now", [("review PR 7 and post it to github", True), ("do a full review of PR 7 and share the findings with me", False), ("Review pull request #7 with Sonic: a full review, file by file.", False)])
async def test_the_review_says_to_post_now_when_that_was_already_asked(monkeypatch, loop_writer, question, told_now):
    from backend.tests import test_pr_review_service as rs

    db = FakeDB()
    monkeypatch.setattr("backend.utils.db_utils.get_db", lambda: db)
    seen = await rs.drive(monkeypatch, review=rs.good_result(head_full=rs.HEAD), question=question)
    result = seen["observations"][0]
    assert ("ALREADY asked for them to be posted on GitHub: call post_pr_review with number 7 now" in result) is told_now
    assert ("until they ask, do not offer it more than once" in result) is not told_now


# What the review of this change found (2027-01-01): each phrase was read the wrong way before the fix.

@pytest.mark.parametrize("text", ["review PR 7 but don’t post it to github", "review PR 7 but don't leave comments on it", "review PR 7, don't put the comments on GitHub", "don't add any comments to PR 7",
                                  "review PR 7 without leaving comments on github", "review PR 7 and do not submit the review to github"])
def test_a_refusal_in_any_wording_is_not_a_request(text):
    from backend.utils import pr_questions

    assert not pr_questions.asks_post_review(text) and not pr_questions.asks_post_now(text)
    assert not pr_questions.asks_post_review(text, [ASKED, REVIEWED])


@pytest.mark.parametrize("text", ["don’t post it", "don't post the nits", "no, don't send the findings", "add a comment to that function explaining it", "put the findings in a table", "leave the review for now",
                                  "send the findings to Sam by email", "share the review with my team", "check it", "open it", "read it", "try it", "post it tomorrow", "can you post it later?", "post it after opus reviews",
                                  "post it once I've read it"])
def test_after_a_review_these_do_not_ask_for_the_card(text):
    from backend.utils import pr_questions

    assert not pr_questions.asks_post_review(text, [ASKED, REVIEWED])


@pytest.mark.parametrize("text", ["review PR 7 and post it to github, but don't post the nits", "post the findings on PR 7 but don't post finding 2", "don't add a summary, just post the findings on PR 7",
                                  "have a look at PR 7 and post the findings", "when you're done reviewing PR 7, post the findings on github", "review PR 7, then post it to github when you're done",
                                  "review PR 7 like muse did and post it to github", "full review of PR 7 and leave your findings as comments on github", "review PR 7 and put your findings on the PR",
                                  "review PR 7 and post the findings, I'll merge tomorrow", "post the findings on PR 7 so I can fix them later", "okay can you please review pr 270? and post your findings?"])
def test_a_full_request_still_counts_and_opens_the_card(text):
    from backend.utils import pr_questions

    assert pr_questions.asks_post_review(text) and pr_questions.asks_post_now(text)


@pytest.mark.parametrize("text", ["post your review of PR 7 to linkedin", "post the findings on PR 7 to slack", "did you post the review on github?", "have you left or will you leave the comments on PR 7?",
                                  "post the review on github later, after opus"])
def test_another_place_a_question_or_a_later_time_does_not_count_when_said_in_full(text):
    from backend.utils import pr_questions

    assert not pr_questions.asks_post_review(text)


@pytest.mark.parametrize("text", ["do a full review of PR 7 and share the findings with me", "do a full review of PR 7 and write up the findings here", "full review of PR 7, leave out comments about style",
                                  "full review of PR 7 on github and share the findings with me", "do a careful review of PR 7 and put the findings in a table"])
def test_findings_meant_for_the_chat_do_not_open_the_card(text):
    from backend.utils import pr_questions

    assert not pr_questions.asks_post_now(text)


@pytest.mark.parametrize("text", ["Should I post it?", "Should I post these on GitHub?", "yes please", "post it, but don't post the nits"])
def test_the_follow_up_button_and_a_yes_open_the_card(text):
    from backend.utils import pr_questions

    assert pr_questions.asks_post_now(text, [ASKED, REVIEWED])


@pytest.mark.parametrize("reply, counts", [
    ("I reviewed PR #269: 2 findings. I can post them on GitHub later. Want me to fix the first one?", False),
    ("I reviewed PR #269: 2 findings. I can post them on GitHub later. **Want me to fix the first one?**", False),
    ("I reviewed PR #269: 3 findings. Want me to post them on LinkedIn?", False),
    ("I reviewed PR #269. I can't post it from here, sorry.", False),
    ("I reviewed PR #269. I can’t post it from here, want me to copy it?", False),
    ("I reviewed PR #269: 2 findings. Want me to fix the first one? <<<FOLLOW_UP: Should I post the findings on GitHub?>>>", False),
    ("I reviewed PR #269: 2 findings. <<<FOLLOW_UP: Should I post the findings on GitHub?>>>", True),
    ("I reviewed PR #269: 2 findings. **Want me to post them on GitHub?**", True),
    ("I reviewed PR #269: 2 findings. Want me to post them on GitHub? Nothing goes out until you press the button.", True),
    ("I reviewed PR #269: 2 findings. If you'd like, I can post them on GitHub.", True)])
def test_a_yes_answers_the_question_the_reply_ended_on(reply, counts):
    from backend.utils import pr_questions

    assert pr_questions.asks_post_review("yes please", [ASKED, reply]) is counts


@pytest.mark.parametrize("text", ["post your findings on the muse PR", "review the muse PR and post your findings on the calendar PR", "post the review on the slack notifier PR", "post your findings on the muse-connections pull request",
                                  "post the review on Muse's PR", "review PR 7 and post the findings without adding any extra comments", "post the review on PR 7, don't add your own comments",
                                  "review PR 7, no need to write a long review, just post the findings", "post the findings on PR 7 but don't add other comments"])
def test_which_pull_request_is_meant_and_no_extras_are_not_another_place_or_a_refusal(text):
    from backend.utils import pr_questions

    assert pr_questions.asks_post_review(text) and pr_questions.asks_post_now(text)


@pytest.mark.parametrize("text", ["post your review of PR 7 to linkedin", "post the review of PR 7 to muse instead of the PR", "post the findings on PR 7 to slack for the PR authors", "post the review of PR 7 to discord about the PR", "post the findings of PR 7 to muse",
                                  "don't post it on the muse PR", "review PR 7 but don't add your own comments"])
def test_another_place_and_a_plain_refusal_still_do_not_count(text):
    from backend.utils import pr_questions

    assert not pr_questions.asks_post_review(text)


def test_a_yes_to_posting_on_a_pull_request_named_after_a_place_counts():
    from backend.utils import pr_questions

    assert pr_questions.asks_post_review("yes please", [ASKED, "I reviewed PR #269: 2 findings. Want me to post them on the muse PR?"])
    assert not pr_questions.asks_post_review("yes please", [ASKED, "I reviewed PR #269: 2 findings. Want me to post them to Muse?"])
