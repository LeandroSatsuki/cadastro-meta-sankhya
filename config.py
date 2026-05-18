from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_ENV_FILE = BASE_DIR / ".env"
LOGS_DIR = BASE_DIR / "logs"
OUTPUT_DIR = BASE_DIR / "output"


def _load_primary_env() -> Path:
    # Carrega primeiro o .env local do projeto e, se existir, permite sobrescrever por um caminho externo.
    if DEFAULT_ENV_FILE.exists():
        load_dotenv(DEFAULT_ENV_FILE)

    env_path = os.getenv("SANKHYA_ENV_PATH")
    if env_path:
        path = Path(env_path).expanduser()
        if path.exists():
            load_dotenv(path, override=True)
            return path

    return DEFAULT_ENV_FILE


ACTIVE_ENV_FILE = _load_primary_env()


def _first_env(*names: str, default: str | None = None) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value is not None and str(value).strip():
            return str(value).strip()
    return default


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _default_client_path() -> Path:
    candidates = [
        BASE_DIR / "sankhya_client.py",
        BASE_DIR.parent / "DASH DIARIO" / "sankhya_client.py",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[1]


@dataclass(frozen=True)
class SankhyaSettings:
    url: str | None
    user: str | None
    password: str | None
    app_key: str | None
    token: str | None
    secret: str | None
    env_path: Path
    client_path: Path
    entity_meta_matriz: str
    entity_meta_detalhe: str
    field_grupo_detalhe_sql: str
    field_grupo_detalhe_api: str
    vigmetini_api_mode: str
    incluir_ano_detalhe: bool
    field_ano_detalhe_api: str | None
    anovigente_api_mode: str
    anovigente_code_map: dict[str, str]
    field_qtd_meta_api: str | None
    incluir_qtd_meta: bool
    field_qtdpromo_sql: str | None
    field_qtdpromo_api: str | None
    incluir_qtdpromo: bool


@dataclass(frozen=True)
class AppSettings:
    sankhya: SankhyaSettings
    logs_dir: Path
    output_dir: Path
    debug_sql: bool


def load_settings() -> AppSettings:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    client_path = Path(
        _first_env("SANKHYA_CLIENT_PATH", default=str(_default_client_path()))
    ).expanduser()
    env_path = Path(
        _first_env("SANKHYA_ENV_PATH", default=str(ACTIVE_ENV_FILE))
    ).expanduser()

    anovigente_code_map: dict[str, str] = {}
    # Mapeia anos da planilha para os códigos internos das listas configuradas no Sankhya.
    for key, value in os.environ.items():
        if key.startswith("ANOVIGENTE_") and str(value).strip():
            anovigente_code_map[key.removeprefix("ANOVIGENTE_").strip()] = str(value).strip()

    sankhya = SankhyaSettings(
        url=_first_env("SANKHYA_URL"),
        user=_first_env("SANKHYA_USER"),
        password=_first_env("SANKHYA_PASSWORD"),
        app_key=_first_env("SANKHYA_APPKEY"),
        token=_first_env("SANKHYA_TOKEN"),
        secret=_first_env("SANKHYA_SECRET"),
        env_path=env_path,
        client_path=client_path,
        entity_meta_matriz=_first_env("ENTITY_META_MATRIZ", default="AD_METVEND") or "AD_METVEND",
        entity_meta_detalhe=_first_env("ENTITY_META_DETALHE", default="AD_DETMET") or "AD_DETMET",
        field_grupo_detalhe_sql=_first_env("FIELD_GRUPO_DETALHE_SQL", default="CODGRUPROD") or "CODGRUPROD",
        field_grupo_detalhe_api=_first_env("FIELD_GRUPO_DETALHE_API", default="CODGRUPOPROD") or "CODGRUPOPROD",
        vigmetini_api_mode=(_first_env("VIGMETINI_API_MODE", default="numero") or "numero").strip().lower(),
        incluir_ano_detalhe=_as_bool(_first_env("INCLUIR_ANO_DETALHE"), default=False),
        field_ano_detalhe_api=_first_env("FIELD_ANO_DETALHE_API"),
        anovigente_api_mode=(_first_env("ANOVIGENTE_API_MODE", default="texto") or "texto").strip().lower(),
        anovigente_code_map=anovigente_code_map,
        field_qtd_meta_api=_first_env("FIELD_QTD_META_API"),
        incluir_qtd_meta=_as_bool(_first_env("INCLUIR_QTD_META"), default=False),
        field_qtdpromo_sql=_first_env("FIELD_QTDPROMO_SQL"),
        field_qtdpromo_api=_first_env("FIELD_QTDPROMO_API"),
        incluir_qtdpromo=_as_bool(_first_env("INCLUIR_QTDPROMO"), default=False),
    )

    return AppSettings(
        sankhya=sankhya,
        logs_dir=LOGS_DIR,
        output_dir=OUTPUT_DIR,
        debug_sql=_as_bool(_first_env("DEBUG_SQL"), default=False),
    )


def settings_dict(settings: AppSettings) -> dict[str, Any]:
    return {
        "sankhya_url": settings.sankhya.url,
        "sankhya_user": settings.sankhya.user,
        "sankhya_password_configured": bool(settings.sankhya.password),
        "sankhya_appkey_configured": bool(settings.sankhya.app_key),
        "sankhya_token_configured": bool(settings.sankhya.token),
        "sankhya_secret_configured": bool(settings.sankhya.secret),
        "sankhya_env_path": str(settings.sankhya.env_path) if settings.sankhya.env_path.exists() else None,
        "sankhya_client_path": str(settings.sankhya.client_path) if settings.sankhya.client_path.exists() else None,
        "entity_meta_matriz": settings.sankhya.entity_meta_matriz,
        "entity_meta_detalhe": settings.sankhya.entity_meta_detalhe,
        "field_grupo_detalhe_sql": settings.sankhya.field_grupo_detalhe_sql,
        "field_grupo_detalhe_api": settings.sankhya.field_grupo_detalhe_api,
        "vigmetini_api_mode": settings.sankhya.vigmetini_api_mode,
        "incluir_ano_detalhe": settings.sankhya.incluir_ano_detalhe,
        "field_ano_detalhe_api": settings.sankhya.field_ano_detalhe_api,
        "anovigente_api_mode": settings.sankhya.anovigente_api_mode,
        "anovigente_code_map": settings.sankhya.anovigente_code_map,
        "field_qtd_meta_api": settings.sankhya.field_qtd_meta_api,
        "incluir_qtd_meta": settings.sankhya.incluir_qtd_meta,
        "field_qtdpromo_sql": settings.sankhya.field_qtdpromo_sql,
        "field_qtdpromo_api": settings.sankhya.field_qtdpromo_api,
        "incluir_qtdpromo": settings.sankhya.incluir_qtdpromo,
        "debug_sql": settings.debug_sql,
    }
