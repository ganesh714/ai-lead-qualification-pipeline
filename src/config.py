"""Environment-backed runtime configuration (no hardcoded secrets)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    gemini_api_keys_raw: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEYS", ""))
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-2.5-flash"))
    default_prompt_version: str = field(default_factory=lambda: os.getenv("DEFAULT_PROMPT_VERSION", "v2"))
    llm_timeout_ms: int = field(default_factory=lambda: int(os.getenv("LLM_TIMEOUT_MS", "15000")))
    llm_max_retries: int = field(default_factory=lambda: int(os.getenv("LLM_MAX_RETRIES", "2")))
    crm_db_path: str = field(default_factory=lambda: os.getenv("CRM_DB_PATH", "data/leads.db"))
    max_automated_messages: int = field(
        default_factory=lambda: int(os.getenv("MAX_AUTOMATED_MESSAGES", "3"))
    )
    booking_link: str = field(
        default_factory=lambda: os.getenv("BOOKING_LINK", "https://meet.google.com/prewise-consult-demo")
    )
    meeting_slots: str = field(
        default_factory=lambda: os.getenv(
            "MEETING_SLOTS", "Tue 11:00 AM IST | Wed 4:00 PM IST | Thu 11:30 AM IST"
        )
    )
    # Estimated token pricing (USD per 1M tokens) for cost-per-lead evaluation reporting
    input_cost_per_1m_usd: float = field(
        default_factory=lambda: float(os.getenv("INPUT_COST_PER_1M_USD", "0.15"))
    )
    output_cost_per_1m_usd: float = field(
        default_factory=lambda: float(os.getenv("OUTPUT_COST_PER_1M_USD", "0.60"))
    )

    @property
    def api_keys(self) -> tuple[str, ...]:
        """Return deduplicated configured Gemini API keys for round-robin rotation."""
        keys: list[str] = []
        for raw in (self.gemini_api_keys_raw, self.gemini_api_key):
            for item in raw.split(","):
                cleaned = item.strip()
                if cleaned and cleaned not in keys:
                    keys.append(cleaned)
        return tuple(keys)


def get_settings() -> Settings:
    load_dotenv()
    return Settings()
