import pytest
from google.genai import errors as genai_errors

from src import resilience
from src.resilience import APIUnavailable, describe, error_code, retry_call


class Flaky:
    def __init__(self, *outcomes):
        self.outcomes, self.calls = list(outcomes), 0

    def __call__(self):
        self.calls += 1
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


def test_success_first_try_does_not_sleep_or_log(no_real_backoff_sleeps, capsys):
    assert retry_call(Flaky("ok"), "Svc") == "ok"
    assert no_real_backoff_sleeps == [] and capsys.readouterr().out == ""


def test_three_attempts_with_2s_then_4s_backoff(no_real_backoff_sleeps, capsys):
    fn = Flaky(TimeoutError("x"), RuntimeError("y"), "ok")
    assert retry_call(fn, "Svc") == "ok" and fn.calls == 3
    assert no_real_backoff_sleeps == [2, 4]
    out = capsys.readouterr().out
    assert "Svc call failed (attempt 1/3): TimeoutError - retrying in 2s" in out
    assert "attempt 2/3): RuntimeError - retrying in 4s" in out


def test_gives_up_after_three_attempts(no_real_backoff_sleeps, capsys):
    fn = Flaky(*[RuntimeError("x")] * 3)
    with pytest.raises(APIUnavailable) as ei:
        retry_call(fn, "Svc")
    assert fn.calls == 3 and no_real_backoff_sleeps == [2, 4]
    assert ei.value.service == "Svc" and "RuntimeError" in str(ei.value)
    assert "giving up" in capsys.readouterr().out


@pytest.mark.parametrize("code", [400, 401, 402, 403, 404])
def test_permanent_errors_are_not_retried(code, no_real_backoff_sleeps):
    e = genai_errors.ClientError(code, {"error": {"status": "X"}})
    fn = Flaky(e)
    with pytest.raises(APIUnavailable) as ei:
        retry_call(fn, "Svc")
    assert fn.calls == 1 and no_real_backoff_sleeps == [] and ei.value.code == code


@pytest.mark.parametrize("code", [408, 429, 500, 503])
def test_transient_codes_are_retried(code, no_real_backoff_sleeps):
    e = genai_errors.ServerError(code, {"error": {"status": "X"}})
    assert retry_call(Flaky(e, "ok"), "Svc") == "ok" and no_real_backoff_sleeps == [2]


def test_describe_and_error_code_never_expose_messages():
    e = genai_errors.ClientError(429, {"error": {"message": "SECRET prompt text", "status": "RESOURCE_EXHAUSTED"}})
    assert describe(e) == "ClientError 429 RESOURCE_EXHAUSTED" and error_code(e) == 429
    assert describe(ValueError("SECRET")) == "ValueError" and error_code(ValueError("x")) is None


def test_log_lines_contain_type_and_code_only(capsys):
    e = genai_errors.ClientError(429, {"error": {"message": "SECRET-BRIEF-TEXT", "status": "RESOURCE_EXHAUSTED"}})
    with pytest.raises(APIUnavailable):
        retry_call(Flaky(e, e, e), "Gemini")
    assert "SECRET-BRIEF-TEXT" not in capsys.readouterr().out


def test_sleep_is_patched_in_tests_but_real_by_default(monkeypatch):
    seen = []
    monkeypatch.setattr(resilience.time, "sleep", seen.append)
    monkeypatch.undo()  # conftest's patch is gone: the real _sleep must call time.sleep
    monkeypatch.setattr(resilience.time, "sleep", seen.append)
    resilience._sleep(1.5)
    assert seen == [1.5]
