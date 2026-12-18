"""All tunable settings in one place."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNTIME_DIR = ROOT / "runtime"        # saved runs and the API usage counter (gitignored)
RUNS_DIR = RUNTIME_DIR / "runs"
DEMO_RUNS_DIR = ROOT / "demo_runs"    # recorded runs shipped with the repo, so anyone can replay without a key
STATIC_DIR = ROOT / "static"
EVAL_RESULTS_DIR = ROOT / "evals" / "results"


def _load_dotenv() -> None:
    """Read KEY=VALUE lines from .env without adding a dependency. Real env vars win."""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def _env(name: str, default):
    return type(default)(os.environ.get(f"SOSYNC_{name}", default))


# Hosted on a serverless platform (Vercel sets VERCEL=1): no background threads, nothing kept between
# requests, and only /tmp is writable. The browser then keeps the run and the server rebuilds it on demand.
SERVERLESS = bool(os.environ.get("VERCEL")) or os.environ.get("SOSYNC_SERVERLESS") == "1"
if SERVERLESS:
    RUNTIME_DIR = Path("/tmp/sosync-runtime")
    RUNS_DIR = RUNTIME_DIR / "runs"


# --- AI provider (free) ---------------------------------------------------------
# SOSync talks to any OpenAI-compatible chat API, so it runs on free options:
#   gemini  Google's Gemini API free tier. No card needed. Free key: https://aistudio.google.com/apikey
#   ollama  A model on your own computer with Ollama (free and offline, needs RAM)
# Nothing here costs money. Without any key, SOSync still runs in no-AI mode and can replay recorded runs.
PRESETS = {
    "gemini": {"label": "Google Gemini (free tier)", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
               "key_env": "GEMINI_API_KEY", "model": "gemini-3.5-flash-lite", "rpm": 10,
               "read_effort": "low", "agent_effort": "medium"},
    "ollama": {"label": "Ollama (local, free)", "base_url": "http://localhost:11434/v1/", "key_env": "",
               "model": "qwen3:4b", "rpm": 0, "read_effort": "", "agent_effort": ""},
}
PROVIDER = os.environ.get("SOSYNC_PROVIDER", "gemini").strip().lower()
_preset = PRESETS.get(PROVIDER, {"label": PROVIDER, "base_url": "", "key_env": "", "model": "", "rpm": 0,
                                 "read_effort": "", "agent_effort": ""})
PROVIDER_LABEL = _preset["label"]
BASE_URL = os.environ.get("SOSYNC_BASE_URL", _preset["base_url"])
API_KEY = os.environ.get("SOSYNC_API_KEY") or (os.environ.get(_preset["key_env"], "") if _preset["key_env"] else "")
READ_MODEL = os.environ.get("SOSYNC_READ_MODEL", _preset["model"])    # reads incoming messages
AGENT_MODEL = os.environ.get("SOSYNC_AGENT_MODEL", _preset["model"])  # the dispatcher agent
READ_EFFORT = os.environ.get("SOSYNC_READ_EFFORT", _preset["read_effort"])
AGENT_EFFORT = os.environ.get("SOSYNC_AGENT_EFFORT", _preset["agent_effort"])
# Free tiers allow only a few requests per minute: requests are spaced out to stay under the limit.
REQUESTS_PER_MINUTE = _env("RPM", _preset["rpm"])
# Hard stop: never make more than this many AI calls in one (Pacific-time) day. 0 = no cap.
DAILY_CALL_CAP = _env("DAILY_CAP", 400)
MAX_RETRIES = _env("RETRIES", 4)
REQUEST_TIMEOUT = 180  # seconds
MAX_TOKENS = 12000

# Signs the AI turns the hosted site's browsers keep (see server.py). Falls back to a key derived from the API key.
LOG_SECRET = os.environ.get("SOSYNC_LOG_SECRET", "")

# --- Agent limits ------------------------------------------------------------------
MAX_AGENT_STEPS = _env("MAX_STEPS", 3)     # model calls per control-room turn, at most
READ_BATCH_SIZE = _env("READ_BATCH", 25)   # messages per reading call

# --- Simulation --------------------------------------------------------------------
TICK_MINUTES = _env("TICK_MINUTES", 20)
# How the floods' messages are worded: "realistic" (8 languages and scripts, new phrasings, typos, voice notes; see
# phrasebook.py) or "templates" (the first version's English/Hinglish/Tanglish templates the keyword rules were written on).
MESSAGES = os.environ.get("SOSYNC_MESSAGES", "realistic").strip().lower()    # the control room meets every N simulated minutes
DEFAULT_SEED = _env("SEED", 1)


def has_api_credentials() -> bool:
    """True when the AI can run: a key for a hosted API, or a local server that needs none."""
    if PROVIDER in PRESETS:
        return bool(API_KEY) or not _preset["key_env"]
    return bool(BASE_URL and READ_MODEL and AGENT_MODEL)


def missing_key_message() -> str:
    if PROVIDER == "gemini":
        return ("Add a free GEMINI_API_KEY to the .env file and restart. Get one at https://aistudio.google.com/apikey "
                "(no card needed). Without a key you can still run the no-AI strategies and replay recorded runs.")
    return "Set SOSYNC_BASE_URL, SOSYNC_READ_MODEL and SOSYNC_AGENT_MODEL (and SOSYNC_API_KEY if needed) in .env."
