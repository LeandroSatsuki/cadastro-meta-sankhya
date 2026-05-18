from __future__ import annotations

import importlib.util
import json
import logging
from pathlib import Path
from typing import Any

from config import AppSettings, load_settings


logger = logging.getLogger(__name__)


class SankhyaAPIError(RuntimeError):
    def __init__(
        self,
        message: str,
        response: dict[str, Any] | None = None,
        sql: str | None = None,
        raw_response: Any | None = None,
    ):
        super().__init__(message)
        self.response = response
        self.sql = sql
        self.raw_response = raw_response


def _load_sankhya_client_class(client_path: Path):
    if not client_path.exists():
        raise SankhyaAPIError(
            "sankhya_client.py não foi encontrado. Verifique se ele está no projeto, no caminho de referência, ou configure SANKHYA_CLIENT_PATH."
        )

    spec = importlib.util.spec_from_file_location("external_sankhya_client", client_path)
    if spec is None or spec.loader is None:
        raise SankhyaAPIError(f"Não foi possível carregar sankhya_client.py de {client_path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not hasattr(module, "SankhyaClient"):
        raise SankhyaAPIError("O arquivo sankhya_client.py não expõe a classe SankhyaClient.")
    return module.SankhyaClient


class SankhyaAPI:
    def __init__(self, settings: AppSettings):
        self.settings = settings
        self._client = None

    @property
    def client(self):
        if self._client is None:
            client_class = _load_sankhya_client_class(self.settings.sankhya.client_path)
            if self.settings.sankhya.env_path.exists():
                self._client = client_class(env_path=str(self.settings.sankhya.env_path))
            else:
                self._client = client_class()
        return self._client

    def authenticate(self) -> bool:
        try:
            return bool(self.client.authenticate(direct=True))
        except Exception as exc:
            logger.exception("Falha ao autenticar no Sankhya.")
            raise SankhyaAPIError(
                f"Falha na autenticação do Sankhya: {exc}. O app usa o mesmo padrão do register_lojas.py e aceita credenciais no .env ou, opcionalmente, no keyring."
            ) from exc

    def test_connection(self) -> dict[str, Any]:
        if not self.authenticate():
            raise SankhyaAPIError("Autenticação no Sankhya falhou.")
        rows = self.execute_query("SELECT SYSDATE AS DATA_ATUAL FROM DUAL")
        return rows[0] if rows else {"DATA_ATUAL": None}

    def execute_query(self, sql: str, allow_empty: bool = False) -> Any:
        if self.settings.debug_sql:
            logger.info("Sankhya SQL: %s", sql)
        try:
            result = self.client.execute_query(sql)
        except Exception as exc:
            raise SankhyaAPIError(
                f"Falha ao executar consulta no Sankhya. SQL: {sql}. Erro: {exc}",
                sql=sql,
                raw_response=str(exc),
            ) from exc

        if result is None and not allow_empty:
            raise SankhyaAPIError(
                f"A consulta ao Sankhya não retornou dados válidos. SQL: {sql}",
                sql=sql,
                raw_response=None,
            )

        return result

    def save_record(self, entity_name: str, data: dict[str, Any]) -> dict[str, Any]:
        if self.settings.debug_sql:
            logger.info("Sankhya save_record entity=%s fields=%s", entity_name, sorted(data))
        response = self.client.save_record(entity_name, data)
        if response is None:
            raise SankhyaAPIError("save_record não retornou resposta da API Sankhya.")
        return response

    @staticmethod
    def response_message(response: dict[str, Any] | None) -> str:
        if not response:
            return "Sem resposta da API"
        return str(response.get("statusMessage") or "Sem mensagem da API")

    @staticmethod
    def response_ok(response: dict[str, Any] | None) -> bool:
        return bool(response and response.get("status") == "1")

    @staticmethod
    def summarize_response(response: Any | None, limit: int = 500) -> str:
        if response is None:
            return ""
        text = json.dumps(response, ensure_ascii=False, default=str) if not isinstance(response, str) else response
        return text if len(text) <= limit else text[: limit - 3] + "..."


def get_client(settings: AppSettings | None = None):
    resolved_settings = settings or load_settings()
    api = SankhyaAPI(resolved_settings)
    return api.client
