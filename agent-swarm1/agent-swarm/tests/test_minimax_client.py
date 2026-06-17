from core.minimax_client import MinMaxClient, extract_text_content


def test_minimax_client_reads_claude_code_env(monkeypatch):
    monkeypatch.setenv("MINIMAX_API_KEY", "minimax-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anthropic-token")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "auth-token")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://example.test/anthropic")
    monkeypatch.setenv("ANTHROPIC_SMALL_FAST_MODEL", "fast-model")
    monkeypatch.setenv("API_TIMEOUT_MS", "3000000")

    client = MinMaxClient()

    assert client.api_key == "minimax-token"
    assert client.base_url == "https://example.test/anthropic"
    assert client.model == "fast-model"
    assert client.timeout == 3000


def test_minimax_client_falls_back_to_anthropic_auth_token(monkeypatch):
    monkeypatch.delenv("MINIMAX_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "auth-token")

    client = MinMaxClient()

    assert client.api_key == "auth-token"


def test_minimax_client_builds_coding_plan_headers():
    client = MinMaxClient(
        api_key="test-token",
        base_url="https://example.test/anthropic",
        model="MiniMax-M2.7-highspeed",
    )
    headers = client._build_headers()

    assert headers["Authorization"] == "Bearer test-token"
    assert headers["x-api-key"] == "test-token"
    assert headers["anthropic-version"] == "2023-06-01"
    assert headers["User-Agent"].startswith("claude-cli/")


def test_extract_text_content_skips_thinking_blocks():
    result = {
        "content": [
            {"thinking": "internal notes", "signature": "sig"},
            {"type": "text", "text": "hello"},
            {"type": "text", "text": " world"},
        ]
    }

    assert extract_text_content(result) == "hello world"


def test_extract_text_content_supports_openai_choices():
    result = {"choices": [{"message": {"content": "ok"}}]}

    assert extract_text_content(result) == "ok"
