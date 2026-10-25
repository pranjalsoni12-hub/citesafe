"""LLM client helpers. Groq (OpenAI-compatible) when GROQ_API_KEY is set, otherwise Gemini.

Both are used through the same seam: `client.models.generate_content(model=, contents=, config=)`
returning an object with `.text`. Callers never see which provider answered.
"""
import json
import os
import threading
import time
from typing import Any, List, Optional

from src import config, resilience, telemetry, tracing
from src.resilience import is_json_validate_failed

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
# llama-3.3-70b-versatile / llama-3.1-8b-instant were NOT offered to this Groq account (404), so the default
# is a model its /models list does return. Override with GROQ_MODEL. (Measured: every chat model on the free
# tier allows ~8,000 tokens/minute, so the model choice does not change throughput; see _TokenWindow.)
DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"
LLM_TIMEOUT_S = 60


def get_groq_key() -> Optional[str]:
    """GROQ_API_KEY from st.secrets, then the environment; None if unset."""
    return config.secret("GROQ_API_KEY")


class _TokenWindow:
    """Rolling 60-second token budget so Groq's per-minute limit is planned for, not hit.

    Reserves an estimate before each call, replaces it with the real usage afterwards, and waits for the
    oldest usage to age out when the next call would exceed the limit (GROQ_TPM, default 7000 of 8000).
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._events = []  # [monotonic time, tokens]

    def reset(self) -> None:
        with self._lock:
            self._events = []

    @staticmethod
    def limit() -> int:
        """Tokens per minute: GROQ_TPM; 0 = no per-minute window (a paid tier); unset or invalid = the free tier's 7000."""
        try:
            value = int(os.environ.get("GROQ_TPM", ""))
        except ValueError:
            return 7000
        return 0 if value <= 0 else max(1000, value)

    def reserve(self, estimate: int) -> list:
        if self.limit() == 0:
            return [time.monotonic(), estimate]   # unlimited: nothing to plan for, nothing to remember
        for _ in range(5):  # bounded, so a stubbed sleep can never spin forever
            with self._lock:
                now = time.monotonic()
                self._events = [e for e in self._events if now - e[0] < 60]
                used = sum(e[1] for e in self._events)
                if not self._events or used + estimate <= self.limit():
                    event = [now, estimate]
                    self._events.append(event)
                    return event
                wait = self._events[0][0] + 60 - now + 0.2
            resilience._sleep(max(wait, 0.2))
        event = [time.monotonic(), estimate]
        with self._lock:
            self._events.append(event)
        return event


_WINDOW = _TokenWindow()


class _DayBudget:
    """Our own rolling 24-hour token budget (GROQ_DAILY_TOKEN_LIMIT; unset, empty or 0 = unlimited, and the provider's own 429 'tokens per
    day' stays the only stop). When the next call's estimate would pass it, the provider is held under the same daily cap a TPD 429 sets
    (`resilience.set_daily_limit`, until the oldest counted usage ages out) and the call is refused before any request is sent. Per process:
    a restart starts a fresh count, so the provider's 429 remains the backstop."""
    DAY_S = 24 * 3600

    def __init__(self):
        self._lock = threading.Lock()
        self._events = []  # [epoch time, tokens]

    def reset(self) -> None:
        with self._lock:
            self._events = []

    @staticmethod
    def limit() -> int:
        try:
            return max(0, int(os.environ.get("GROQ_DAILY_TOKEN_LIMIT", "").strip() or 0))
        except ValueError:
            return 0

    def reserve(self, estimate: int, service: str) -> list:
        limit = self.limit()
        if limit == 0:
            return [time.time(), estimate]
        with self._lock:
            now = time.time()
            self._events = [e for e in self._events if now - e[0] < self.DAY_S]
            used = sum(e[1] for e in self._events)
            if self._events and used + estimate > limit:
                until = self._events[0][0] + self.DAY_S
                resilience.set_daily_limit(service, until)
                raise resilience.APIUnavailable(service, f"daily token budget ({limit}) reached", 429, daily_limit=True)
            event = [now, estimate]
            self._events.append(event)
            return event


_DAY = _DayBudget()


class _Text:
    def __init__(self, text: str, usage: Optional[dict] = None):
        self.text = text
        self.usage = usage or {}   # prompt / completion token counts the provider reported (the DSPy engine reports them on)


class _Models:
    def __init__(self, owner: "OpenAICompatClient"):
        self._owner = owner

    def generate_content(self, *, model: str, contents: str, config: Optional[dict] = None) -> _Text:
        return self._owner.complete(model, contents, config or {})


_AI_FIELDS = (("prompt_tokens", "$ai_input_tokens"), ("completion_tokens", "$ai_output_tokens"), ("total_tokens", "$ai_total_tokens"))


def _report_usage(model: str, resp: Any) -> None:
    """One `$ai_generation` event (PostHog LLM analytics) per successful call: the provider, the model and the token counts the provider
    reported (an absent count is omitted). Never the prompt, the reply or who asked. Never raises."""
    if not telemetry.configured():
        print("[Telemetry] Skipped (no key)", flush=True)
        return
    usage = getattr(resp, "usage", None)
    props: dict = {"$ai_provider": "groq", "$ai_model": model}
    for src_name, name in _AI_FIELDS:
        value = getattr(usage, src_name, None)
        if isinstance(value, int):
            props[name] = value
    if telemetry.capture("$ai_generation", props):
        print(f"[Telemetry] Sent $ai_generation ({props.get('$ai_total_tokens', 'unknown')} tokens)", flush=True)


def _usage_details(resp: Any) -> dict:
    """Langfuse usage for a generation: the token counts the provider reported (an absent count is left out, never guessed)."""
    usage = getattr(resp, "usage", None)
    out = {}
    for src_name, name in (("prompt_tokens", "input"), ("completion_tokens", "output"), ("total_tokens", "total")):
        value = getattr(usage, src_name, None)
        if isinstance(value, int):
            out[name] = value
    return out


class OpenAICompatClient:
    """Adapter giving an OpenAI-compatible endpoint (Groq) the Gemini-shaped `.models.generate_content`."""

    def __init__(self, api_key: str, base_url: str = GROQ_BASE_URL, openai_client: Any = None):
        if openai_client is None:
            from openai import OpenAI
            # max_retries=0: src.resilience.retry_call owns retries, backoff and Retry-After.
            openai_client = OpenAI(api_key=api_key, base_url=base_url, max_retries=0, timeout=LLM_TIMEOUT_S)
        self._oa = openai_client
        self._json_failures: dict = {}   # prompt hash -> consecutive json_validate_failed count (varies the retry)
        self.models = _Models(self)

    def complete(self, model: str, prompt: str, config: dict, messages: Optional[List[dict]] = None) -> _Text:
        """One JSON completion. `messages` (a list of {role, content}; the offline DSPy engine, src/dspy_programs.py) replaces the single user
        prompt; the daily cap, the per-minute window, tracing and usage reporting are the same either way."""
        schema = config.get("schema") or {}
        as_list = bool(config.get("as_list"))
        body = messages if messages is not None else [{"role": "user", "content": prompt}]
        key = hash(prompt) if messages is None else hash(json.dumps(messages, sort_keys=True))
        failures = self._json_failures.get(key, 0)
        instruction = ("Respond with ONE JSON object and nothing else"
                       + ("." if messages is not None and not schema and not as_list else
                          (' of the form {"items": [ ... ]}, where each item matches this JSON schema: '
                           if as_list else ", matching this JSON schema: ") + json.dumps(schema))
                       + ' Never output unescaped double quotes inside string fields; escape them with a backslash (\\") or use single quotes.'
                       + (" Your previous reply was not valid JSON: keep every string short and escape or avoid inner quotes." if failures else ""))
        extra = {}
        if model.startswith("openai/gpt-oss"):  # reasoning tokens count toward the per-minute limit
            extra["reasoning_effort"] = os.environ.get("GROQ_REASONING_EFFORT", "").strip() or "low"
        max_tokens = max(800, int(os.environ.get("GROQ_MAX_TOKENS", "").strip() or 1500))  # headroom: no cut-off JSON
        estimate = int((len(instruction) + sum(len(str(m.get("content") or "")) for m in body)) / 3.2) + min(max_tokens, 900)
        day = _DAY.reserve(estimate, provider_name(self))
        event = _WINDOW.reserve(estimate)
        if failures:   # a deterministic call would fail identically: vary the retry (a little temperature, no fixed seed)
            extra["temperature"] = min(0.4, 0.15 * failures)
        else:
            extra["seed"] = 0  # best-effort repeatability on the provider side
        temperature = extra.pop("temperature", config.get("temperature", 0.0))
        params = {"temperature": temperature, "max_tokens": max_tokens, **({"reasoning_effort": extra["reasoning_effort"]} if "reasoning_effort" in extra else {})}
        try:
            # one Langfuse generation per ATTEMPT (retries show up): model, parameters and token usage; never the prompt or the reply
            with tracing.observation("generate-completion", as_type="generation", model=model, model_parameters=params,
                                     metadata={"provider": "groq"}) as gen:
                resp = self._oa.chat.completions.create(
                    model=model,
                    temperature=temperature,
                    response_format={"type": "json_object"},
                    messages=[{"role": "system", "content": instruction}, *body],
                    max_tokens=max_tokens,
                    **extra,
                )
                gen.update(usage_details=_usage_details(resp))
        except Exception as e:
            if is_json_validate_failed(e):
                self._json_failures[key] = failures + 1
                if len(self._json_failures) > 200:
                    self._json_failures.clear()
            raise
        self._json_failures.pop(key, None)
        used = getattr(getattr(resp, "usage", None), "total_tokens", None)
        if isinstance(used, int):
            event[1] = day[1] = used  # the real usage replaces the estimate
        _report_usage(model, resp)
        text = resp.choices[0].message.content or ""
        counts = {k: getattr(getattr(resp, "usage", None), k, None) for k in ("prompt_tokens", "completion_tokens")}
        counts = {k: v for k, v in counts.items() if isinstance(v, int)}
        if as_list:  # callers parse a bare JSON list
            items = json.loads(text)["items"]
            return _Text(json.dumps(items), counts)
        return _Text(text, counts)


def get_client():
    """A Groq client if GROQ_API_KEY is set (Gemini is then never called), else a Gemini client,
    else None when no key is configured."""
    groq_key = get_groq_key()
    if groq_key:
        return OpenAICompatClient(groq_key)
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        return None
    from google import genai
    return genai.Client(api_key=key)


def provider_name(client) -> str:
    if client is None:
        return "none"
    return "Groq" if isinstance(client, OpenAICompatClient) else "Gemini"


def model_name(override: Optional[str] = None, client=None) -> str:
    if override:
        return override
    if isinstance(client, OpenAICompatClient):
        return config.secret("GROQ_MODEL") or DEFAULT_GROQ_MODEL
    return os.environ.get("GEMINI_MODEL", "gemini-flash-latest")


def json_config(client, schema_model, *, as_list: bool = False):
    """Temperature-0 JSON-output config for the client's provider.

    `schema_model` is a pydantic model class. Gemini gets a native response schema; the
    OpenAI-compatible adapter gets a plain dict (schema is put in the prompt).
    """
    if isinstance(client, OpenAICompatClient):
        return {"temperature": 0.0, "schema": schema_model.model_json_schema(), "as_list": as_list}
    from google.genai import types as gtypes
    return gtypes.GenerateContentConfig(
        temperature=0.0, response_mime_type="application/json",
        response_schema=list[schema_model] if as_list else schema_model)
