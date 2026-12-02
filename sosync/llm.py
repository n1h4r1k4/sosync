"""One small client for any OpenAI-compatible chat API (Google Gemini's free tier by default, or local Ollama).

Why plain HTTP instead of a vendor SDK: the same code works with Gemini, Ollama, Groq, OpenRouter and
others, and every request, retry and error is visible in this one file.

SOSync is meant to cost nothing, and free tiers are strict, so this module also:
- refuses to go past a daily call cap (SOSYNC_DAILY_CAP), so a run can never eat more than the free quota;
- spaces requests out to stay under the per-minute limit, and waits and retries when told to slow down;
- tells the user plainly when the daily free quota is used up (retrying would not help);
- drops optional features a provider rejects (reasoning_effort, forced tool use, JSON schemas) and
  remembers that, instead of failing.
"""
import json
import re
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, ValidationError

from . import config


class LLMError(RuntimeError):
    """A friendly, user-facing error from the model API."""


class APIStatusError(Exception):
    """An HTTP error from the API (raised by backends, handled here)."""

    def __init__(self, status: int, text: str, retry_after: float | None = None):
        super().__init__(f"{status}: {text[:300]}")
        self.status, self.text, self.retry_after = status, text, retry_after


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict | None  # None when the model sent arguments that are not a JSON object
    raw_arguments: str


@dataclass
class Reply:
    text: str
    tool_calls: list[ToolCall]
    finish: str  # stop | tool_calls | length | content_filter
    message: dict  # the assistant message to append to the conversation, as the API sent it
    reasoning: str  # the model's reasoning text, when the provider returns it
    usage: dict


# --- backends ----------------------------------------------------------------------------

class _Throttle:
    """Spaces requests evenly so a free tier's requests-per-minute limit is not hit."""

    def __init__(self):
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        rpm = config.REQUESTS_PER_MINUTE
        if rpm <= 0:
            return
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + 60.0 / rpm
        time.sleep(max(0.0, start - now))


def _retry_after(response: httpx.Response) -> float | None:
    if (h := response.headers.get("retry-after")):
        try:
            return float(h)
        except ValueError:
            pass
    if (m := re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', response.text)):  # Gemini puts it in the body
        return float(m.group(1))
    return None


class HttpBackend:
    def __init__(self):
        self._http = httpx.Client(timeout=config.REQUEST_TIMEOUT)
        self._throttle = _Throttle()

    def chat(self, payload: dict) -> dict:
        self._throttle.wait()
        headers = {"Authorization": f"Bearer {config.API_KEY}"} if config.API_KEY else {}
        r = self._http.post(config.BASE_URL.rstrip("/") + "/chat/completions", json=payload, headers=headers)
        if r.status_code >= 400:
            raise APIStatusError(r.status_code, r.text, _retry_after(r))
        return r.json()


_backend = None
_backend_lock = threading.Lock()


def backend():
    global _backend
    with _backend_lock:
        if _backend is None:
            _backend = HttpBackend()
        return _backend


def set_backend(b) -> None:
    """Tests inject a fake backend here, so the whole system runs without a key or network."""
    global _backend
    _backend = b


# --- usage counter (free tiers have a daily request limit) -------------------------------

_count_lock = threading.Lock()


def _quota_day() -> str:
    return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()  # Gemini resets at midnight Pacific


def _usage_file():
    return config.RUNTIME_DIR / "api_usage.json"


def calls_today() -> int:
    try:
        data = json.loads(_usage_file().read_text())
    except (OSError, ValueError):
        return 0
    return data.get("calls", 0) if data.get("day") == _quota_day() else 0


def _count_call() -> None:
    with _count_lock:
        n = calls_today() + 1
        try:
            config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
            _usage_file().write_text(json.dumps({"day": _quota_day(), "calls": n}))
        except OSError:
            pass


# --- sending, retries and graceful downgrades --------------------------------------------

_unsupported: set[str] = set()  # optional features this provider rejected; not sent again
# (feature, words in a 400 error that mean the provider rejected it)
DOWNGRADES = (("reasoning_effort", r"reasoning|thinking"),
              ("tool_choice_required", r"tool_choice|tool_config|function_calling"),
              ("json_schema", r"schema"),
              ("json_object", r"response_format|response_mime|json"))


def _downgrade(payload: dict, name: str) -> bool:
    """Remove one optional feature from the payload. Returns False if it wasn't there."""
    fmt = (payload.get("response_format") or {}).get("type")
    if name == "reasoning_effort" and "reasoning_effort" in payload:
        del payload["reasoning_effort"]
    elif name == "tool_choice_required" and payload.get("tool_choice") == "required":
        payload["tool_choice"] = "auto"
    elif name == "json_schema" and fmt == "json_schema":
        payload["response_format"] = {"type": "json_object"}
    elif name == "json_object" and fmt == "json_object":
        del payload["response_format"]
    else:
        return False
    return True


def _is_daily_quota(text: str) -> bool:
    return bool(re.search(r"per ?day|daily|PerDay|RPD", text, re.IGNORECASE))


def _error_text(e: APIStatusError) -> str:
    try:
        data = json.loads(e.text)
        data = data[0] if isinstance(data, list) and data else data  # Gemini sometimes wraps errors in a list
        return str((data.get("error") or {}).get("message") or e.text)[:400]
    except (ValueError, AttributeError, TypeError):
        return e.text[:400]


def _friendly(e: APIStatusError, model: str) -> LLMError:
    msg = _error_text(e)
    if e.status == 429:
        if _is_daily_quota(e.text):
            return LLMError(f"The free daily quota for {model} is used up. It resets at midnight Pacific time "
                            "(1:30 pm IST). You can also switch to another model in .env.")
        return LLMError("The API is still rate limiting after several retries. Wait a minute and try again.")
    if e.status in (401, 403):
        return LLMError(f"The API key was rejected ({msg}). Check the key in your .env file.")
    if e.status == 404:
        return LLMError(f"Model '{model}' was not found ({msg}). Check SOSYNC_READ_MODEL / SOSYNC_AGENT_MODEL in .env.")
    return LLMError(f"API error {e.status}: {msg}")


def _send(payload: dict) -> dict:
    payload = dict(payload)
    if config.DAILY_CALL_CAP and calls_today() >= config.DAILY_CALL_CAP:
        raise LLMError(f"SOSync's daily cap of {config.DAILY_CALL_CAP} AI calls is reached (set by SOSYNC_DAILY_CAP, "
                       "to stay inside the free tier). The control room continues in no-AI mode.")
    for name in _unsupported:
        _downgrade(payload, name)
    attempt = 0
    while True:
        try:
            data = backend().chat(payload)
            _count_call()
            return data
        except APIStatusError as e:
            if e.status == 400:
                options = [n for n, words in DOWNGRADES if re.search(words, e.text, re.IGNORECASE)]
                name = next((n for n in options if _downgrade(payload, n)), None)
                if name is None:
                    raise _friendly(e, payload.get("model", "")) from e
                _unsupported.add(name)
                continue
            retryable = (e.status == 429 and not _is_daily_quota(e.text)) or e.status in (500, 502, 503, 504)
            if not retryable or attempt >= config.MAX_RETRIES:
                raise _friendly(e, payload.get("model", "")) from e
            attempt += 1
            time.sleep(min(90.0, e.retry_after if e.retry_after is not None else 8.0 * attempt))
        except httpx.TransportError as e:
            if attempt >= config.MAX_RETRIES:
                raise LLMError(f"Could not reach {config.BASE_URL}. Check your internet connection "
                               "(or that Ollama is running, if you use it).") from e
            attempt += 1
            time.sleep(3.0 * attempt)


def _usage(data: dict, model: str) -> dict:
    u = data.get("usage") or {}
    details = u.get("prompt_tokens_details") or {}
    return {"input_tokens": u.get("prompt_tokens") or 0, "output_tokens": u.get("completion_tokens") or 0,
            "cache_read": details.get("cached_tokens") or 0, "cache_write": 0, "cost_usd": 0.0,
            "requests": 1, "model": model}


def add_usage(total: dict, u: dict) -> None:
    for k in ("input_tokens", "output_tokens", "cache_read", "cache_write", "cost_usd", "requests"):
        total[k] = total.get(k, 0) + u.get(k, 0)


def _text_of(content) -> str:
    if isinstance(content, list):  # some providers send content as a list of parts
        return "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content or ""


_THOUGHT = re.compile(r"<thought>(.*?)</thought>", re.S)


def _reply(data: dict, model: str) -> Reply:
    choice = (data.get("choices") or [{}])[0]
    msg = dict(choice.get("message") or {})
    calls = []
    for tc in msg.get("tool_calls") or []:
        if not tc.get("id"):
            tc["id"] = f"call_{uuid.uuid4().hex[:12]}"  # tool results must point at an id
        fn = tc.get("function") or {}
        raw = fn.get("arguments")
        try:
            args = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            args = None
        raw_text = raw if isinstance(raw, str) else json.dumps(raw)
        calls.append(ToolCall(tc["id"], fn.get("name", ""), args if isinstance(args, dict) else None, raw_text or ""))
    text = _text_of(msg.get("content"))
    reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ""
    if (thoughts := _THOUGHT.findall(text)):
        reasoning = (reasoning + "\n" + "\n".join(thoughts)).strip()
        text = _THOUGHT.sub("", text)
    # Send back what the API sent (Gemini needs its thought signatures), minus fields some providers reject.
    history = {k: v for k, v in msg.items()
               if v is not None and k not in ("reasoning", "reasoning_content", "reasoning_details", "refusal",
                                               "annotations", "audio")}
    history["role"] = "assistant"
    if not calls:
        history["content"] = _text_of(msg.get("content"))
    elif not _text_of(history.get("content")):
        history.pop("content", None)  # an empty text part next to tool calls is rejected by some providers
    finish = choice.get("finish_reason") or "stop"
    if calls and finish == "stop":
        finish = "tool_calls"  # some providers say "stop" even when they called tools
    return Reply(text=text.strip(), tool_calls=calls, finish=finish, message=history, reasoning=reasoning.strip(),
                 usage=_usage(data, model))


# --- the two calls the app makes ---------------------------------------------------------

def chat(model: str, messages: list[dict], tools: list[dict], effort: str = "", require_tool: bool = True) -> Reply:
    """One step of a tool-using conversation."""
    payload = {"model": model, "messages": messages, "tools": tools, "max_tokens": config.MAX_TOKENS,
               "tool_choice": "required" if require_tool else "auto"}
    if effort:
        payload["reasoning_effort"] = effort
    return _reply(_send(payload), model)


def _json_from(text: str):
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except ValueError:
        start = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
        if start < 0:
            raise
        return json.loads(text[start:text.rfind("}" if text[start] == "{" else "]") + 1])


def structured(model: str, system: str, user: str, schema: type[BaseModel], effort: str = "") -> tuple[BaseModel, dict]:
    """Ask for JSON that matches a Pydantic model. Validated here; one retry if the answer is malformed."""
    json_schema = portable_schema(schema.model_json_schema(), strict=True)
    messages = [{"role": "system", "content": f"{system}\n\nReply with JSON only, matching this JSON schema:\n"
                                              f"{json.dumps(json_schema)}"},
                {"role": "user", "content": user}]
    total: dict = {"model": model}
    for attempt in range(2):
        payload = {"model": model, "messages": messages, "max_tokens": config.MAX_TOKENS,
                   "response_format": {"type": "json_schema",
                                       "json_schema": {"name": schema.__name__, "schema": json_schema, "strict": True}}}
        if effort:
            payload["reasoning_effort"] = effort
        data = _send(payload)
        reply = _reply(data, model)
        add_usage(total, reply.usage)
        if reply.finish == "content_filter":
            raise LLMError("The model declined to answer this request.")
        try:
            value = _json_from(reply.text)
            list_fields = [n for n, f in schema.model_fields.items() if getattr(f.annotation, "__origin__", None) is list]
            if isinstance(value, list) and len(schema.model_fields) == 1 and list_fields:
                value = {list_fields[0]: value}  # the model returned the bare list
            return schema.model_validate(value), total
        except (ValueError, ValidationError) as e:
            if attempt == 1:
                raise LLMError(f"The model's answer was not valid JSON for {schema.__name__}: {str(e)[:200]}") from e
            messages = messages + [{"role": "assistant", "content": reply.text},
                                   {"role": "user", "content": f"That was not valid JSON for the schema ({str(e)[:300]}). "
                                                               "Reply again with the corrected JSON only."}]
    raise AssertionError("unreachable")


# --- JSON schemas every provider accepts -------------------------------------------------

def portable_schema(schema: dict, strict: bool = False, defs: dict | None = None) -> dict:
    """Reduce a Pydantic JSON schema to the subset all providers accept (inline $refs, no titles or defaults).

    Inputs are still validated strictly by Pydantic when a tool runs, so nothing is lost by simplifying.
    """
    defs = schema.get("$defs", {}) if defs is None else defs
    if "$ref" in schema:
        return portable_schema(defs[schema["$ref"].split("/")[-1]], strict, defs)
    if "anyOf" in schema:  # Optional[X] -> X
        options = [s for s in schema["anyOf"] if s.get("type") != "null"]
        out = portable_schema(options[0], strict, defs)
        if "description" in schema:
            out["description"] = schema["description"]
        return out
    out = {k: schema[k] for k in ("type", "description", "enum") if k in schema}
    if "items" in schema:
        out["items"] = portable_schema(schema["items"], strict, defs)
    if schema.get("type") == "object" or "properties" in schema:
        out["type"] = "object"
        out["properties"] = {name: portable_schema(p, strict, defs) for name, p in schema.get("properties", {}).items()}
        out["required"] = list(out["properties"]) if strict else list(schema.get("required", []))
        if strict:
            out["additionalProperties"] = False
    return out
