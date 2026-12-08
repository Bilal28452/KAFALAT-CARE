from allauth.core import ratelimit


LOGIN_FAILURE_ACTION = "login_failed"


def _login_failure_key(request):
    email = request.POST.get("email", "")
    return email.strip().casefold()[:320] or None


def login_failure_is_limited(request):
    key = _login_failure_key(request)
    return bool(key) and not ratelimit.consume(
        request,
        action=LOGIN_FAILURE_ACTION,
        key=key,
        dry_run=True,
    )


def record_login_failure(request):
    key = _login_failure_key(request)
    return bool(key) and not ratelimit.consume(
        request,
        action=LOGIN_FAILURE_ACTION,
        key=key,
    )


def clear_login_failures(request):
    key = _login_failure_key(request)
    if key:
        ratelimit.clear(request, action=LOGIN_FAILURE_ACTION, key=key)


def login_rate_limited_response(request):
    return ratelimit.respond_429(request)
