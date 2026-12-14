"""Keep the test run hermetic.

vedit reads the repo's `.env`, so without this a developer's real API keys and provider choices
would leak into the tests, and a test that forgets to stub the network would call ElevenLabs,
OpenAI or fal.ai with them. Every test starts with no keys, no `.env`, and no real HTTP.
"""
import sys

import pytest
import requests

# Settings from .env.example. VEDIT_FFMPEG and VEDIT_FFPROBE are left alone on purpose: they
# point at the ffmpeg to test with.
ENV_KEYS = ("ELEVENLABS_API_KEY", "OPENAI_API_KEY", "FAL_KEY", "VEDIT_TRANSCRIBE_PROVIDER",
            "VEDIT_LOCAL_MODEL", "VEDIT_TTS_PROVIDER", "VEDIT_VOICE_ID", "VEDIT_TTS_MODEL",
            "VEDIT_AI_MODEL")


@pytest.fixture(autouse=True)
def hermetic(monkeypatch, request):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    for name, mod in list(sys.modules.items()):
        if (name == "vedit" or name.startswith("vedit.")) and hasattr(mod, "load_env"):
            monkeypatch.setattr(mod, "load_env", lambda: None)

    def no_network(self, method, url, *args, **kwargs):
        raise AssertionError(f"{request.node.nodeid} made a real {method} request to {url}. "
                             "Stub requests.get / requests.post with monkeypatch.")

    monkeypatch.setattr(requests.Session, "request", no_network)
