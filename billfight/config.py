"""Central configuration (environment variables / Streamlit secrets)."""
import os
from dataclasses import dataclass


def _f(name: str, default: float) -> float:
    return float(os.getenv(name, default))


@dataclass(frozen=True)
class Settings:
    cheap_model: str = os.getenv("CHEAP_MODEL", "openai/gpt-oss-20b")      # planning, extraction, entailment checks
    strong_model: str = os.getenv("STRONG_MODEL", "openai/gpt-oss-120b")   # final synthesis only
    run_max_usd: float = _f("RUN_MAX_USD", 0.10)
    run_max_tokens: int = int(_f("RUN_MAX_TOKENS", 60000))
    daily_max_usd: float = _f("DAILY_MAX_USD", 1.0)
    tpm_limit: int = int(_f("TPM_LIMIT", 6000))   # Groq free tier is ~8k tokens/min per model; the pacer stays under it
    recursion_limit: int = int(_f("RECURSION_LIMIT", 40))
    max_question_chars: int = int(_f("MAX_QUESTION_CHARS", 600))
    max_doc_chars: int = int(_f("MAX_DOC_CHARS", 12000))


def settings() -> Settings:
    return Settings()


def mock_llm() -> bool:
    return os.getenv("MOCK_LLM", "").lower() in ("1", "true") or not os.getenv("GROQ_API_KEY")


def kill_switch() -> bool:
    return os.getenv("KILL_SWITCH", "false").lower() == "true" or os.path.exists("KILL_SWITCH")


# USD per 1M tokens (input, output). Source: groq.com/pricing; update when prices change.
PRICES = {
    "openai/gpt-oss-20b": (0.17, 0.36),
    "openai/gpt-oss-120b": (0.33, 0.71),
    "mock": (0.0, 0.0),
}

