"""Whether Sonic's applied edits made it into the default branch: fingerprints, verdicts, the daily look on GitHub, the question after a dropped edit, and the wiring at Apply and at proposal time
(backend/utils/edit_landing.py, backend/services/edit_landing_check.py; the coding goal's reward since 2026-12-10)."""
import asyncio
import base64
import pathlib
from datetime import datetime, timedelta, timezone

import pytest

from backend.services import edit_landing_check as chk
from backend.services import git_commit
from backend.services import local_edit_decisions as led
from backend.tests.fake_runner_db import FakeDB
from backend.utils import edit_landing as el
from backend.tests.import_app import import_app

ROOT = pathlib.Path(__file__).resolve().parents[2]
NOW = datetime.now(timezone.utc) - timedelta(hours=1)
REPO = "jack/saapp"

OLD = "def greet(name):\n    return 'hi ' + name\n"
NEW = "def greet(name):\n    greeting = 'hello'\n    return greeting + ' ' + name\n\n}\n"


# ---- fingerprints --------------------------------------------------------------------------------------------------------------------------------------

def test_only_new_lines_with_substance_are_fingerprinted_whitespace_ignored():
    prints = el.fingerprint(OLD, NEW, "jack")
    assert prints == [el.line_hash("jack", "greeting = 'hello'"), el.line_hash("jack", "return greeting + ' ' + name")]
    assert el.fingerprint(OLD, "def   greet(name):\n\treturn 'hi '   + name\n", "jack") == [], "a line the file already had, however it is spaced, is not Sonic's"
    assert el.fingerprint("", "}\n);\n  \nend\n", "jack") == [], "lines with no substance prove nothing"
    assert el.fingerprint(None, "x = 1\nx = 1\n", "jack") == [el.line_hash("jack", "x = 1")], "each line once"
    assert el.fingerprint(OLD, NEW, "jack") != el.fingerprint(OLD, NEW, "mallory"), "salted by the person"
    assert len(el.fingerprint("", "\n".join(f"value_{i} = {i}" for i in range(500)), "jack")) == el.MAX_LINES_PER_FILE


def test_a_proposals_files_are_fingerprinted_except_sonics_own_and_ones_with_nothing_new():
    prints = el.fingerprints({"src/a.py": OLD, "src/b.py": "same line here\n", ".sonic/notes.md": ""}, {"src/a.py": NEW, "src/b.py": "same line here\n", ".sonic/notes.md": "a note of mine\n", "src/new.py": "print('new')\n"}, "jack")
    assert set(prints) == {"src/a.py", "src/new.py"}


def test_lines_are_found_in_a_later_text_and_the_share_decides_the_verdict():
    prints = el.fingerprint(OLD, NEW, "jack")
    assert el.present(prints, "  greeting   = 'hello'\nreturn greeting + ' ' + name\n", "jack") == 2
    assert el.present(prints, "greeting = 'hello'\n", "jack") == 1 and el.present(prints, "", "jack") == 0
    assert el.verdict(0.8) == el.KEPT and el.verdict(0.79) == el.REWORKED and el.verdict(0.2) == el.REWORKED and el.verdict(0.19) == el.DROPPED


@pytest.mark.parametrize("origin, repo", [("jack/saapp", "jack/saapp"), ("https://github.com/jack/saapp.git", "jack/saapp"), ("git@github.com:jack/saapp.git", "jack/saapp"),
                                          ("https://gitlab.com/jack/saapp.git", ""), ("", ""), ("jack", ""), ("../../x/y z", "")])
def test_the_repository_comes_only_from_a_github_origin(origin, repo):
    assert el.repo_from_origin(origin) == repo


# ---- the record and its verdict ----------------------------------------------------------------------------------------------------------------------

def recorded(db, files=None, now=NOW, proposal="p1"):
    assert el.record(db, "jack", proposal, REPO, files or {"src/a.py": el.fingerprint(OLD, NEW, "jack")}, now) == "recorded"
    return db[el.COLLECTION].find_one({"proposal_id": proposal})


def test_an_applied_edit_is_noted_with_hashes_and_paths_only_and_once():
    db = FakeDB()
    row = recorded(db)
    assert row["status"] == el.PENDING and row["repo"] == REPO and row["lines"] == 2 and row["deadline"] == NOW + timedelta(days=14)
    assert "hello" not in repr(row) and "greet" not in repr(row), "no code text is stored"
    assert el.record(db, "jack", "p1", REPO, {"src/a.py": ["x"]}, NOW) == "nothing"
    assert el.record(db, "jack", "p2", "https://gitlab.com/a/b", {"src/a.py": ["x"]}, NOW) == "no_repo"
    assert el.record(db, "jack", "p3", REPO, {}, NOW) == "nothing" and el.record(None, "jack", "p4", REPO, {"a": ["x"]}, NOW) == "nothing"


def test_undo_withdraws_a_waiting_edit_and_only_the_owners():
    db = FakeDB()
    recorded(db)
    assert el.withdraw(db, "mallory", "p1") is False
    assert el.withdraw(db, "jack", "p1") is True and db[el.COLLECTION].find_one({})["status"] == el.WITHDRAWN
    assert el.due(db, NOW + timedelta(days=30)) == []


def look_at(row, found, touched=False, days=1):
    return el.apply_look(row, {"found": found, "touched": touched}, NOW + timedelta(days=days))


def test_kept_as_soon_as_most_lines_are_there_otherwise_it_waits_for_the_deadline():
    db = FakeDB()
    row = recorded(db, {"a.py": [f"h{i}" for i in range(10)]})
    assert look_at(row, 8)["status"] == el.KEPT
    waiting = look_at(row, 7, touched=True)
    assert "status" not in waiting and waiting["best_share"] == 0.7 and waiting["next_check_at"] == NOW + timedelta(days=2)


def test_at_the_deadline_the_best_share_ever_seen_decides():
    db = FakeDB()
    row = recorded(db, {"a.py": [f"h{i}" for i in range(10)]})
    assert look_at({**row, "best_share": 0.5, "touched": True}, 1, days=14)["status"] == el.REWORKED
    assert look_at({**row, "best_share": 0.1, "touched": True}, 1, days=14)["status"] == el.DROPPED
    assert look_at(row, 0, touched=True, days=14)["status"] == el.DROPPED
    assert look_at(row, 0, touched=False, days=14)["status"] == el.NEVER_SHIPPED
    assert look_at(row, 0, touched=True, days=13)["best_share"] == 0.0 and "status" not in look_at(row, 0, touched=True, days=13)


def test_an_edit_that_could_never_be_read_is_unjudged_and_one_read_once_is_still_judged():
    db = FakeDB()
    row = recorded(db)
    assert "status" not in el.apply_look(row, None, NOW + timedelta(days=3))
    assert el.apply_look(row, None, NOW + timedelta(days=14))["status"] == el.UNJUDGED
    assert el.apply_look({**row, "read_ok": True, "touched": True, "best_share": 0.5}, None, NOW + timedelta(days=14))["status"] == el.REWORKED


def judged(db, status, hours_ago, user="jack", asked=None, proposal=None):
    db[el.COLLECTION].insert_one({"_id": proposal or f"{status}{hours_ago}{user}", "username": user, "proposal_id": proposal or "x", "repo": REPO, "status": status,
                                  "judged_at": NOW - timedelta(hours=hours_ago), "applied_at": NOW - timedelta(days=15), "files": {"src/runner_jobs.py": ["h"]}, "best_share": 0.05,
                                  **({"asked_at": asked} if asked else {})})


def test_the_goal_reads_the_latest_thirty_judged_edits_and_the_thirty_before():
    db = FakeDB()
    for i in range(30):
        judged(db, el.KEPT if i < 24 else el.DROPPED, i)
    for i in range(30, 45):
        judged(db, el.REWORKED, i)
    judged(db, el.UNJUDGED, 0)
    judged(db, el.WITHDRAWN, 0)
    numbers = el.window_numbers(db)
    assert (numbers["kept"], numbers["not_kept"], numbers["previous_kept"], numbers["previous_not_kept"]) == (24, 6, 0, 15)
    assert numbers["by_verdict"] == {el.KEPT: 24, el.REWORKED: 0, el.DROPPED: 6, el.NEVER_SHIPPED: 0}
    assert el.window_numbers(None)["kept"] == 0


# ---- the question after a dropped edit --------------------------------------------------------------------------------------------------------------

def test_the_newest_recent_dropped_edit_is_asked_about_once_and_only_its_owners():
    db = FakeDB()
    judged(db, el.DROPPED, 30, proposal="older")
    judged(db, el.DROPPED, 3, proposal="newer")
    judged(db, el.DROPPED, 24 * 20, proposal="stale")
    judged(db, el.REWORKED, 1, proposal="reworked")
    judged(db, el.DROPPED, 1, user="mallory", proposal="theirs")
    row = el.to_ask(db, "jack", NOW)
    assert row["proposal_id"] == "newer"
    el.mark_asked(db, row["_id"], NOW)
    assert el.to_ask(db, "jack", NOW)["proposal_id"] == "older"
    el.mark_asked(db, el.to_ask(db, "jack", NOW)["_id"], NOW)
    assert el.to_ask(db, "jack", NOW) is None, "a reworked edit and one judged weeks ago are not asked about"


def test_the_question_names_the_files_and_the_day_and_says_ask_once():
    row = {"repo": REPO, "files": {"src/b.py": ["h"], "src/a.py": ["h"]}, "best_share": 0.05, "applied_at": datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)}
    block = el.question_block(row, "America/Chicago")
    assert "`src/a.py`, `src/b.py` in jack/saapp" in block and "On Tuesday December 1" in block and "at most 5% of the lines" in block
    assert "ask them ONCE" in block and "it is not raised again either way" in block
    many = el.question_block({**row, "files": {f"f{i}.py": ["h"] for i in range(5)}})
    assert "and 2 more" in many


# ---- the look on GitHub ---------------------------------------------------------------------------------------------------------------------------------

class FakeGitHub:
    def __init__(self, files=None, touched=False, status=200):
        self.files, self.touched, self.status, self.calls = files or {}, touched, status, []

    def request(self, method, path, body=None):
        self.calls.append((method, path))
        assert method == "GET", "the look only ever reads"
        if path == f"/repos/{REPO}":
            return (self.status, {"default_branch": "trunk"} if self.status == 200 else {"message": "Not Found"})
        if path.startswith(f"/repos/{REPO}/contents/"):
            name = path.split("/contents/")[1].split("?")[0]
            assert path.endswith("?ref=trunk"), "the default branch is read"
            if name not in self.files:
                return 404, {}
            return 200, {"encoding": "base64", "content": base64.b64encode(self.files[name].encode()).decode()}
        if path.startswith(f"/repos/{REPO}/commits?sha=trunk&path="):
            return 200, ([{"sha": "c1"}] if self.touched else [])
        raise AssertionError(path)


def test_the_look_counts_lines_on_the_default_branch_and_asks_about_commits_only_when_not_kept():
    db = FakeDB()
    row = recorded(db)
    kept = FakeGitHub({"src/a.py": NEW})
    assert chk.look(kept, row) == {"found": 2, "touched": False} and not any("/commits" in p for _, p in kept.calls)
    gone = FakeGitHub({"src/a.py": OLD}, touched=True)
    assert chk.look(gone, row) == {"found": 0, "touched": True}
    assert chk.look(FakeGitHub({}), row) == {"found": 0, "touched": False}, "a file not on the branch has none of the lines"
    assert chk.look(FakeGitHub(status=404), row) is None


def test_a_pass_judges_what_is_due_with_the_owners_own_token_and_counts_it(monkeypatch):
    db = FakeDB()
    recorded(db, proposal="kept")
    recorded(db, proposal="later", now=NOW + timedelta(hours=12))
    recorded(db, proposal="no_token")
    db[el.COLLECTION].update_one({"proposal_id": "no_token"}, {"$set": {"username": "nobody"}})
    counted = []
    monkeypatch.setattr("backend.utils.self_counters.record_turn_counts", lambda c, *a, **k: counted.append(dict(c)))
    apis = []
    counts = chk.run_pass(db, NOW + timedelta(hours=25), token_for=lambda user: "tok-jack" if user == "jack" else None,
                          api_for=lambda token: apis.append(token) or FakeGitHub({"src/a.py": NEW}))
    assert db[el.COLLECTION].find_one({"proposal_id": "kept"})["status"] == el.KEPT
    assert db[el.COLLECTION].find_one({"proposal_id": "later"})["status"] == el.PENDING, "not due yet"
    assert db[el.COLLECTION].find_one({"proposal_id": "no_token"})["status"] == el.PENDING
    assert apis == ["tok-jack"] and counts == {"edit_landing_kept": 1, "edit_landing_check_failed": 1} and counted == [counts]


def test_a_file_github_will_not_hand_over_as_text_is_a_failed_look_not_zero_lines():
    class TooBig(FakeGitHub):
        def request(self, method, path, body=None):
            if "/contents/" in path:
                return 200, {"encoding": "none", "content": ""}          # what the contents API gives for a file over 1 MB
            return super().request(method, path, body)

    db = FakeDB()
    assert chk.look(TooBig({"src/a.py": NEW}), recorded(db)) is None


def test_github_unreachable_is_a_failed_look_not_a_crash(monkeypatch):
    class Down:
        def request(self, *a, **k):
            raise git_commit.GitCommitError("GitHub could not be reached")

    db = FakeDB()
    row = recorded(db)
    assert chk.look(Down(), row) is None


# ---- the wiring -------------------------------------------------------------------------------------------------------------------------------------------

def test_apply_records_the_edit_with_the_folders_origin_and_undo_withdraws_it(monkeypatch):
    app_module = import_app()
    db = FakeDB()
    counted = []
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module, "record_turn_counts", lambda c, *a, **k: counted.append(dict(c)))
    monkeypatch.setattr(app_module.activation, "mark", lambda *a, **k: None)
    monkeypatch.setattr(app_module.applied_changes, "record", lambda *a, **k: None)
    monkeypatch.setattr(app_module.code_plan_utils, "record_applied_for_user", lambda *a, **k: 0)
    led.remember_proposal("jack", "pa", {"src/a.py": (2, 1)}, {"src/a.py": el.fingerprint(OLD, NEW, "jack")})
    asyncio.run(app_module.report_local_edit_decision("pa", app_module.EditDecisionRequest(outcome="applied", repo="git@github.com:jack/saapp.git"), {"sub": "jack"}))
    row = db[el.COLLECTION].find_one({"proposal_id": "pa"})
    assert row["repo"] == REPO and row["files"] == {"src/a.py": el.fingerprint(OLD, NEW, "jack")} and {"edit_landing_recorded": 1} in counted
    asyncio.run(app_module.report_local_edit_decision("pa", app_module.EditDecisionRequest(outcome="undone"), {"sub": "jack"}))
    assert db[el.COLLECTION].find_one({"proposal_id": "pa"})["status"] == el.WITHDRAWN and {"edit_landing_withdrawn": 1} in counted
    led.remember_proposal("jack", "pb", {"src/a.py": (2, 1)}, {"src/a.py": ["h"]})
    asyncio.run(app_module.report_local_edit_decision("pb", app_module.EditDecisionRequest(outcome="applied"), {"sub": "jack"}))
    assert db[el.COLLECTION].find_one({"proposal_id": "pb"}) is None and {"edit_landing_no_repo": 1} in counted
    led.remember_proposal("jack", "pc", {"src/a.py": (2, 1)}, {"src/a.py": ["h"]})
    asyncio.run(app_module.report_local_edit_decision("pc", app_module.EditDecisionRequest(outcome="applied", repo=REPO), {"sub": "mallory"}))
    assert db[el.COLLECTION].find_one({"proposal_id": "pc"}) is None, "someone else's proposal has no fingerprints for them"


def test_a_real_proposal_remembers_the_fingerprints_of_the_lines_it_adds(monkeypatch):
    from backend.tests.test_local_edit_decisions import _drive, _text_on_server
    from backend.tests.test_local_edits import _connect_folder

    _connect_folder()
    seen = asyncio.run(_drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"))) if asyncio.iscoroutinefunction(_drive) else _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"))
    prints = led.fingerprints_for("jack", seen["card"]["proposal_id"])
    new_line = next(line for line in _text_on_server("src/app.py").splitlines() if "'hello ' + name" in line)
    assert prints == {"src/app.py": [el.line_hash("jack", el.normalize(new_line))]}
    assert led.fingerprints_for("mallory", seen["card"]["proposal_id"]) == {}


def test_the_question_is_offered_on_a_return_spent_once_and_counted_and_the_loop_is_started():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "edit_landing_row = await asyncio.to_thread(edit_landing.to_ask, get_db(), username, _now)" in source
    assert "edit_landing_context=edit_landing_context," in source
    assert 'await asyncio.to_thread(edit_landing.mark_asked, get_db(), edit_landing_row["_id"])' in source
    assert "edit_landing_task = spawn_background_task(edit_landing_check.run_schedule(get_db))" in source and "edit_landing_task.cancel()" in source
    from backend.components.constraints import build_voice_prompt

    assert "DID NOT MAKE IT INTO THEIR MAIN BRANCH" in build_voice_prompt(grounding_block="", data="", history="", question="hi", edit_landing_context="ONE OF YOUR CODE CHANGES DID NOT MAKE IT INTO THEIR MAIN BRANCH")


def test_every_counter_is_registered_and_the_records_go_with_forget_everything():
    from backend.utils import memory_erase, self_counters

    for key in ("edit_landing_recorded", "edit_landing_no_repo", "edit_landing_withdrawn", "edit_landing_check_failed", "edit_landing_asked", "edit_landing_not_asked",
                *(f"edit_landing_{status}" for status in (*el.JUDGED, el.UNJUDGED))):
        assert key in self_counters.KEYS, key
    assert el.COLLECTION in memory_erase.ERASED_COLLECTIONS


def test_nothing_about_an_edit_is_logged():
    import ast

    for module in (el, chk):
        tree = ast.parse(pathlib.Path(module.__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") in ("info", "warning", "error", "debug", "exception"):
                assert all(isinstance(arg, ast.Constant) for arg in node.args), ast.unparse(node)
