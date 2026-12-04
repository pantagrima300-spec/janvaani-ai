"""Password policy. Deliberately small: length is what matters most (NIST 800-63B), plus a few cheap rejections.

The common-password list is a short built-in sample, not a breach corpus. For production consider checking
against a larger list (e.g. HIBP k-anonymity) - that needs a network call and was not added without approval.
"""
COMMON = {
    "password", "password1", "password123", "passw0rd123", "qwerty12345", "qwertyuiop", "1234567890", "12345678910",
    "iloveyou123", "welcome123", "welcome1234", "admin12345", "administrator", "letmein1234", "changeme123",
    "uttarakhand", "uttarakhand123", "janvaani123", "janvaani@123", "india12345", "dehradun123",
}


def check_password(pw: str, email: str = "") -> str | None:
    """Return a human-readable problem, or None if acceptable."""
    if len(pw) < 10:
        return "Password must be at least 10 characters"
    if len(pw) > 128:
        return "Password must be at most 128 characters"
    if pw.isdigit():
        return "Password must not be digits only"
    if len(set(pw)) < 5:
        return "Password is too repetitive"
    low = pw.lower()
    if low in COMMON:
        return "Password is too common"
    local = email.split("@")[0].lower() if email else ""
    if len(local) >= 4 and local in low:
        return "Password must not contain the email name"
    return None
