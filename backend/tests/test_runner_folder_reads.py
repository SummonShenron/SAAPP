"""The file pane reading a folder a RUNNER sent, back from the server's copy (local_workspace.runner_folder_paths / read_runner_text, GET /api/local-workspace/files and /file). A folder the browser filled is
read from the person's own disk by that browser, so the server refuses to hand it back; and a path is read only when the snapshot's own index holds it."""
import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.services import local_workspace as lw
from backend.tests.import_app import import_app

app_module = import_app()
USER = "jack@example.com"
OTHER = "dana@example.com"
FILES = {
    "README.md": "# Hello\nsecond line\n",
    "docs/guide.md": "# Guide\n",
    "src/app.py": "print('hi')\n",
    "src/data.bin.txt": "plain\n",
}


def _connect(user=USER, source="runner", files=FILES):
    lw.apply_sync(user, "tallybox", [{"path": p, "content": c} for p, c in files.items()], [], True, source=source)


@pytest.fixture()
def client():
    return TestClient(app_module.app, raise_server_exceptions=False)


@pytest.fixture()
def member(client):
    app_module.app.dependency_overrides[ia.get_current_user] = lambda: {"sub": USER, "email": USER}
    yield client
    app_module.app.dependency_overrides.clear()


# ---- the service ----------------------------------------------------------------------------------------------------------------------------

def test_a_runner_folder_lists_its_paths_and_reads_one_text_file():
    _connect()
    assert lw.runner_folder_paths(USER) == sorted(FILES)
    assert lw.read_runner_text(USER, "docs/guide.md") == {"text": "# Guide\n", "size": 8}
    assert lw.read_runner_text(USER, "README.md")["text"] == "# Hello\nsecond line\n"


def test_a_folder_the_browser_filled_is_never_handed_back():
    _connect(source="browser")
    assert lw.runner_folder_paths(USER) is None and lw.read_runner_text(USER, "README.md") is None


def test_a_word_document_or_spreadsheet_is_never_read_back_because_only_its_outline_is_stored():
    _connect(files={**FILES, "report.docx": "1. Heading\n", "budget.xlsx": "A1\n", "macro.XLSM": "A1\n"})
    paths = lw.runner_folder_paths(USER)
    assert "README.md" in paths and not [p for p in paths if p.lower().endswith((".docx", ".xlsx", ".xlsm"))]
    for name in ("report.docx", "budget.xlsx", "macro.XLSM"):
        assert lw.read_runner_text(USER, name) is None, name


def test_reading_a_file_counts_as_using_the_folder_so_it_does_not_expire_under_the_reader(monkeypatch):
    _connect()
    touched = []
    monkeypatch.setattr(lw, "_touch", lambda who: touched.append(who))
    lw.read_runner_text(USER, "README.md")
    lw.runner_folder_paths(USER)
    assert touched == [USER, USER]
    touched.clear()
    lw.read_runner_text(USER, "nope.md")          # nothing was read: nothing is used
    assert touched == []


def test_hidden_files_are_neither_listed_nor_read_back_though_the_folder_holds_them():
    _connect(files={**FILES, ".sonic/memory.md": "private\n", ".github/workflows/ci.yml": "on: push\n", "docs/.draft.md": "x\n", "~$lock.md": "x\n", ".gitignore": "dist\n"})
    stored = lw.snapshot_paths(USER)
    assert ".sonic/memory.md" in stored and ".gitignore" in stored          # the folder really holds them
    shown = lw.runner_folder_paths(USER)
    assert shown == sorted(FILES)
    for name in (".sonic/memory.md", ".github/workflows/ci.yml", "docs/.draft.md", "~$lock.md", ".gitignore"):
        assert lw.read_runner_text(USER, name) is None, name


def test_a_file_bigger_than_sync_ever_stores_is_not_read_back(monkeypatch):
    _connect()
    assert lw.read_runner_text(USER, "README.md") is not None
    monkeypatch.setattr(lw, "MAX_FILE_BYTES", 5)
    assert lw.read_runner_text(USER, "README.md") is None


def test_no_folder_connected_gives_nothing():
    assert lw.runner_folder_paths(USER) is None and lw.read_runner_text(USER, "README.md") is None


def test_only_a_path_the_index_holds_is_read_and_unsafe_paths_are_refused_before_any_join():
    _connect()
    for bad in ("../x.md", "/etc/passwd", "docs/../README.md", "C:/x", "a\\b", "", None, 5, "docs", "nope.md", "README.md/", "./README.md"):
        assert lw.read_runner_text(USER, bad) is None, bad


def test_a_file_on_the_servers_disk_that_the_folders_index_does_not_hold_is_not_read():
    _connect()
    stray = lw._files_dir(USER) / "stray-note.md"
    stray.write_text("left behind\n", encoding="utf-8")
    assert lw.read_runner_text(USER, "stray-note.md") is None


def test_one_persons_folder_is_not_another_persons():
    _connect(user=OTHER, files={"secret-plan.md": "theirs\n"})
    _connect()
    assert "secret-plan.md" not in lw.runner_folder_paths(USER)
    assert lw.read_runner_text(USER, "secret-plan.md") is None and lw.read_runner_text(OTHER, "secret-plan.md")["text"] == "theirs\n"


def test_a_file_that_is_not_utf8_text_is_not_returned():
    _connect()
    path = lw._files_dir(USER) / "src" / "data.bin.txt"
    path.write_bytes(b"\xff\xfe\x00bad")
    assert lw.read_runner_text(USER, "src/data.bin.txt") is None


# ---- the endpoints --------------------------------------------------------------------------------------------------------------------------

def test_the_list_endpoint_returns_the_runner_folders_paths(member):
    _connect()
    response = member.get("/api/local-workspace/files")
    assert response.status_code == 200 and response.json() == {"files": sorted(FILES)}


def test_the_file_endpoint_returns_text_and_size_and_404s_for_what_the_index_does_not_hold(member):
    _connect()
    ok = member.get("/api/local-workspace/file", params={"path": "docs/guide.md"})
    assert ok.status_code == 200 and ok.json() == {"text": "# Guide\n", "size": 8}
    for bad in ("nope.md", "../README.md", "/etc/passwd", "docs"):
        assert member.get("/api/local-workspace/file", params={"path": bad}).status_code == 404, bad


def test_a_browser_filled_folder_is_a_404_on_both_endpoints(member):
    _connect(source="browser")
    assert member.get("/api/local-workspace/files").status_code == 404
    assert member.get("/api/local-workspace/file", params={"path": "README.md"}).status_code == 404


def test_the_endpoints_ask_for_a_signed_in_caller_and_the_shared_guest_is_turned_away(client):
    for url, params in (("/api/local-workspace/files", None), ("/api/local-workspace/file", {"path": "README.md"})):
        assert client.get(url, params=params).status_code in (401, 403)
        assert client.get(url, params=params, headers={"X-Principal": "guest"}).status_code == 403      # get_member_user: never the shared guest


def test_both_routes_take_the_member_dependency_not_the_one_a_guest_passes():
    routes = {r.path: r for r in app_module.app.routes if getattr(r, "path", "") in ("/api/local-workspace/files", "/api/local-workspace/file")}
    assert len(routes) == 2
    for route in routes.values():
        deps = {d.call for d in route.dependant.dependencies}
        assert ia.get_member_user in deps, route.path


def test_the_new_endpoints_log_nothing_about_the_path():
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2]
    source = (root / "backend" / "services" / "local_workspace.py").read_text(encoding="utf-8")
    tail = source[source.index("def runner_folder_paths"):]
    assert "logger." not in tail
    app_source = (root / "app.py").read_text(encoding="utf-8")
    block = app_source[app_source.index('@app.get("/api/local-workspace/files")'):app_source.index('@app.delete("/api/local-workspace")')]
    assert "logger." not in block
    ast.parse(block.replace("@app", "#@app"))      # still valid code
