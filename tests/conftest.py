import pytest

from sosync import config, llm
from tests.fakes import FakeModel


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    """No network, no throttling, no quota counting, nothing written outside a temp folder."""
    monkeypatch.setattr(config, "REQUESTS_PER_MINUTE", 0)
    monkeypatch.setattr(config, "DAILY_CALL_CAP", 0)
    monkeypatch.setattr(config, "RUNTIME_DIR", tmp_path / "runtime")
    monkeypatch.setattr(config, "RUNS_DIR", tmp_path / "runtime" / "runs")
    monkeypatch.setattr(config, "EVAL_RESULTS_DIR", tmp_path / "eval")
    monkeypatch.setattr(config, "API_KEY", "test-key")
    # the control-room tests were written on the original message templates; the realistic wording has its own tests
    monkeypatch.setattr(config, "MESSAGES", "templates")
    monkeypatch.setattr(llm, "_unsupported", set())
    fake = FakeModel()
    llm.set_backend(fake)
    yield fake
    llm.set_backend(None)
