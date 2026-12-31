# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

from unittest.mock import Mock, patch

import pytest
import requests

from app.services.llm_service import LLMUnavailable, OllamaPlanner


def test_ollama_planner_uses_configured_model_and_json_output():
    response = Mock()
    response.json.return_value = {"response": '{"objective":"Review account","customer_identifier":"C1001"}'}
    planner = OllamaPlanner(base_url="http://ollama.local", model="qwen2.5:0.5b", timeout_seconds=0.2, enabled=True)

    with patch("app.services.llm_service.requests.post", return_value=response) as post:
        result = planner.propose_plan("Investigate customer C1001.")

    assert result["customer_identifier"] == "C1001"
    request = post.call_args
    assert request.args[0] == "http://ollama.local/api/generate"
    assert request.kwargs["json"]["model"] == "qwen2.5:0.5b"
    assert request.kwargs["json"]["format"] == "json"
    assert request.kwargs["timeout"] == 0.2


@pytest.mark.parametrize("failure", [requests.Timeout(), requests.ConnectionError()])
def test_ollama_transport_failure_is_reported_as_unavailable(failure):
    planner = OllamaPlanner(enabled=True)
    with patch("app.services.llm_service.requests.post", side_effect=failure):
        with pytest.raises(LLMUnavailable):
            planner.propose_plan("Investigate customer C1001.")


def test_ollama_invalid_output_is_reported_as_unavailable():
    response = Mock()
    response.json.return_value = {"response": "not-json"}
    planner = OllamaPlanner(enabled=True)
    with patch("app.services.llm_service.requests.post", return_value=response):
        with pytest.raises(LLMUnavailable):
            planner.propose_plan("Investigate customer C1001.")
