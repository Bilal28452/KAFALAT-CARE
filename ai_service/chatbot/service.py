import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from flask import current_app

from .knowledge import ROLE_KNOWLEDGE, system_instruction_for

ALLOWED_ROLES = frozenset(ROLE_KNOWLEDGE)
MAX_MESSAGE_LENGTH = 1000
MAX_HISTORY_MESSAGES = 6
MAX_HISTORY_ITEM_LENGTH = 1000
MODEL_NAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


def _urlopen_with_retry(request, timeout):
    """Retry one transient provider overload or network timeout."""
    for attempt in range(2):
        try:
            return urlopen(request, timeout=timeout)
        except HTTPError as error:
            if error.code != 503 or attempt:
                raise
            time.sleep(0.5)
        except URLError as error:
            if attempt or not isinstance(error.reason, TimeoutError):
                raise
            time.sleep(0.25)
        except TimeoutError:
            if attempt:
                raise
            time.sleep(0.25)


class ChatbotError(Exception):
    def __init__(self, code, message, status_code):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _validate_payload(payload):
    if not isinstance(payload, dict):
        raise ChatbotError("validation_error", "A JSON object is required", 400)

    role = payload.get("role")
    if not isinstance(role, str) or role not in ALLOWED_ROLES:
        raise ChatbotError("validation_error", "The portal role is invalid", 400)

    message = payload.get("message")
    if not isinstance(message, str) or not message.strip():
        raise ChatbotError("validation_error", "A non-empty message is required", 400)
    if len(message) > MAX_MESSAGE_LENGTH:
        raise ChatbotError("validation_error", "The message is too long", 400)

    history = payload.get("history", [])
    if not isinstance(history, list) or len(history) > MAX_HISTORY_MESSAGES:
        raise ChatbotError("validation_error", "Chat history is invalid", 400)

    validated_history = []
    for item in history:
        if not isinstance(item, dict):
            raise ChatbotError("validation_error", "Chat history is invalid", 400)
        history_role = item.get("role")
        content = item.get("content")
        if not isinstance(history_role, str) or history_role not in {"user", "assistant"}:
            raise ChatbotError("validation_error", "Chat history is invalid", 400)
        if not isinstance(content, str) or not content.strip() or len(content) > MAX_HISTORY_ITEM_LENGTH:
            raise ChatbotError("validation_error", "Chat history is invalid", 400)
        validated_history.append((history_role, content.strip()))

    return role, message.strip(), validated_history


def _call_gemini(role, message, history, api_key, model, system_instruction=None):
    contents = []
    for history_role, content in history:
        contents.append({
            "role": "model" if history_role == "assistant" else "user",
            "parts": [{"text": content}],
        })
    contents.append({"role": "user", "parts": [{"text": message}]})

    body = {
        "systemInstruction": {
            "parts": [{
                "text": system_instruction or system_instruction_for(role),
            }],
        },
        "contents": contents,
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 512,
        },
    }
    url = (
        f"{GEMINI_API_BASE}/{quote(model, safe='')}:generateContent?"
        f"{urlencode({'key': api_key})}"
    )
    request = Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with _urlopen_with_retry(request, timeout=15) as response:
            result = json.loads(response.read(1_000_000).decode("utf-8"))
    except HTTPError as error:
        if error.code == 429:
            raise ChatbotError(
                "rate_limited",
                "The assistant has reached its current usage limit. Please try again later.",
                429,
            ) from None
        current_app.logger.warning("Gemini request failed with HTTP status %s", error.code)
        raise ChatbotError(
            "provider_error",
            "The assistant could not answer right now. Please try again later.",
            502,
        ) from None
    except TimeoutError:
        current_app.logger.warning("Gemini request timed out")
        raise ChatbotError(
            "provider_unavailable",
            "The assistant is temporarily unavailable. Please try again later.",
            503,
        ) from None
    except URLError:
        current_app.logger.warning("Gemini request could not connect")
        raise ChatbotError(
            "provider_unavailable",
            "The assistant is temporarily unavailable. Please try again later.",
            503,
        ) from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        current_app.logger.warning("Gemini returned an invalid response")
        raise ChatbotError(
            "provider_error",
            "The assistant returned an invalid response. Please try again later.",
            502,
        ) from None

    candidates = result.get("candidates", []) if isinstance(result, dict) else []
    if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
        raise ChatbotError(
            "provider_error",
            "The assistant could not answer that message. Please try again.",
            502,
        )
    content = candidates[0].get("content", {})
    parts = content.get("parts", []) if isinstance(content, dict) else []
    if not isinstance(parts, list):
        parts = []
    reply = "".join(
        part.get("text", "")
        for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    ).strip()
    if not reply:
        raise ChatbotError(
            "provider_error",
            "The assistant could not answer that message. Please try again.",
            502,
        )
    return reply


def generate_reply(payload):
    role, message, history = _validate_payload(payload)
    api_key = current_app.config.get("GEMINI_API_KEY", "").strip()
    model = current_app.config.get("GEMINI_MODEL", "").strip()

    if not api_key or not model or not MODEL_NAME_PATTERN.fullmatch(model):
        raise ChatbotError(
            "service_misconfigured",
            "The chatbot provider is not configured.",
            503,
        )

    return _call_gemini(role, message, history, api_key, model)
