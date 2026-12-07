import re

from django.shortcuts import render


class GlobalErrorOverlayMiddleware:
    """Make HTML request errors appear through the shared site error dialog."""

    FORM_VALIDATION_MARKERS = (
        b'class="errorlist',
        b'class="invalid-feedback',
        b'aria-invalid="true"',
        b'please correct the errors below',
        b'please correct errors below',
    )

    ERROR_DETAILS = {
        400: ('Request could not be completed', 'Check the information and try again.'),
        401: ('Sign in required', 'Please sign in and try again.'),
        403: ('Access denied', 'You do not have permission to access this page.'),
        404: ('Page not found', 'The page you requested could not be found.'),
        405: ('Action not available', 'This action is not available for this page.'),
        429: ('Too many requests', 'Please wait a moment and try again.'),
        500: ('Something went wrong', 'An unexpected server error occurred. Please try again.'),
        502: ('Service unavailable', 'The service is temporarily unavailable. Please try again.'),
        503: ('Service unavailable', 'The service is temporarily unavailable. Please try again.'),
        504: ('Service timed out', 'The service took too long to respond. Please try again.'),
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.status_code < 400 or response.status_code >= 600:
            return response
        if response.streaming or not response.get('Content-Type', '').lower().startswith('text/html'):
            return response

        if response.status_code in {400, 422}:
            body = response.content.lower()
            if any(marker in body for marker in self.FORM_VALIDATION_MARKERS):
                return response

        title, message = self.ERROR_DETAILS.get(
            response.status_code,
            ('Request failed', 'The request could not be completed. Please try again.'),
        )

        # Preserve normal error pages (including their form values and field-level
        # feedback) and add the shared modal trigger when they use the site shell.
        content = response.content
        if b'id="kc-error-overlay"' in content:
            marker = (
                '<div data-kc-page-error data-error-title="{}" data-error-message="{}" hidden></div>'
            ).format(self._escape(title), self._escape(message))
            decoded = content.decode(response.charset or 'utf-8', errors='replace')
            if re.search(r'</body\s*>', decoded, flags=re.IGNORECASE):
                decoded = re.sub(r'</body\s*>', marker + '</body>', decoded, count=1, flags=re.IGNORECASE)
            else:
                decoded += marker
            response.content = decoded
            if 'Content-Length' in response:
                del response['Content-Length']
            response.headers['Cache-Control'] = 'no-store'
            return response

        # Plain-text forbidden pages and framework error pages are replaced by a
        # safe branded page. Internal exception details are never shown.
        error_response = render(
            request,
            'core/error_response.html',
            {'error_status': response.status_code, 'error_title': title, 'error_message': message},
            status=response.status_code,
        )
        for name, value in response.headers.items():
            if name.lower() not in {'content-type', 'content-length', 'content-encoding'}:
                error_response[name] = value
        for cookie in response.cookies.values():
            error_response.cookies[cookie.key] = cookie
        error_response['Cache-Control'] = 'no-store'
        return error_response

    @staticmethod
    def _escape(value):
        return (value.replace('&', '&amp;').replace('"', '&quot;')
                .replace('<', '&lt;').replace('>', '&gt;'))
