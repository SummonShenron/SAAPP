import asyncio
import base64
import sys
from pathlib import Path

import pytest

from backend.utils import checkin_tools, peer_code, self_counters

REPO = "someone/thing"


class Reply:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class GitHub:
    """GitHub as this module asks it: the repository, its contents and its code search. Every call is kept."""

    def __init__(self, private=False, files=None, found=None):
        self.private, self.files, self.found, self.calls = private, files or {}, found or [], []

    def __call__(self, url, headers, params=None):
        self.calls.append((url, headers, params))
        if url == f"{peer_code.API}/repos/{REPO}":
            return Reply(body={"private": self.private})
        if url == f"{peer_code.API}/search/code":
            return Reply(body={"items": self.found})
        path = url.split(f"/repos/{REPO}/contents/")[1]
        if path not in self.files:
            return Reply(404)
        held = self.files[path]
        if isinstance(held, list):
            return Reply(body=held)
        return Reply(body={"type": "file", "encoding": "base64", "content": base64.b64encode(held if isinstance(held, bytes) else held.encode()).decode()})


@pytest.fixture
def github(monkeypatch):
    monkeypatch.setattr(peer_code, "resolve_github_token", lambda username, purpose="", repo=None: "their-token")
    monkeypatch.setattr(peer_code, "get_user_target_repo", lambda username: REPO)

    def use(**kwargs):
        hub = GitHub(**kwargs)
        monkeypatch.setattr(peer_code, "_get", hub)
        return hub

    return use


def item(path, fragment="def thing():", repo=REPO):
    return {"path": path, "repository": {"full_name": repo}, "text_matches": [{"fragment": fragment}]}


def test_only_the_selected_repository_and_only_when_it_is_public(github, monkeypatch):
    github()
    assert peer_code.repo_for("jack") == REPO
    github(private=True)
    assert peer_code.repo_for("jack") == ""
    github()
    monkeypatch.setattr(peer_code, "get_user_target_repo", lambda username: None)
    assert peer_code.repo_for("jack") == ""


def test_a_repository_made_private_part_way_is_not_read(github):
    hub = github(private=True, files={"a.py": "secret = 1"}, found=[item("a.py")])
    for args in ({"path": "a.py"}, {"find": "secret"}, {}):
        assert peer_code.look("jack", REPO, args) == peer_code.UNAVAILABLE
    assert all(url == f"{peer_code.API}/repos/{REPO}" for url, _, _ in hub.calls)          # nothing but the question of whether it is public


@pytest.mark.parametrize("reply", [Reply(404), Reply(body={}), Reply(body={"private": None}), Reply(403)])
def test_anything_but_a_plain_not_private_counts_as_private(monkeypatch, github, reply):
    github()
    monkeypatch.setattr(peer_code, "_get", lambda url, headers, params=None: reply)
    assert peer_code.repo_for("jack") == ""


def test_search_words_cannot_name_another_repository(github):
    hub = github(found=[item("a.py")])
    peer_code.look("jack", REPO, {"find": 'thing repo:other/private OR org:other "x" -y NOT z'})
    asked = hub.calls[-1][2]["q"]
    assert asked.endswith(f" repo:{REPO}") and asked.count(":") == 1 and '"' not in asked
    assert "OR" not in asked.split() and "NOT" not in asked.split() and "-y" not in asked.split()


def test_a_match_from_another_repository_is_dropped_and_so_is_a_secret_file(github):
    github(found=[item("kept.py"), item("theirs.py", repo="other/private"), item("config/.env", "KEY=abc"), item("credentials.json", "KEY=def")])
    words = peer_code.look("jack", REPO, {"find": "KEY"})
    assert "kept.py" in words and "theirs.py" not in words and "abc" not in words and "def\n" not in words and "credentials.json" not in words


@pytest.mark.parametrize("path", ["../../other/private/contents/a.py", "a/../../b", "./a.py", "a\\..\\b", "a\nb", "x" * 400])
def test_a_path_cannot_climb_out(github, path):
    hub = github()
    assert peer_code.look("jack", REPO, {"path": path}) == peer_code.NOT_A_PATH
    assert not [url for url, _, _ in hub.calls if "/contents/" in url]


def test_a_path_is_sent_as_a_path_only(github):
    hub = github()
    peer_code.look("jack", REPO, {"path": "/dir/a file?ref=x#y.py"})
    assert hub.calls[-1][0] == f"{peer_code.API}/repos/{REPO}/contents/dir/a%20file%3Fref%3Dx%23y.py"


@pytest.mark.parametrize("path", [".env", "deploy/.env.production", "keys/server.pem", "credentials.json"])
def test_a_secret_file_is_never_asked_for(github, path):
    hub = github(files={path: "KEY=abc"})
    assert peer_code.look("jack", REPO, {"path": path}) == peer_code.NOT_SHOWN
    assert not [url for url, _, _ in hub.calls if "/contents/" in url]


def test_a_template_of_a_secrets_file_is_fine(github):
    github(files={".env.example": "KEY=your-key-here"})
    assert "your-key-here" in peer_code.look("jack", REPO, {"path": ".env.example"})


def test_a_long_file_is_read_in_parts(github):
    github(files={"long.py": "\n".join(f"line {n} " + "x" * 100 for n in range(1, 301))})
    first = peer_code.look("jack", REPO, {"path": "long.py"})
    assert "    1  line 1 " in first and len(first) < peer_code.RESULT_CHARS + 200
    then = int(first.rsplit("start_line ", 1)[1].rstrip(".)"))
    second = peer_code.look("jack", REPO, {"path": "long.py", "start_line": then})
    assert f"lines {then} to " in second and f"  line {then} " in second and f"  line {then - 1} " not in second


def test_a_folder_lists_its_names_without_the_secret_ones(github):
    github(files={"": [{"name": "src", "type": "dir"}, {"name": "app.py", "type": "file"}, {"name": ".env", "type": "file"}]})
    assert peer_code.look("jack", REPO, {}) == "In the top folder:\nsrc/\napp.py"


def test_what_is_not_text_and_what_is_not_there(github):
    github(files={"pic.png": b"\x89PNG\x00\xff"})
    assert peer_code.look("jack", REPO, {"path": "pic.png"}) == peer_code.NOT_TEXT
    assert peer_code.look("jack", REPO, {"path": "nowhere.py"}) == peer_code.NO_SUCH_PATH
    assert peer_code.look("jack", REPO, {"find": "zzz"}) == peer_code.NOTHING_FOUND


def test_a_failure_is_words_for_the_model_and_only_its_kind_in_the_log(github, monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise RuntimeError("their-token in a message")

    github()
    monkeypatch.setattr(peer_code, "_get", broken)
    assert peer_code.look("jack", REPO, {"path": "a.py"}) == peer_code.UNAVAILABLE and peer_code.repo_for("jack") == ""
    assert "RuntimeError" in caplog.text and "their-token" not in caplog.text


def test_redirects_are_not_followed(monkeypatch):
    seen = {}
    monkeypatch.setattr(peer_code.requests, "get", lambda url, **kwargs: seen.update(kwargs))
    peer_code._get("u", {})
    assert seen["allow_redirects"] is False and seen["timeout"] == peer_code.TIMEOUT_SECONDS


def test_the_secret_names_are_the_ones_the_runner_never_reads():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "runner" / "src"))
    from saapp_runner import filerules

    assert peer_code.SECRET_FILENAMES == filerules.SECRET_FILENAMES and peer_code.SECRET_SUFFIXES == filerules.SECRET_SUFFIXES and peer_code.TEMPLATE_SUFFIXES == filerules.ENV_TEMPLATE_SUFFIXES and peer_code._KEY_FILE.pattern == filerules.SECRET_KEY_FILE.pattern


def test_reading_code_does_not_use_up_the_turns_searches(github):
    github(files={"a.py": "x = 1"})
    lookup = checkin_tools.Lookup(lambda query: ("an earlier exchange", ["one"]), code=peer_code.Reader("jack", REPO))

    async def turn():
        for _ in range(peer_code.MAX_LOOKS):
            await lookup(peer_code.NAME, {"path": "a.py"})
        return [await lookup(checkin_tools.LOOK_UP, {"query": "x"}) for _ in range(checkin_tools.MAX_LOOKUPS + 1)]

    assert asyncio.run(turn()) == ["an earlier exchange"] * checkin_tools.MAX_LOOKUPS + [checkin_tools.USED_UP]
    assert (lookup.searches, lookup.code_reads, lookup.steps) == (checkin_tools.MAX_LOOKUPS, peer_code.MAX_LOOKS, checkin_tools.MAX_LOOKUPS + peer_code.MAX_LOOKS)


@pytest.mark.parametrize("path", [".aws/credentials", ".git-credentials", "config/service-account.json", "keys/my-app-serviceaccount-1a2b.json", "client_secret_123.apps.json", "infra/prod.tfvars",
                                  "infra/terraform.tfstate", "infra/terraform.tfstate.backup", "android/release.jks", "db/.pgpass"])
def test_other_files_that_hold_secrets_are_not_read_or_listed(github, path):
    hub = github(files={path: "token=abc"}, found=[item(path, "token=abc")])
    assert peer_code.look("jack", REPO, {"path": path}) == peer_code.NOT_SHOWN and not [url for url, _, _ in hub.calls if "/contents/" in url]
    assert peer_code.look("jack", REPO, {"find": "token"}) == peer_code.NOTHING_FOUND


@pytest.mark.parametrize("path", ["backend/utils/credentials_utils.py", "docs/service-accounts.md", "src/client_secret_form.tsx"])
def test_code_about_secrets_is_still_read(github, path):
    github(files={path: "def check(): pass"})
    assert "def check(): pass" in peer_code.look("jack", REPO, {"path": path})


def test_each_place_the_code_is_read_has_its_own_registered_counter():
    assert {"peer_code_read", "muse_peer_code_read", "channel_code_read"} <= self_counters.KEYS          # an unregistered key is dropped without a word
