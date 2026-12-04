"""Issue lifecycle rules. The system never changes an issue's status by itself: every transition is a person's decision."""
STATUSES = ("open", "monitoring", "escalated", "resolved", "dismissed")
ACTIVE = ("open", "monitoring", "escalated")

ALLOWED: dict[str, set[str]] = {
    "open": {"monitoring", "escalated", "resolved", "dismissed"},
    "monitoring": {"open", "escalated", "resolved", "dismissed"},
    "escalated": {"monitoring", "resolved"},
    "resolved": {"open"},       # reopen
    "dismissed": {"open"},      # reopen
}
# A written reason is required wherever someone could later ask "why was this closed / raised / reopened?"
COMMENT_REQUIRED = {"escalated", "resolved", "dismissed"}


def check_transition(frm: str, to: str, comment: str | None) -> str | None:
    """Return an error message, or None if the move is allowed."""
    if to not in STATUSES:
        return f"Unknown status '{to}'"
    if to not in ALLOWED.get(frm, set()):
        return f"Cannot move an issue from {frm} to {to}"
    if (to in COMMENT_REQUIRED or frm in ("resolved", "dismissed")) and not (comment and comment.strip()):
        return "A comment is required for this change"
    return None
