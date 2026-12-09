import re
from urllib.parse import unquote, urljoin, urlsplit

from django.middleware.csrf import get_token
from django.http import (
    Http404,
    HttpResponseBadRequest,
    HttpResponseNotAllowed,
    JsonResponse,
    QueryDict,
)
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import Resolver404, resolve
from django.utils.datastructures import MultiValueDict
from django.utils.html import json_script
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import ensure_csrf_cookie


APP_PATH = "/app/"
APP_ROUTE_HEADER = "X-KC-Target"
APP_METHOD_HEADER = "X-KC-Method"
APP_REDIRECT_HEADER = "X-KC-Navigation-Redirect"
APP_CSRF_HEADER = "X-KC-CSRFToken"


def _is_internal_page_target(value):
    if not value:
        return None

    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or not parsed.path.startswith("/"):
        return None

    path = unquote(parsed.path)
    if (
        path.rstrip("/") == APP_PATH.rstrip("/")
        or path.startswith(("/api/", "/static/", "/media/"))
        or path.startswith("//")
    ):
        return None

    return path, parsed.query


@ensure_csrf_cookie
def masked_app(request):
    if request.method == "GET":
        return render(
            request,
            "core/masked_app_shell.html",
            {
                "app_config": {
                    "route": None,
                    "csrf": get_token(request),
                    "loading_css": static("css/masked_navigation.css"),
                    "logo": static("images/KC.png"),
                },
            },
        )
    if request.method != "POST":
        return HttpResponseNotAllowed(["GET", "POST"])

    target = _is_internal_page_target(request.headers.get(APP_ROUTE_HEADER, ""))
    method = request.headers.get(APP_METHOD_HEADER, "GET").upper()
    if target is None or method not in {"GET", "POST"}:
        return HttpResponseBadRequest("Invalid in-app navigation target.")

    path, query_string = target
    try:
        match = resolve(path)
    except Resolver404 as exc:
        raise Http404("The requested page was not found.") from exc

    request._kc_masked_route = path + (f"?{query_string}" if query_string else "")
    request.path = path
    request.path_info = path
    request.META["PATH_INFO"] = path
    request.META["QUERY_STRING"] = query_string
    request.method = method
    request.META["REQUEST_METHOD"] = method
    request.GET = QueryDict(query_string, encoding=request.encoding)
    request.resolver_match = match

    if method == "GET":
        request._post = QueryDict("", encoding=request.encoding)
        request._files = MultiValueDict()

    response = match.func(request, *match.args, **match.kwargs)
    if hasattr(response, "render") and not getattr(response, "is_rendered", True):
        response.render()

    if response.status_code in {301, 302, 303, 307, 308} and response.has_header("Location"):
        location = urljoin(request.build_absolute_uri(), response["Location"])
        if not url_has_allowed_host_and_scheme(
            location,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return JsonResponse(
                {"external_redirect": location},
                headers={APP_REDIRECT_HEADER: "1"},
            )

        destination = urlsplit(location)
        redirect_method = (
            method if response.status_code in {307, 308} else "GET"
        )
        return JsonResponse(
            {
                "redirect": destination.path
                + (f"?{destination.query}" if destination.query else ""),
                "method": redirect_method,
            },
            headers={APP_REDIRECT_HEADER: "1"},
        )

    return response


class MaskedUrlMiddleware:
    EXCLUDED_PREFIXES = ("/api/", "/static/", "/media/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info
        if (
            path.rstrip("/") != APP_PATH.rstrip("/")
            and not path.startswith(self.EXCLUDED_PREFIXES)
        ):
            request._kc_masked_route = request.get_full_path()
            get_token(request)

        response = self.get_response(request)
        if path.rstrip("/") == APP_PATH.rstrip("/"):
            response[APP_CSRF_HEADER] = get_token(request)

        route = getattr(request, "_kc_masked_route", None)
        if (
            not route
            or response.streaming
            or not response.get("Content-Type", "").lower().startswith("text/html")
            or request.headers.get("X-Requested-With") == "XMLHttpRequest"
        ):
            return response

        route_payload = json_script(
            {
                "route": route,
                "csrf": get_token(request),
                "loading_css": static("css/masked_navigation.css"),
                "logo": static("images/KC.png"),
            },
            "kc-masked-url-config",
        )
        script_url = static("js/masked_navigation.js") + "?v=anchor-scroll-1"
        bootstrap = (
            route_payload
            + f'<script src="{script_url}" defer></script>'
        )
        content = response.content.decode(response.charset or "utf-8", errors="replace")
        if re.search(r"</body\s*>", content, flags=re.IGNORECASE):
            content = re.sub(
                r"</body\s*>",
                lambda _match: bootstrap + "</body>",
                content,
                count=1,
                flags=re.IGNORECASE,
            )
        else:
            content += bootstrap

        response.content = content
        if "Content-Length" in response:
            del response["Content-Length"]
        response["X-KC-Page-Route"] = route
        return response
