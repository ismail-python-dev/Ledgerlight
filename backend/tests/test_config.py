from app.config import get_settings


def test_settings_reads_env(monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_MB", "5")
    monkeypatch.setenv("LLM_MODE", "replay")
    monkeypatch.setenv("API_KEY", "k")
    get_settings.cache_clear()
    s = get_settings()
    assert s.max_upload_mb == 5
    assert s.llm_mode == "replay"
    assert s.api_key.get_secret_value() == "k"
    get_settings.cache_clear()
