"""Réglages du service Query (variables d'environnement QUERY_*, ou fichier .env)."""
from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="QUERY_", env_file=BASE_DIR / ".env", extra="ignore")

    api_host: str = "127.0.0.1"
    # 7925 pour les essais (QUERY_API_PORT=7925 QUERY_DATA_DIR=/tmp/...).
    api_port: int = 7025
    root_path: str = ""
    base_url: str = ""
    cors_origins: list[str] = ["*"]

    data_dir: Path = BASE_DIR / "data"
    log_file: Path = BASE_DIR / "logs" / "query.log"
    log_level: str = "INFO"

    # Services interrogés à la volée (fédération : aucun entrepôt local).
    portfolios_url: str = "http://localhost:5002"      # PortfolioService : positions, cash
    performances_url: str = "http://localhost:5009"    # PerformanceService : VL, encours
    dataloader_url: str = "http://localhost:7016"      # DataLoader dashboard : membres (repli)
    dataloader_dir: Path = BASE_DIR.parent / "data_loader-public"  # paquet `dl` (store parquet), clone voisin
    http_timeout_s: float = 60.0
    # Mode démo : transport simulé (query/demo.py) à la place des services, fonds fictifs FUND_A…FUND_D.
    demo: bool = False

    # LLM compatible OpenAI pour la composition de requêtes (moteur « locale ») : vide = moteur indisponible.
    llm_url: str = ""
    llm_model: str = ""
    llm_key_file: Path = Path.home() / ".query-llm-key"
    llm_timeout_s: float = 60.0

    # Claude sans tête (claude -p) pour l'assistant, au choix de l'utilisateur : aucun outil, aucune session conservée.
    claude_bin: str = "claude"
    claude_model: str = "sonnet"
    claude_budget_s: float = 110.0   # par demande, essais de correction compris (le portail coupe le relais à 120 s)

    cache_ttl_s: int = 300
    job_ttl_s: int = 1800
    job_timeout_s: int = 110
    preview_rows: int = 500
    max_fanout: int = 300          # lectures élémentaires (fonds × arrêtés) au plus par requête ; 117 lectures de positions = 10 s le 10/11/2026

    @property
    def db_path(self) -> Path:
        return self.data_dir / "query.db"


settings = Settings()
