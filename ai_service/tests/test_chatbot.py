import json
import re

import pytest

from ai_service.app import create_app
from ai_service.chatbot.knowledge import ROLE_KNOWLEDGE, system_instruction_for
from ai_service.chatbot.service import ChatbotError, _call_gemini


def test_chat_route_requires_internal_api_key():
    app = create_app({"TESTING": True, "AI_SERVICE_API_KEY": "bridge-secret"})
    response = app.test_client().post(
        "/chat",
        json={"role": "sponsor", "message": "Where is my dashboard?"},
    )
    assert response.status_code == 401


def test_chat_route_returns_generated_reply_without_calling_provider(monkeypatch):
    app = create_app({"TESTING": True, "AI_SERVICE_API_KEY": "bridge-secret"})
    monkeypatch.setattr(
        "ai_service.chatbot.routes.generate_reply",
        lambda payload: "Apne sponsor dashboard ko kholen.",
    )
    response = app.test_client().post(
        "/chat",
        json={"role": "sponsor", "message": "Dashboard kahan hai?"},
        headers={"X-API-Key": "bridge-secret"},
    )
    assert response.status_code == 200
    assert response.get_json() == {"reply": "Apne sponsor dashboard ko kholen."}


@pytest.mark.parametrize("role", ["administrator", ["admin"], "unknown"])
def test_chat_route_rejects_invalid_roles(role):
    app = create_app({"TESTING": True, "AI_SERVICE_API_KEY": "bridge-secret"})
    response = app.test_client().post(
        "/chat",
        json={"role": role, "message": "Tell me about the dashboard"},
        headers={"X-API-Key": "bridge-secret"},
    )
    assert response.status_code == 400


def test_missing_gemini_key_fails_closed():
    app = create_app({
        "TESTING": True,
        "AI_SERVICE_API_KEY": "bridge-secret",
        "GEMINI_API_KEY": "",
        "GEMINI_MODEL": "gemini-2.5-flash-lite",
    })
    response = app.test_client().post(
        "/chat",
        json={"role": "sponsor", "message": "Where is my dashboard?"},
        headers={"X-API-Key": "bridge-secret"},
    )
    assert response.status_code == 503
    assert response.get_json()["error"] == "service_misconfigured"


def test_role_instruction_only_contains_matching_role_knowledge():
    sponsor_instruction = system_instruction_for("sponsor")
    assert "My Sponsorships" in sponsor_instruction
    assert "Users" not in sponsor_instruction


@pytest.mark.parametrize("role", ROLE_KNOWLEDGE)
def test_role_instruction_uses_human_navigation_without_raw_routes(role):
    instruction = system_instruction_for(role)
    assert re.search(r"/[A-Za-z0-9_-]+/", instruction) is None
    assert "Never output raw URLs, route paths, route names, or code" in instruction


def test_sponsor_help_explains_messages_with_portal_labels():
    instruction = system_instruction_for("sponsor")
    assert "Care Team Messages" in instruction
    assert "open the relevant conversation" in instruction
    assert "/accounts/sponsor/messages/" not in instruction


def test_role_instruction_allows_general_questions_and_keeps_portal_scope():
    instruction = system_instruction_for("public")
    assert "Answer general knowledge questions too" in instruction
    assert "KafalatCare-specific questions, use the role-scoped knowledge" in instruction
    assert "general role capability overview" in instruction


def test_child_instruction_supports_student_learning_without_claiming_private_records():
    instruction = system_instruction_for("child")
    assert "act as a patient, encouraging tutor" in instruction
    assert "show the steps" in instruction
    assert "Do not redirect subject or general-knowledge questions to an administrator" in instruction
    assert "never invent records" in instruction


def test_student_tutor_guidance_is_not_added_to_other_roles():
    for role in ROLE_KNOWLEDGE:
        if role != "child":
            assert "act as a patient, encouraging tutor" not in system_instruction_for(role)


def test_gemini_request_is_built_and_parsed_without_network(monkeypatch):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, _type, _value, _traceback):
            return False

        def read(self, _limit):
            return (
                b'{"candidates":[{"content":{"parts":[{"text":"Apna dashboard kholen."}]}}]}'
            )

    def fake_urlopen(request, timeout):
        assert request.get_method() == "POST"
        assert timeout == 15
        body = json.loads(request.data.decode("utf-8"))
        assert "Current portal role: sponsor" in body["systemInstruction"]["parts"][0]["text"]
        assert body["contents"][-1]["parts"][0]["text"] == "Dashboard kahan hai?"
        return FakeResponse()

    monkeypatch.setattr("ai_service.chatbot.service.urlopen", fake_urlopen)
    reply = _call_gemini(
        "sponsor",
        "Dashboard kahan hai?",
        [],
        "test-provider-key",
        "gemini-2.5-flash-lite",
    )
    assert reply == "Apna dashboard kholen."


def test_gemini_rate_limit_is_returned_as_a_sanitized_error(monkeypatch):
    from urllib.error import HTTPError

    def rate_limited(request, timeout):
        raise HTTPError(request.full_url, 429, "limited", {}, None)

    monkeypatch.setattr("ai_service.chatbot.service.urlopen", rate_limited)
    with pytest.raises(ChatbotError) as error:
        _call_gemini(
            "public",
            "How do I log in?",
            [],
            "test-provider-key",
            "gemini-2.5-flash-lite",
        )
    assert error.value.code == "rate_limited"
    assert "test-provider-key" not in error.value.message
