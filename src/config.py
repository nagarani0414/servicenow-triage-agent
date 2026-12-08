"""Central configuration — everything comes from environment variables.

No secrets are ever hardcoded. Copy .env.example to .env for local runs;
in production these come from your secret manager / deploy environment.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Agent behavior ---
    dry_run: bool = True   # True = log decisions, change nothing in ServiceNow
    log_level: str = "INFO"
    port: int = 8000
    agent_shared_secret: str = ""  # must match the REST message header

    # --- ServiceNow ---
    snow_instance_url: str = "https://your-instance.service-now.com"
    snow_client_id: str = ""
    snow_client_secret: str = ""
    snow_username: str = ""   # agent service account (basic-auth fallback)
    snow_password: str = ""

    # --- Dynatrace ---
    dynatrace_env_url: str = "https://your-env.live.dynatrace.com"
    dynatrace_api_token: str = ""  # problems.read, metrics.read, logs.read, events.read

    # --- Control-M ---
    ctm_aapi_url: str = "https://your-ctm:8443/automation-api"
    ctm_api_token: str = ""

    # --- Assignment policy ---
    max_active_p1_p2_per_person: int = 2
    assignment_confidence_threshold: float = 0.7


settings = Settings()
