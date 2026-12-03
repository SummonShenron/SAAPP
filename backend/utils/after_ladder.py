"""What Sonic does once the questions about their people are over and it is just them and Sonic.

THE FAILURE (2026-12-02, Jack): the support ladder asks who could be with them, and Sonic was good at that. Once they answered ("it's just me", "no one"), the listening mode built on 2026-11-01
said to reflect, ask at most one question and make ONE offer from their interests, once. After that it had nothing new to bring, so the replies repeated themselves or drifted back to
"is anyone around?", which sounded like not listening. Jack: not a therapist mode; when it is just them and Sonic, Sonic should step up.

THE RULE: code picks one MOVE for each listening reply, from what a good friend does, and the reply carries it as a mark (MARK, saved with the conversation: app_utils.SAVED_MARKS) so the same
move is not made twice in a row:
- "stay": help them put words to what is going on and say honestly what Sonic notices; no offer this time.
- "next_hour": one small, concrete thing for the next hour that looks after their body or their night.
- "together": something to do together, from what they are into (only when Sonic knows something they are into).
- "lightness": follow them into something lighter, when they want a break (the reading's need is "distraction").
The first reply after the level is raised makes no move: it takes in what they said. Pure: no model call, no database, no text in any log line.
"""
from typing import Any, List, Optional, Sequence

MARK = "ladder_move"
MOVES = ("stay", "next_hour", "together", "lightness")
AVOID_LAST = 2                  # a move is not made if one of the last this-many replies made it (so "stay" and "next_hour" alternate when nothing else fits)

BLOCKS = {
    "stay": (
        "THIS REPLY'S MOVE: STAY WITH IT. Help them put words to what is going on underneath what they said, and tell them honestly one thing you notice in it (in plain words, "
        "not a diagnosis, not a silver lining). Notice something in what they actually said: no theory about why they do things or what their words reveal about them. "
        "Let them know you are here for as long as they want to talk. Offer nothing else this time.\n"
    ),
    "next_hour": (
        "THIS REPLY'S MOVE: THE NEXT HOUR. After taking in what they said, offer ONE small, concrete thing for the next hour that looks after their body or their night, chosen from what "
        "they have told you (something to eat, a glass of water, a shower, a few minutes of fresh air, getting into bed with a plan for sleep). A gentle suggestion they can ignore, one "
        "thing only, never a list, and never framed as fixing how they feel.\n"
    ),
    "together": (
        "THIS REPLY'S MOVE: DO SOMETHING TOGETHER. After taking in what they said, invite them, with no pressure, to do one thing with you that comes from what they are into (below): "
        "something you can really do now in this chat (work on their project or code, talk through a game or a show, plan or write something). If they turned an offer like this down "
        "earlier, offer something different or just stay with them.\n"
    ),
    "lightness": (
        "THIS REPLY'S MOVE: A BREAK. They want something else to think about: follow their lead into something lighter (a topic they love, something to do together, a little humour if it "
        "fits), without pretending nothing is wrong, and let them come back to it whenever they want.\n"
    ),
}
LEAD = (
    "It is just them and you right now. You are the support tonight: step up and stay, don't hand them off, and don't go back to asking who else is around.\n"
)


def recent_moves(messages: Sequence[Any]) -> List[str]:
    """The moves the last AVOID_LAST replies made, most recent first (a reply with no move adds nothing)."""
    replies = [m for m in messages or [] if str(getattr(m, "type", "") or "") == "ai"][-AVOID_LAST:]
    moves = [(getattr(m, "additional_kwargs", None) or {}).get(MARK) for m in reversed(replies)]
    return [move for move in moves if move in MOVES]


def choose(messages: Sequence[Any], *, fresh: bool, need: str = "", has_interests: bool = False) -> Optional[str]:
    """This listening reply's move, or None on the reply that answers the message which raised the level."""
    if fresh:
        return None
    recent = recent_moves(messages)
    order: List[str] = (["lightness", "together"] if need == "distraction" else []) + ["stay", "next_hour", "together"]
    for move in order:
        if move == "together" and not has_interests:
            continue
        if move not in recent:
            return move
    return "stay"


def block(move: Optional[str], interests: Sequence[str] = ()) -> str:
    """The lines the listening block gets for this move ("" for none). "together" and "lightness" list what they are into, when Sonic knows."""
    if move not in BLOCKS:
        return ""
    text = LEAD + BLOCKS[move]
    if move in ("together", "lightness") and interests:
        text += "WHAT THEY ARE INTO (from what they have told you before):\n" + "".join(f"  - {item}\n" for item in interests)
    return text
