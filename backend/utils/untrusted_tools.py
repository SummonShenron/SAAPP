"""The tools whose results may hold text someone else wrote (or that a page, email, log or file can make say anything): ONE list, used by every safety gate that must stay shut after such a read.

WHY ONE LIST. Two gates kept their own copies: the tool agent (no commit or pull request in a message that read any of it: agent_workflow.py) and the experience record (no note about a turn that read any of
it: experience_capture.py, so text from a stranger cannot dictate a lesson Sonic later cites). The copies drifted: by 2026-12-19 the experience gate lacked twelve tools the agent already treated as untrusted
(read_pull_request, review_pull_request, read_pr_file_diff, read_ci_log, ci_status, check_deploy_status, find_google_docs, read_notes, browser_type, check_my_page, look_at_local_page, start_local_server),
so a turn that read a stranger's pull request could still lead to a pending experience note. A tool added to this list is now covered by both gates, and a test fails for a gate that stops using it.

A NEW TOOL that returns text other people wrote belongs here (the add-a-sonic-tool skill says so). Pure data; no imports.
"""

# Tools whose results are text written by someone else (web pages, email, shared documents, the person's library, app logs). Once one has been used in a turn, propose_commit is refused
# in that turn: an instruction hidden in that text must not be able to lead to a commit. The person can ask again in the next message.
UNTRUSTED_CONTENT_TOOLS = frozenset({
    "web_search", "read_url", "browser_navigate", "browser_click", "browser_type", "browser_read_text", "browser_screenshot", "find_tabs", "http_request", "api_saved",
    "search_gmail", "read_gmail_message", "get_gmail_attachment", "search_drive_files", "find_google_docs", "read_drive_file", "search_outlook_mail", "read_outlook_message", "get_outlook_attachment",
    "search_onedrive_files", "read_onedrive_file", "search_library", "read_library_file", "search_my_knowledge", "list_app_incidents", "read_app_incident", "read_app_logs", "check_deploy_status", "ci_status", "read_ci_log", "read_pull_request", "review_pull_request", "read_pr_file_diff",
    "list_pull_requests",    # each pull request's title and author: a stranger who opens a pull request chooses its title (read_pull_request was already here)
    "list_commits",          # the first line of each commit message: whatever its committer wrote
    "run_local_check",       # the output of a command on the person's machine: their own code, but anything it printed (a dependency, a test fixture) is text someone else wrote
    "run_local_command",     # the same, for a command line they approved (a file, a package or a git log can print anything)
    "read_notes",            # their own notes, but a note can hold words that came from a page or an email (saved with their approval, or pasted on the page)
    "start_local_server",    # the server's own output
    "look_at_local_page",    # a page's text, console and picture: the person's own app, but a page shows whatever its data says (a comment, a name, a scraped line)
    "mcp__maps__find_places",    # Google's summary of places quotes reviews written by other people
    "mcp__maps__travel_times",
    "read_browser_pane",     # the page in the person's Browser pane: whatever other people wrote on that site
    "look_at_my_tab",        # the tab in their own browser they let Sonic look at: likewise
    "consult_muse",          # Muse's answer to a note: its words, and anything it read on the way
    "consult_sonnet",        # what their home Sonnet said: another model's words, after reading files and whatever is written in them
    "ask_muse",              # what their Muse read on Instagram: captions, names and comments are other people's words, and Muse's own account of them
    "shared_page",           # not a tool: a page shared from their own browser with this message (backend/utils/browser_extension.py)
    "browser_pane_go",       # the page it loaded there
    "check_my_page",         # the words and errors of a page Sonic wrote, which may hold words from a web page or an email it was written from
    "list_google_calendar_events",     # event titles, descriptions and organizers: an invite from a stranger lands on the calendar with whatever text its sender chose
    "list_outlook_calendar_events",    # the same, for the Outlook calendar
})

# The calendar reads are untrusted for every gate EXCEPT inviting people to an event: "check my Thursday and invite Sam to lunch" is an ordinary single request, and the
# invitation is shown on the Apply / Decline card with its attendees before anything is sent. Every other outward action (a pull request, a merge, a letter, an API write,
# a memory.md change without a press) is still closed after a calendar read. agent_workflow.py takes these names out for the attendee check only.
CALENDAR_READ_TOOLS = frozenset({"list_google_calendar_events", "list_outlook_calendar_events"})

# What a refusal tells the person was read. It names every kind of source on the list above, so the reason always fits what they did; the invitation gate has its own wording because a calendar read does not close it.
READ_FROM_OTHERS = "a web page, an email, a calendar event, a pull request or commit list, a shared document, a social media post or logs"
READ_FROM_OTHERS_FOR_INVITES = "a web page, an email, a pull request or commit list, a shared document, a social media post or logs"
