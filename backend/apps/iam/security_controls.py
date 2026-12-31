"""Rate limits and verified contact binding for IAM recovery."""
from django.conf import settings
from django.core.cache import cache
from django.core.signing import salted_hmac


def contact_digest(channel, value):
    normalized = (value or "").strip()
    if channel == "email":
        normalized = normalized.lower()
    return salted_hmac("nextcare.recovery." + channel, normalized, algorithm="sha256").hexdigest()


def source_allowed(request, purpose, limit):
    # REMOTE_ADDR must be set by the trusted deployment proxy.
    address = request.META.get("REMOTE_ADDR", "") if request else ""
    key = "iam:rate:" + purpose + ":" + salted_hmac("nextcare.rate", address).hexdigest()
    seconds = getattr(settings, "NEXTCARE_SECURITY_RATE_WINDOW_SECONDS", 900)
    try:
        if cache.add(key, 1, timeout=seconds):
            return True
        return cache.incr(key) <= limit
    except Exception:
        return False
