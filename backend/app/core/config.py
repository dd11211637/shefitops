from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"
_LOCAL_ENV = Path(".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=[str(_ROOT_ENV), str(_LOCAL_ENV)],
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App & Runtime
    app_name: str = "SheFitOps"
    app_version: str = "0.1.0"
    app_env: str = "dev"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # PostgreSQL + pgvector
    postgres_user: str = "shefitops"
    postgres_password: str = "change_me_strong_db_password"
    postgres_db: str = "shefitops"
    postgres_port: int = 5432
    database_url: str = (
        "postgresql+psycopg://shefitops:change_me_strong_db_password@localhost:5432/shefitops"
    )

    # Auth & Security
    jwt_secret: str = "change_me_to_at_least_32_random_chars"
    jwt_algorithm: str = "HS256"
    jwt_expire_hours: int = 24
    rate_limit_agent_runs_per_min: int = 10

    # Demo seed accounts
    seed_admin_username: str = "admin"
    seed_admin_password: str = "change_me_admin_123"
    seed_operator_username: str = "operator"
    seed_operator_password: str = "change_me_operator_123"

    # LLM (OpenAI-compatible)
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"
    llm_timeout_sec: int = 25
    llm_max_net_retries: int = 2
    llm_max_business_retries: int = 2
    llm_input_cost_per_1m_usd: float = 0.28
    llm_output_cost_per_1m_usd: float = 0.42

    # Embedding (OpenAI-compatible, 1024 dim)
    embedding_base_url: str = "http://localhost:11434/v1"
    embedding_api_key: str = ""
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = 1024
    embedding_timeout_sec: int = 8
    rag_rrf_k: int = 30
    rag_top_k_per_channel: int = 10
    rag_final_top_k: int = 5
    rag_allow_bm25_fallback: bool = True

    # Patrol & Guardrails Thresholds
    patrol_enabled: bool = True
    patrol_interval_hours: int = 6
    public_intel_sync_enabled: bool = True
    public_intel_sync_interval_hours: int = 24
    patrol_min_recent_reviews: int = 5
    patrol_bad_review_rate_threshold: float = 0.35
    patrol_pain_share_threshold: float = 0.30
    patrol_pain_rise_pp_threshold: float = 15.0
    patrol_cooldown_hours: int = 24
    approval_ttl_hours: int = 72
    bad_review_max_rating: int = 3
    min_evidence_reviews: int = 5
    numeric_tolerance_pct: float = 0.5

    # Adapters & Optional Switches
    publisher_adapter: str = "local_mock"
    demo_offline_replay: bool = False
    enable_image_gen: bool = True
    image_gen_daily_limit: int = 50
    modelscope_api_key: str = ""
    modelscope_base_url: str = "https://api-inference.modelscope.cn/v1"
    modelscope_image_model: str = "Qwen/Qwen-Image"
    image_gen_api_key: str = ""
    image_gen_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    image_gen_model: str = "gemini-2.5-flash-image"
    image_gen_local_url: str = "http://host.docker.internal:7865"
    feishu_webhook_url: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


def get_repo_root() -> Path:
    """Resolve repository root cleanly on both host (backend/app/...) and Docker (/app/app/...)."""
    here = Path(__file__).resolve()
    for candidate in (here.parents[2], here.parents[3]):
        if (candidate / "skills").exists() or (candidate / "evals").exists():
            return candidate
    return here.parents[3]
