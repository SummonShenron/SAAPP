"""Opening a pull request for a branch that is already on GitHub (the open_pull_request tool; backend/services/pr_open_service.py), the request that reaches it (backend/services/commit_flow.py
wants_open_pr) and its card in a turn. The GitHub answers below are the documented shapes: GET /repos/{repo} (permissions), /branches/{name}, /pulls?head=owner:branch, /compare/{base}...{head}
(ahead_by, commits[].commit.message, files[]) and POST /pulls (201 with number and html_url)."""
import pytest
import requests
from langchain_core.messages import AIMessage, HumanMessage
from types import SimpleNamespace

from backend.services import agent_workflow as aw
from backend.services import change_cards as cards
from backend.services import commit_flow
from backend.services import pr_open_service as svc
from backend.tests.test_change_cards import _drive, press
from backend.tests.test_local_edits import run_async
from backend.utils import llm_turns, self_counters
from backend.utils.change_error import ChangeError

REPO = "SummonShenron/SAAPP"


def reply(status=200, body=None):
    return SimpleNamespace(status_code=status, json=lambda: body)


class Github:
    """Answers the reads a card makes and records them. `branches` are the names that exist on GitHub."""

    def __init__(self, branches=("main", "feat/x"), push=True, ahead=2, subjects=("feat: add x", "fix: x edge"), open_pulls=(), compare_status=200, files=3):
        self.asked, self.branches, self.push, self.ahead, self.subjects, self.open_pulls, self.compare_status, self.files = [], list(branches), push, ahead, list(subjects), list(open_pulls), compare_status, files

    def __call__(self, path, params=None):
        self.asked.append(path)
        if path == f"/repos/{REPO}":
            return reply(200, {"default_branch": "main", "permissions": {"push": self.push}})
        if path.startswith(f"/repos/{REPO}/branches/"):
            name = path.split("/branches/", 1)[1]
            return reply(200, {"name": name}) if name in self.branches else reply(404, {})
        if path == f"/repos/{REPO}/pulls":
            assert params["head"] == f"SummonShenron:{params['head'].split(':', 1)[1]}" and params["state"] == "open"
            return reply(200, list(self.open_pulls))
        if path.startswith(f"/repos/{REPO}/compare/"):
            body = {"ahead_by": self.ahead, "commits": [{"commit": {"message": s + "\n\nlong body"}} for s in self.subjects], "files": [{}] * self.files}
            return reply(self.compare_status, body if self.compare_status == 200 else {})
        raise AssertionError(path)


def yes(username):
    return True


def prep(args=None, github=None, **kw):
    return svc.prepare("jack", args if args is not None else {"head": "feat/x"}, REPO, github or Github(), kw.pop("default_branch", "main"), kw.pop("folder_branch", ""), kw.pop("has_token", yes))


def rows(proposal):
    return {r["label"]: r["value"] for r in proposal["card"]["rows"]}


# ---- the card ---------------------------------------------------------------------------------------------------------------------------------------

def test_the_card_names_the_branches_the_title_the_changes_and_the_exact_description_and_changes_nothing():
    github = Github()
    proposal = prep({"head": "feat/x", "title": "Add x", "body": "Adds x and handles its edge case."}, github)
    assert proposal["card"]["action"] == "open_pr" and proposal["card"]["apply_label"] == "Open it" and proposal["card"]["destructive"] is False
    shown = rows(proposal)
    assert shown["Branches"] == "feat/x into main" and shown["Title"] == "Add x" and shown["Changes"] == "2 commits, 3 files"
    assert shown["Description"] == proposal["request"]["body"] == "Adds x and handles its edge case.\n\n" + svc.FOOTER
    assert proposal["request"] == {"repo": REPO, "head": "feat/x", "base": "main", "title": "Add x", "body": shown["Description"], "draft": False}
    assert all(path.startswith(f"/repos/{REPO}") for path in github.asked), "only reads"


def test_without_a_body_the_commit_subjects_are_listed_and_with_one_commit_its_subject_is_the_title():
    proposal = prep({"head": "feat/x", "title": "Add x"})
    assert "### Changes\n- feat: add x\n- fix: x edge" in proposal["request"]["body"] and "long body" not in proposal["request"]["body"]
    single = prep({"head": "feat/x"}, Github(ahead=1, subjects=("feat: add x",)))
    assert single["request"]["title"] == "feat: add x" and "1 commit," in rows(single)["Changes"]
    with pytest.raises(ChangeError, match="needs a title"):
        prep({"head": "feat/x"})                                           # two commits and no title: not guessed


def test_the_base_defaults_to_the_repositorys_default_branch_a_draft_is_said_and_the_folder_branch_is_used_only_when_no_head_is_given():
    proposal = prep({"head": "feat/x", "title": "Add x", "base": "develop", "draft": True}, Github(branches=("develop", "feat/x")))
    assert rows(proposal)["Branches"] == "feat/x into develop (as a draft)" and proposal["request"]["draft"] is True
    assert prep({"title": "Add x"}, folder_branch="feat/x")["request"]["head"] == "feat/x"
    assert prep({"head": "feat/x", "title": "Add x"}, folder_branch="other")["request"]["head"] == "feat/x"
    assert prep({"head": "feat/x", "title": "Add x", "draft": "yes"})["request"]["draft"] is False


@pytest.mark.parametrize("args,github,kw,message", [
    ({"title": "Add x"}, None, {}, "which branch"),
    ({"head": "main", "title": "Add x"}, None, {}, "needs a branch of its own"),
    ({"head": "bad name!", "title": "Add x"}, None, {}, "not a branch name"),
    ({"head": "feat/x", "title": "Add x"}, Github(branches=("main",)), {}, "'feat/x' is not on GitHub"),
    ({"head": "feat/x", "title": "Add x"}, Github(branches=("feat/x",)), {}, "'main' \\(where the pull request would go\\)"),
    ({"head": "feat/x", "title": "Add x"}, Github(push=False), {}, "not write to it"),
    ({"head": "feat/x", "title": "Add x"}, Github(ahead=0), {}, "nothing to open a pull request for"),
    ({"head": "feat/x", "title": "Add x"}, Github(compare_status=404), {}, "could not compare"),
    ({"head": "feat/x", "title": "Add x"}, None, {"has_token": lambda name: False}, "own GitHub token"),
    ({"head": "feat/x", "title": "abc"}, None, {}, "needs a title"),
])
def test_each_case_with_no_pull_request_to_open_is_refused_in_words(args, github, kw, message):
    with pytest.raises(ChangeError, match=message):
        prep(args, github, **kw)


def test_an_open_pull_request_from_that_branch_is_reported_with_its_number_and_link_not_duplicated():
    existing = [{"number": 41, "base": {"ref": "main"}}]
    with pytest.raises(ChangeError) as refused:
        prep({"head": "feat/x", "title": "Add x"}, Github(open_pulls=existing))
    assert "#41" in str(refused.value) and f"https://github.com/{REPO}/pull/41" in str(refused.value)
    assert prep({"head": "feat/x", "title": "Add x"}, Github(open_pulls=[{"number": 42, "base": {"ref": "develop"}}]))["request"]["base"] == "main", "one into another branch is not this one"


def test_a_bad_repository_is_refused():
    for bad in ("", "norepo", "a/../b"):
        with pytest.raises(ChangeError, match="which repository"):
            svc.prepare("jack", {"head": "feat/x"}, bad, Github(), "main", "", yes)


def test_commit_subjects_are_flattened_and_cut_before_they_reach_the_card():
    proposal = prep({"head": "feat/x", "title": "Add x"}, Github(subjects=("evil `code` \x00 " + "x" * 300, "ok")))
    body = proposal["request"]["body"]
    assert "`" not in body and "\x00" not in body and max(len(line) for line in body.splitlines()) <= svc.MAX_TITLE_CHARS + 2


# ---- the write --------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def writer(monkeypatch):
    monkeypatch.setattr(svc, "_own_token", lambda username: "own-token")
    audits = []
    monkeypatch.setattr(svc, "_audit", lambda *a: audits.append(a))
    return audits


def test_apply_opens_exactly_the_stored_pull_request_with_the_persons_token_and_says_the_link(writer):
    proposal = prep({"head": "feat/x", "title": "Add x", "draft": True})
    sent = []

    def post(token, path, payload):
        sent.append((token, path, payload))
        return reply(201, {"number": 77, "html_url": f"https://github.com/{REPO}/pull/77"})

    said = svc.apply(proposal, post)
    assert sent == [("own-token", f"/repos/{REPO}/pulls", {"title": "Add x", "head": "feat/x", "base": "main", "body": proposal["request"]["body"], "draft": True})]
    assert said == f"Opened pull request #77 from feat/x into main: https://github.com/{REPO}/pull/77" and writer == [("jack", REPO, "pr_open")]


@pytest.mark.parametrize("status,message", [(401, "did not accept your token"), (403, "may not be allowed to write"), (404, "could not find"), (422, "may already exist"), (500, "could not take that")])
def test_a_refused_write_says_why_in_our_words_and_never_passes_githubs_text_on(writer, status, message):
    with pytest.raises(ChangeError, match=message):
        svc.apply(prep({"head": "feat/x", "title": "Add x"}), lambda *a: reply(status, {"message": "SECRET github text"}))


def test_a_dead_network_and_a_missing_token_open_nothing(writer, monkeypatch):
    def down(*a):
        raise requests.ConnectionError("x")

    with pytest.raises(ChangeError, match="cannot tell whether the pull request was opened") as lost:
        svc.apply(prep({"head": "feat/x", "title": "Add x"}), down)
    assert "nothing was opened" not in str(lost.value)          # a request that timed out may still have gone through: do not say it did not
    monkeypatch.setattr(svc, "_own_token", lambda username: None)
    sent = []
    with pytest.raises(ChangeError, match="own GitHub token"):
        svc.apply(prep({"head": "feat/x", "title": "Add x"}), lambda *a: sent.append(a))
    assert sent == []


# ---- the request ------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["now open a PR", "can you open a pull request for that branch?", "ok raise a pull request", "Create the PR please", "open a new pull request from feat/x into main",
                                  "please make a draft pr", "submit a pull request", "open a PR", "i am opening a pr for this branch", "put up a PR",
                                  "open 2 pull requests", "can you open two PRs?", "create both pull requests", "raise the 3 new PRs"])
def test_a_request_to_open_a_pull_request_is_recognised(text):
    assert commit_flow.wants_open_pr(text)


@pytest.mark.parametrize("text", ["open PR 12", "open pull request #231", "what is in the pull request?", "summarize the pr", "the PR was opened yesterday", "review pr 4", "", None,
                                  "submit the PR review comments", "send the PR comments to Dana", "I started the PR last week", "I opened the PR yesterday", "start the PR review", "send the pull request description to Dana",
                                  "show me the open pull requests", "what are the 2 open PRs about?", "send the 2 pull requests to Dana"])
def test_naming_or_talking_about_a_pull_request_is_not_a_request_to_open_one(text):
    assert not commit_flow.wants_open_pr(text)


def plan(text, flags, intent, change_cards=False, username="jack"):
    from langchain_core.messages import HumanMessage

    return aw.build_agent_plan(intent, {"username": username, "messages": [HumanMessage(content=text)], "reasoner_flags": flags, "change_cards": change_cards})


@pytest.mark.parametrize("flags,intent", [({"needs_create_pr": True}, "create_pr"), ({}, "conversational")])
def test_open_a_pr_goes_to_the_tool_agent_when_the_page_can_show_the_card_and_the_reason_is_counted(monkeypatch, flags, intent):
    seen = []
    monkeypatch.setattr(aw.llm_turns, "note_route", lambda reasons: seen.append(list(reasons)))
    monkeypatch.setattr(cards, "enabled", lambda: True)
    result = plan("ok now open a PR for that branch", flags, intent, change_cards=True)
    assert result["agents"][0] == "tool_agent" and seen == [["pr_open"]]
    assert "pr_open" in llm_turns.ROUTE_REASONS and "route_alone_pr_open_turns" in llm_turns.FIELDS


def test_without_the_card_or_for_a_guest_open_a_pr_keeps_the_older_route(monkeypatch):
    from backend.services.local_workspace import _GUEST_USERNAMES

    monkeypatch.setattr(cards, "enabled", lambda: True)
    assert plan("ok now open a PR for that branch", {"needs_create_pr": True}, "create_pr")["agents"][0] == "propose_write"            # the page did not say it can show a card
    assert plan("ok now open a PR for that branch", {"needs_create_pr": True}, "create_pr", change_cards=True, username=sorted(_GUEST_USERNAMES)[0])["agents"][0] == "propose_write"


# ---- every pull request request, and a plain Reject ------------------------------------------------------------------------------------------------

def test_a_pull_request_the_reasoner_reads_goes_to_the_tool_agent_whatever_the_wording(monkeypatch):
    monkeypatch.setattr(cards, "enabled", lambda: True)
    text = "and one for the other branch too"                        # no wording the pattern knows: the flag alone says it is a pull request
    assert not commit_flow.wants_open_pr(text)
    assert plan(text, {"needs_create_pr": True}, "conversational", change_cards=True)["agents"][0] == "tool_agent"
    assert plan(text, {}, "create_pr", change_cards=True)["agents"][0] == "tool_agent"
    assert plan(text, {"needs_create_pr": True}, "create_pr")["agents"][0] == "propose_write"                    # a page with no cards keeps the older drafter


@pytest.mark.parametrize("flags", [{"needs_create_pr": True}, {"needs_create_issue": True}, {"needs_send_email": True}, {"needs_create_calendar_event": True}])
@pytest.mark.parametrize("text", ["Reject", "no thanks", "Cancel that.", "never mind", "Reject it", "reject that.", "no, reject it", "please cancel both", "stop it", "don't do it", "never mind that", "hold off on that", "do not do it", "don't approve it", "don\u2019t do it"])
def test_a_plain_rejection_cancels_instead_of_drawing_another_card(monkeypatch, flags, text):
    monkeypatch.setattr(cards, "enabled", lambda: True)
    for change_cards in (False, True):
        result = plan(text, flags, "cancel_action", change_cards=change_cards)
        assert result["agents"] == ["conversational"], (change_cards, result)


def under_a_card(text):
    action = aw.WRITE_ACTIONS["send_email"]
    return aw.classify_intent(text, {"messages": [AIMessage(content=action["card_marker"]), HumanMessage(content=text)]})


@pytest.mark.parametrize("text", ["don't do it", "no, don't do it", "Do not do it.", "don\u2019t do it", "don't approve", "don't approve it yet", "don't go ahead", "I'm not sure", "Reject",
                                  "I don't think you should do it", "I don't want you to do it", "no way, don't ever do it", "don't send it, sure?", "no, go ahead", "I would rather you didn't, sure as anything"])
def test_a_refusal_holding_an_approving_word_never_approves(text):
    assert under_a_card(text) == "cancel_action"
    assert not aw.approves(text)


@pytest.mark.parametrize("text", ["Approve", "yes", "do it", "go ahead", "no problem, go ahead", "don't worry, go ahead", "sure thing", "why not, go ahead", "no worries, do it"])
def test_a_yes_still_approves(text):
    assert under_a_card(text) == "execute_write"


def test_a_no_that_says_what_to_do_instead_is_not_just_a_cancel(monkeypatch):
    monkeypatch.setattr(cards, "enabled", lambda: True)
    result = plan("no, open a PR from feat/y instead", {"needs_create_pr": True}, "cancel_action", change_cards=True)
    assert result["agents"][0] == "tool_agent"


# ---- the tool in a turn -----------------------------------------------------------------------------------------------------------------------------

ASK = "ok now open a PR for feat/x"


@pytest.fixture(autouse=True)
def _clean_cards():
    cards._waiting.clear()
    yield
    cards._waiting.clear()


@pytest.fixture()
def loop_writer(monkeypatch):
    monkeypatch.setattr(svc, "_own_token", lambda username: "own-token")
    monkeypatch.setattr(svc, "_audit", lambda *a: None)


def serve(monkeypatch, github=None):
    github = github or Github()
    sent = []

    def before():
        previous = aw.requests.get

        def get(url, headers=None, params=None, **kwargs):
            if url.startswith(f"https://api.github.com/repos/{REPO}") and not url.endswith("/git/trees") and ("/branches/" in url or "/compare/" in url or url.endswith("/pulls") or url.endswith(REPO)):
                return github(url.split("https://api.github.com")[1], params)
            return previous(url, headers=headers, params=params, **kwargs)

        monkeypatch.setattr(aw.requests, "get", get)
        monkeypatch.setattr(svc, "_post", lambda token, path, payload: sent.append((path, payload)) or reply(201, {"number": 9, "html_url": f"https://github.com/{REPO}/pull/9"}))
        monkeypatch.setattr(svc.apply, "__defaults__", (svc._post,))

    return before, sent


def shown(seen):
    return [c.args[1] for c in seen["emit"].call_args_list if c.args[0] == "change_card"]


def tool(**args):
    return {"tool_action": "open_pull_request", "args": {"head": "feat/x", "title": "Add x", **args}}


@run_async
async def test_open_it_opens_exactly_the_shown_pull_request_once_and_only_after_the_press(monkeypatch, loop_writer):
    before, sent = serve(monkeypatch)
    during = {}

    async def say_yes(card):
        during["sent"] = list(sent)
        await cards.decide("jack", card["proposal_id"], "apply")

    seen = await _drive(monkeypatch, None, say_yes, calls=[tool()], question=ASK, before=before)
    [card] = shown(seen)
    description = {r["label"]: r["value"] for r in card["rows"]}["Description"]
    assert card["action"] == "open_pr" and during["sent"] == [], "nothing is opened while the card waits"
    assert sent == [(f"/repos/{REPO}/pulls", {"title": "Add x", "head": "feat/x", "base": "main", "body": description, "draft": False})]
    assert seen["observations"][0].startswith("APPLIED: Opened pull request #9 from feat/x into main") and {"pr_open_shown": 1} in seen["counts"] and {"pr_open_applied": 1} in seen["counts"]


@run_async
async def test_dont_open_and_no_answer_open_nothing(monkeypatch, loop_writer):
    before, sent = serve(monkeypatch)
    declined = await _drive(monkeypatch, None, press("decline"), calls=[tool()], question=ASK, before=before)
    assert declined["observations"][0].startswith("DECLINED") and sent == [] and {"pr_open_declined": 1} in declined["counts"]
    monkeypatch.setattr(cards, "WAIT_SECONDS", 0.05)

    async def nobody(card):
        return None

    quiet = await _drive(monkeypatch, None, nobody, calls=[tool()], question=ASK, before=before)
    assert quiet["observations"][0].startswith("NO DECISION") and sent == [] and cards.waiting_count() == 0 and {"pr_open_timeout": 1} in quiet["counts"]


class Unreachable(Github):
    """GitHub, except that one read times out."""

    def __init__(self, dies, **kw):
        super().__init__(**kw)
        self.dies = dies

    def __call__(self, path, params=None):
        if self.dies in path:
            raise requests.ReadTimeout("slow")
        return super().__call__(path, params)


@pytest.mark.parametrize("dies", ["/branches/feat", "/branches/main", "/pulls", "/compare/", f"/repos/{REPO}"])
def test_a_read_that_times_out_is_a_refusal_in_words_not_an_exception(dies):
    with pytest.raises(ChangeError, match="could not reach GitHub just now") as problem:
        prep({"head": "feat/x", "title": "Add x"}, Unreachable(dies))
    assert "Nothing was opened" in str(problem.value)


@run_async
async def test_a_read_that_times_out_shows_no_card_and_is_counted_as_refused(monkeypatch, loop_writer):
    before, sent = serve(monkeypatch, Unreachable("/compare/"))
    seen = await _drive(monkeypatch, None, press("apply"), calls=[tool()], question=ASK, before=before)
    assert shown(seen) == [] and sent == [] and "could not reach GitHub just now" in seen["observations"][0] and {"pr_open_refused": 1} in seen["counts"]


@run_async
async def test_a_branch_that_is_not_on_github_shows_no_card_and_is_counted(monkeypatch, loop_writer):
    before, sent = serve(monkeypatch, Github(branches=("main",)))
    seen = await _drive(monkeypatch, None, press("apply"), calls=[tool()], question=ASK, before=before)
    assert shown(seen) == [] and sent == [] and "is not on GitHub" in seen["observations"][0] and {"pr_open_refused": 1} in seen["counts"]


@run_async
async def test_the_tool_is_offered_only_to_a_signed_in_person_on_a_page_that_can_show_the_card(monkeypatch, loop_writer):
    from backend.services.local_workspace import _GUEST_USERNAMES

    before, _ = serve(monkeypatch)
    yes_ = await _drive(monkeypatch, None, press("decline"), calls=[tool()], question=ASK, before=before)
    assert "open_pull_request" in yes_["tools"]
    old = await _drive(monkeypatch, None, press("apply"), calls=[tool()], question=ASK, change_cards=False, before=before)
    assert "open_pull_request" not in old["tools"] and shown(old) == []
    guest = await _drive(monkeypatch, None, press("apply"), calls=[tool()], question=ASK, username=sorted(_GUEST_USERNAMES)[0], before=before)
    assert "open_pull_request" not in guest["tools"] and shown(guest) == []


@run_async
async def test_a_pull_request_is_not_opened_in_a_message_that_read_someone_elses_text(monkeypatch, loop_writer):
    before, sent = serve(monkeypatch)

    class NoMail:
        def get_valid_access_token(self, username):
            raise aw.GoogleCalendarConnectionError("none")

    def setup():
        before()
        monkeypatch.setattr(aw, "GoogleCalendarOAuth", NoMail)

    calls = [{"tool_action": "search_gmail", "args": {"query": "from:anyone"}}, tool()]
    seen = await _drive(monkeypatch, None, press("apply"), calls=calls, question=ASK, before=setup)
    assert shown(seen) == [] and sent == [] and seen["observations"][1].startswith("ERROR: this message already read content written by someone else")


# ---- the places a tool has to be known --------------------------------------------------------------------------------------------------------------

def test_the_tool_is_in_every_set_and_list_that_has_to_know_about_it():
    from backend.services import native_tools

    assert "open_pull_request" in aw._REPO_ONLY_TOOLS and "open_pull_request" in native_tools.REGISTRY and "open_pull_request" in native_tools.NATIVE_DESCRIPTIONS
    for key in ("pr_open_shown", "pr_open_applied", "pr_open_declined", "pr_open_failed", "pr_open_timeout", "pr_open_refused", "pr_open_typed"):
        assert key in self_counters.PR_OPEN_KEYS and key in self_counters._PLAIN_KEYS


def test_the_new_module_logs_nothing():
    import ast
    import pathlib

    source = (pathlib.Path(__file__).resolve().parents[2] / "backend/services/pr_open_service.py").read_text(encoding="utf-8")
    assert "logging" not in source and not [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") in ("info", "warning", "error", "exception", "debug")]


@run_async
async def test_the_turn_records_a_pull_request_as_opened_only_when_it_really_was(monkeypatch, loop_writer):
    before, _ = serve(monkeypatch)
    turn = llm_turns.begin("jack")
    await _drive(monkeypatch, None, press("decline"), calls=[tool()], question=ASK, before=before)
    assert turn.tools["open_pull_request"] == {"calls": 1, "errors": 0} and turn.own_actions == set(), "a declined card is not an error, and nothing was opened"

    def refused(token, path, payload):
        return reply(403, {})

    def refusing():
        before()
        monkeypatch.setattr(svc.apply, "__defaults__", (refused,))

    seen = await _drive(monkeypatch, None, press("apply"), calls=[tool()], question=ASK, before=refusing)
    assert seen["observations"][0].startswith("FAILED") and turn.own_actions == set()
    await _drive(monkeypatch, None, press("apply"), calls=[tool()], question=ASK, before=before)
    assert turn.own_actions == {"open_pull_request"}
