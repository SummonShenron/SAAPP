"""One list of the tools that read text someone else wrote (backend/utils/untrusted_tools.py), used by the tool agent's commit gate and the experience record's note gate. The two had separate copies that
drifted: by 2026-12-19 a turn that read a stranger's pull request could still lead to a pending experience note."""
import pathlib
import re

import pytest

from backend.services import agent_workflow as aw
from backend.utils import experience_capture as ec
from backend.utils import untrusted_tools

ROOT = pathlib.Path(__file__).resolve().parents[2]

# The tools the experience gate did not know on 2026-12-19, though the agent already treated each as untrusted.
WERE_MISSING = ["read_pull_request", "review_pull_request", "read_pr_file_diff", "read_ci_log", "ci_status", "check_deploy_status", "find_google_docs", "read_notes", "browser_type", "check_my_page",
                "look_at_local_page", "start_local_server"]


def may_write_a_note(tools):
    return ec.eligible(guest=False, risk_active=False, energy_tier="open", tools_used=tools)


@pytest.mark.parametrize("name", WERE_MISSING)
def test_a_turn_that_read_one_of_these_can_no_longer_lead_to_an_experience_note(name):
    assert name in untrusted_tools.UNTRUSTED_CONTENT_TOOLS
    assert may_write_a_note([name]) is False
    assert may_write_a_note(["read_repo_file", name]) is False          # one such read among harmless ones is enough


def test_every_tool_on_the_list_closes_the_note_gate_and_a_turn_with_only_the_persons_own_code_does_not():
    for name in untrusted_tools.UNTRUSTED_CONTENT_TOOLS:
        assert may_write_a_note([name]) is False, name
    assert may_write_a_note(["read_repo_file", "search_literal", "propose_local_edits", "read_working_changes", "review_working_changes"]) is True
    assert may_write_a_note([]) is True and may_write_a_note(None) is True


def test_both_gates_use_the_one_list_and_the_agent_still_has_its_narrower_third_party_view_of_it():
    assert aw._UNTRUSTED_CONTENT_TOOLS is untrusted_tools.UNTRUSTED_CONTENT_TOOLS and ec.UNTRUSTED_TOOLS is untrusted_tools.UNTRUSTED_CONTENT_TOOLS
    assert aw._THIRD_PARTY_TEXT_TOOLS < untrusted_tools.UNTRUSTED_CONTENT_TOOLS
    assert {"run_local_command", "run_local_check"} <= untrusted_tools.UNTRUSTED_CONTENT_TOOLS - aw._THIRD_PARTY_TEXT_TOOLS      # the person's own machine: untrusted output, not another person's


@pytest.mark.parametrize("path", ["backend/services/agent_workflow.py", "backend/utils/experience_capture.py", "app.py"])
def test_no_file_keeps_its_own_copy_of_the_list_again(path):
    source = (ROOT / path).read_text(encoding="utf-8")
    copies = [m for m in re.finditer(r"frozenset\(\{[^}]*\}\)", source, re.S) if all(f'"{n}"' in m.group(0) for n in ("read_gmail_message", "web_search", "read_url"))]
    assert not copies, f"{path} holds its own copy of the untrusted-tools list: import it from backend/utils/untrusted_tools.py"


def test_the_shared_module_is_plain_data_with_no_imports():
    source = (ROOT / "backend" / "utils" / "untrusted_tools.py").read_text(encoding="utf-8")
    assert not re.search(r"^(?:import|from)\s", source, re.M)
    assert all(isinstance(n, str) and n for n in untrusted_tools.UNTRUSTED_CONTENT_TOOLS) and isinstance(untrusted_tools.UNTRUSTED_CONTENT_TOOLS, frozenset)


def test_the_experience_note_that_followed_a_pull_request_read_is_refused_at_the_app_gate_too():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "set(llm_turn.tools) & experience_capture.UNTRUSTED_TOOLS" in source          # app.py's own check reads the same list


# ---- calendar reads (a stranger's invite lands on the calendar with text its sender chose) ----------------------------------------------------------

CALENDAR_READS = ["list_google_calendar_events", "list_outlook_calendar_events"]


@pytest.mark.parametrize("name", CALENDAR_READS)
def test_a_calendar_read_is_untrusted_text_for_every_gate_and_for_the_experience_note_gate(name):
    assert name in untrusted_tools.UNTRUSTED_CONTENT_TOOLS
    assert name in aw._UNTRUSTED_CONTENT_TOOLS and name in aw._THIRD_PARTY_TEXT_TOOLS, "the pull request, merge, letter, API-write and memory.md gates all read this set"
    assert may_write_a_note([name]) is False


def test_the_only_exemption_is_the_invitation_gate_and_it_names_exactly_the_calendar_reads():
    assert untrusted_tools.CALENDAR_READ_TOOLS == frozenset(CALENDAR_READS)
    assert untrusted_tools.CALENDAR_READ_TOOLS <= untrusted_tools.UNTRUSTED_CONTENT_TOOLS
    source = (ROOT / "backend" / "services" / "agent_workflow.py").read_text(encoding="utf-8")
    assert source.count("untrusted_tools.CALENDAR_READ_TOOLS") == 1, "no other gate may take the calendar reads out"


# ---- the listing tools (a stranger's pull request title or commit message is text its author chose) ---------------------------------------------------

LISTINGS = ["list_pull_requests", "list_commits"]


@pytest.mark.parametrize("name", LISTINGS)
def test_a_pull_request_or_commit_listing_is_untrusted_text_for_every_gate_and_for_the_experience_note_gate(name):
    assert name in untrusted_tools.UNTRUSTED_CONTENT_TOOLS
    assert name in aw._UNTRUSTED_CONTENT_TOOLS and name in aw._THIRD_PARTY_TEXT_TOOLS, "the commit, merge, pull request, letter, API-write and memory.md gates all read this set"
    assert may_write_a_note([name]) is False
    assert name not in untrusted_tools.CALENDAR_READ_TOOLS, "only the calendar reads are exempt, and only from the invitation gate"


# ---- every name is a tool that exists ---------------------------------------------------------------------------------------------------------------

def test_every_name_on_the_list_is_a_tool_that_exists_so_a_typo_cannot_leave_a_tool_unguarded():
    from backend.services import maps_tools, native_tools

    known = set(native_tools.REGISTRY) | set(maps_tools.tool_names()) | {"shared_page"}          # shared_page is not a tool: it is a page shared with the message (backend/utils/browser_extension.py)
    unknown = sorted(untrusted_tools.UNTRUSTED_CONTENT_TOOLS - known)
    assert not unknown, f"not a tool Sonic has (misspelled or renamed?): {unknown}"


# ---- the reason a refusal gives -----------------------------------------------------------------------------------------------------------------------

def test_every_refusal_names_the_sources_from_the_one_shared_wording():
    source = (ROOT / "backend" / "services" / "agent_workflow.py").read_text(encoding="utf-8")
    refusals = [line for line in source.splitlines() if "read content written by someone else" in line]
    assert len(refusals) == 13               # the open_pull_request refusal is the eighth, the post_pr_review one the ninth, the ask_muse one the tenth, the consult_muse one the eleventh, the consult_sonnet one the twelfth, the start_cloud_task one the thirteenth
    for line in refusals:
        wanted = "READ_FROM_OTHERS_FOR_INVITES" if "people are not invited" in line else "READ_FROM_OTHERS"
        assert f"({{untrusted_tools.{wanted}}})" in line and line.strip().lstrip('return (').startswith('f"'), line.strip()[:120]


def test_the_wording_names_a_calendar_event_except_where_a_calendar_read_does_not_close_the_gate():
    assert "a calendar event" in untrusted_tools.READ_FROM_OTHERS
    assert "calendar" not in untrusted_tools.READ_FROM_OTHERS_FOR_INVITES
    for source_kind in ("web page", "email", "pull request", "commit list", "shared document", "logs"):
        assert source_kind in untrusted_tools.READ_FROM_OTHERS and source_kind in untrusted_tools.READ_FROM_OTHERS_FOR_INVITES
