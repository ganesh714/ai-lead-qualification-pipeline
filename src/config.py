"""Environment-backed runtime configuration (no hardcoded secrets)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    default_prompt_version: str = os.getenv("DEFAULT_PROMPT_VERSION", "v2")
    llm_timeout_ms: int = int(os.getenv("LLM_TIMEOUT_MS", "15000"))
    llm_max_retries: int = int(os.getenv("LLM_MAX_RETRIES", "2"))
    crm_db_path: str = os.getenv("CRM_DB_PATH", "data/leads.db")
    max_automated_messages: int = int(os.getenv("MAX_AUTOMATED_MESSAGES", "3"))
    booking_link: str = os.getenv("BOOKING_LINK", "https://meet.google.com/prewise-consult-demo")
    meeting_slots: str = os.getenv(
        "MEETING_SLOTS", "Tue 11:00 AM IST | Wed 4:00 PM IST | Thu 11:30 AM IST"
    )
    # Estimated token pricing (USD per 1M tokens) for cost-per-lead evaluation reporting
    input_cost_per_1m_usd: float = float(os.getenv("INPUT_COST_PER_1M_USD", "0.15"))
    output_cost_per_1m_usd: float = float(os.getenv("OUTPUT_COST_PER_1M_USD", "0.60"))


def get_settings() -> Settings:
    return Settings()
