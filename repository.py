from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pandas as pd

from config import AppSettings
from sankhya_api import SankhyaAPI, SankhyaAPIError


def sql_escape(value: Any) -> str:
    return str(value).replace("'", "''").strip()


def has_value(value: Any) -> bool:
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except Exception:
        pass
    return str(value).strip() != ""


MONTH_TO_NUMBER = {
    "Janeiro": "1",
    "Fevereiro": "2",
    "Março": "3",
    "Abril": "4",
    "Maio": "5",
    "Junho": "6",
    "Julho": "7",
    "Agosto": "8",
    "Setembro": "9",
    "Outubro": "10",
    "Novembro": "11",
    "Dezembro": "12",
}


@dataclass
class MetaRepository:
    api: SankhyaAPI
    settings: AppSettings
    _matrix_has_year_field: bool | None = None

    def get_vendedor(self, codvend: int) -> dict[str, Any] | None:
        sql = f"""
            SELECT CODVEND, APELIDO
            FROM TGFVEN
            WHERE CODVEND = {int(codvend)}
              AND ATIVO = 'S'
        """
        rows = self.api.execute_query(sql)
        return rows[0] if rows else None

    def get_grupo_produto(self, codgruprod: int) -> dict[str, Any] | None:
        sql = f"""
            SELECT CODGRUPOPROD, DESCRGRUPOPROD
            FROM TGFGRU
            WHERE CODGRUPOPROD = {int(codgruprod)}
        """
        rows = self.api.execute_query(sql)
        return rows[0] if rows else None

    def get_meta_by_id(self, meta: int) -> dict[str, Any] | None:
        sql = f"""
            SELECT META, CODVEND, DESCRMETA
            FROM AD_METVEND
            WHERE META = {int(meta)}
        """
        rows = self.api.execute_query(sql, allow_empty=True)
        return rows[0] if rows else None

    def list_metas_by_codvend(self, codvend: int) -> list[dict[str, Any]]:
        sql = f"""
            SELECT META, CODVEND, DESCRMETA
            FROM AD_METVEND
            WHERE CODVEND = {int(codvend)}
            ORDER BY META
        """
        rows = self.api.execute_query(sql, allow_empty=True)
        return list(rows or [])

    def matrix_has_year_field(self) -> bool:
        if self._matrix_has_year_field is not None:
            return self._matrix_has_year_field
        sql = "SELECT ANOVIGENTE FROM AD_METVEND WHERE ROWNUM = 1"
        try:
            self.api.execute_query(sql)
            self._matrix_has_year_field = True
        except SankhyaAPIError:
            self._matrix_has_year_field = False
        return self._matrix_has_year_field

    def find_meta(self, codvend: int, descrmeta: str, anovigente: int | None = None) -> dict[str, Any] | None:
        descrmeta_sql = sql_escape(descrmeta)
        sql = f"""
            SELECT META, CODVEND, DESCRMETA
            FROM AD_METVEND
            WHERE CODVEND = {int(codvend)}
              AND UPPER(TRIM(DESCRMETA)) = UPPER(TRIM('{descrmeta_sql}'))
        """
        if anovigente is not None and self.matrix_has_year_field():
            sql += f"\n  AND ANOVIGENTE = {int(anovigente)}"
        rows = self.api.execute_query(sql, allow_empty=True)
        return rows[0] if rows else None

    def create_meta(self, codvend: int, descrmeta: str, anovigente: int | None = None) -> str:
        entity_name = self.settings.sankhya.entity_meta_matriz
        data = {
            "CODVEND": str(int(codvend)),
            "DESCRMETA": str(descrmeta).strip(),
        }
        if anovigente is not None and self.matrix_has_year_field():
            data["ANOVIGENTE"] = str(int(anovigente))
        response = self.api.save_record(entity_name, data)
        if not self.api.response_ok(response):
            raise SankhyaAPIError(
                f"Erro ao criar meta matriz: {self.api.response_message(response)}",
                response=response,
            )
        try:
            return str(response["responseBody"]["localFields"]["META"]["$"])
        except Exception:
            meta = self.find_meta(codvend, descrmeta, anovigente)
            if meta:
                return str(meta["META"])
        raise SankhyaAPIError("Meta criada, mas não foi possível recuperar o campo META.")

    def build_detalhe_duplicate_sql(
        self,
        meta: int | str,
        codgruprod: int,
        anovigente: int,
        vigmetini: str | None = None,
    ) -> str:
        ano_payload = self._format_anovigente_for_api(anovigente) if self.settings.sankhya.incluir_ano_detalhe and self.settings.sankhya.field_ano_detalhe_api else str(int(anovigente))
        vigmetini_payload = self._format_vigmetini_for_api(vigmetini) if vigmetini is not None else None
        sql = f"""
            SELECT META, CODDET, ANOVIGENTE, VIGMETINI
            FROM AD_DETMET
            WHERE META = {int(meta)}
              AND ANOVIGENTE = {sql_escape(ano_payload) if str(ano_payload).isdigit() else "'" + sql_escape(ano_payload) + "'"}
        """
        if vigmetini_payload is not None:
            if str(vigmetini_payload).isdigit():
                sql += f"\n  AND VIGMETINI = {vigmetini_payload}"
            else:
                sql += f"\n  AND UPPER(TRIM(VIGMETINI)) = UPPER(TRIM('{sql_escape(vigmetini_payload)}'))"
        return sql

    def find_detalhe_duplicate(
        self,
        meta: int | str,
        codgruprod: int,
        anovigente: int,
        vigmetini: str | None = None,
    ) -> dict[str, Any] | None:
        sql = self.build_detalhe_duplicate_sql(meta, codgruprod, anovigente, vigmetini)
        try:
            result = self.api.execute_query(sql, allow_empty=True)
        except Exception as exc:
            raise SankhyaAPIError(
                f"Falha ao consultar duplicidade do detalhe. SQL: {sql}. Erro: {exc}",
                sql=sql,
                raw_response=str(exc),
            ) from exc

        if result is None:
            return None

        if isinstance(result, (list, tuple)) and len(result) == 0:
            return None

        if hasattr(result, "empty") and bool(result.empty):
            return None

        if isinstance(result, dict):
            if result.get("status") == "0":
                raise SankhyaAPIError(
                    f"Erro retornado pelo Sankhya ao consultar duplicidade. SQL: {sql}. Retorno: {result}",
                    sql=sql,
                    raw_response=result,
                )
            rows = result.get("rows") or result.get("result") or result.get("data")
            if not rows:
                return None
            return rows[0]

        return result[0] if result else None

    def build_detalhe_payload(
        self,
        meta: int | str,
        row: dict[str, Any],
        field_grupo_api: str | None = None,
    ) -> dict[str, Any]:
        if meta in (None, "", 0, "0"):
            raise SankhyaAPIError("Tentativa bloqueada: detalhe sem META válido.")
        campo_grupo_api = field_grupo_api or self.settings.sankhya.field_grupo_detalhe_api
        payload = {
            "META": str(meta),
            campo_grupo_api: str(int(row["CODGRUPROD"])),
            "VLRMET1": str(row["VLRMET1"]),
            "DESCRMET": str(row["DESCRMET"]).strip(),
            "VIGMETINI": self._format_vigmetini_for_api(row.get("VIGMETINI")),
            "NOMEPARC": str(row.get("NOMEPARC") or "").strip(),
        }
        if (
            self.settings.sankhya.incluir_ano_detalhe
            and self.settings.sankhya.field_ano_detalhe_api
            and has_value(row.get("ANOVIGENTE"))
        ):
            payload[self.settings.sankhya.field_ano_detalhe_api] = self._format_anovigente_for_api(
                row.get("ANOVIGENTE")
            )
        if (
            self.settings.sankhya.incluir_qtd_meta
            and self.settings.sankhya.field_qtd_meta_api
            and has_value(row.get("QDTMETA"))
        ):
            payload[self.settings.sankhya.field_qtd_meta_api] = self._format_numeric_payload_value(
                row["QDTMETA"]
            )
        if (
            self.settings.sankhya.incluir_qtdpromo
            and self.settings.sankhya.field_qtdpromo_api
            and has_value(row.get("QTDPROMO"))
        ):
            payload[self.settings.sankhya.field_qtdpromo_api] = self._format_numeric_payload_value(
                row["QTDPROMO"]
            )
        return payload

    def _format_vigmetini_for_api(self, value: Any) -> str:
        if not has_value(value):
            raise SankhyaAPIError("VIGMETINI está vazio e não pode ser enviado para a API.")
        month_text = str(value).strip()
        mode = self.settings.sankhya.vigmetini_api_mode
        if mode == "texto":
            return month_text
        if mode == "numero":
            month_number = MONTH_TO_NUMBER.get(month_text)
            if not month_number:
                raise SankhyaAPIError(f"Não foi possível converter VIGMETINI para número: {month_text}")
            return month_number
        raise SankhyaAPIError(f"Modo inválido para VIGMETINI_API_MODE: {mode}")

    def _format_anovigente_for_api(self, value: Any) -> str:
        if not has_value(value):
            raise SankhyaAPIError("ANOVIGENTE está vazio e não pode ser enviado para a API.")
        year_text = str(int(float(value))) if str(value).strip().replace(".", "", 1).isdigit() else str(value).strip()
        mode = self.settings.sankhya.anovigente_api_mode
        if mode == "texto":
            return year_text
        if mode == "codigo":
            mapped = self.settings.sankhya.anovigente_code_map.get(year_text)
            if not mapped:
                raise SankhyaAPIError(f"Não existe mapeamento ANOVIGENTE_{year_text} no .env.")
            return mapped
        raise SankhyaAPIError(f"Modo inválido para ANOVIGENTE_API_MODE: {mode}")

    def _format_numeric_payload_value(self, value: Any) -> str:
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        if isinstance(value, pd.Series):
            value = value.iloc[0]
        text = str(value).strip()
        if text.endswith(".0"):
            return text[:-2]
        return text

    def test_detalhe_field_names(self, meta_teste: int | str, row: dict[str, Any]) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for candidate in ["CODGRUPROD", "CODGRUPOPROD"]:
            payload = self.build_detalhe_payload(meta_teste, row, field_grupo_api=candidate)
            results.append(
                {
                    "entity_name": self.settings.sankhya.entity_meta_detalhe,
                    "field_grupo_sql": self.settings.sankhya.field_grupo_detalhe_sql,
                    "field_grupo_api": candidate,
                    "configured": candidate == self.settings.sankhya.field_grupo_detalhe_api,
                    "payload_json": json.dumps(payload, ensure_ascii=False, default=str),
                }
            )
        return results

    def create_detalhe(self, meta: int | str, row: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        data = self.build_detalhe_payload(meta, row)
        response = self.api.save_record(self.settings.sankhya.entity_meta_detalhe, data)
        if not self.api.response_ok(response):
            raise SankhyaAPIError(
                f"Erro ao criar detalhe da meta: {self.api.response_message(response)}",
                response=response,
            )
        return response, data

    def run_select_allow_empty(self, sql: str) -> list[dict[str, Any]]:
        rows = self.api.execute_query(sql, allow_empty=True)
        if rows is None:
            return []
        if isinstance(rows, dict):
            return list(rows.get("rows") or rows.get("result") or rows.get("data") or [])
        if isinstance(rows, tuple):
            return list(rows)
        return list(rows or [])

    def diagnose_ad_detmet_field(
        self,
        meta: int,
        field_name: str,
        field_type: str,
    ) -> dict[str, Any]:
        sql = f"""
            SELECT META, CODDET, {field_name}
            FROM AD_DETMET
            WHERE META = {int(meta)}
              AND ROWNUM <= 5
        """
        try:
            rows = self.run_select_allow_empty(sql)
            status = "FUNCIONOU" if any(self._row_has_real_value(row, field_name) for row in rows) else "INCONCLUSIVO_SEM_AMOSTRA"
            return {
                "campo_testado": field_name,
                "tipo": field_type,
                "status": status,
                "mensagem_erro": "",
                "amostra_retornada": json.dumps(rows[:5], ensure_ascii=False, default=str),
                "sql": sql.strip(),
            }
        except Exception as exc:
            return {
                "campo_testado": field_name,
                "tipo": field_type,
                "status": "ERRO",
                "mensagem_erro": str(exc),
                "amostra_retornada": "",
                "sql": sql.strip(),
            }

    def _row_has_real_value(self, row: dict[str, Any], field_name: str) -> bool:
        return has_value(row.get(field_name))

    def diagnose_query(self, sql: str) -> dict[str, Any]:
        try:
            rows = self.run_select_allow_empty(sql)
            return {
                "status": "OK",
                "mensagem_erro": "",
                "rows": rows,
                "sql": sql.strip(),
            }
        except Exception as exc:
            return {
                "status": "ERRO",
                "mensagem_erro": str(exc),
                "rows": [],
                "sql": sql.strip(),
            }

    def diagnose_qtdpromo_candidate(self, field_name: str) -> dict[str, Any]:
        return self.diagnose_candidate_field(
            field_name=field_name,
            table_name="AD_DETMET",
            select_prefix="SELECT META, CODDET",
            meta_filter=None,
            prefer_not_null=True,
        )

    def diagnose_candidate_field(
        self,
        field_name: str,
        table_name: str,
        select_prefix: str,
        meta_filter: int | None = None,
        prefer_not_null: bool = True,
    ) -> dict[str, Any]:
        where_clauses: list[str] = []
        if meta_filter is not None:
            where_clauses.append(f"META = {int(meta_filter)}")
        if prefer_not_null:
            where_clauses.append(f"{field_name} IS NOT NULL")

        where_sql = ""
        if where_clauses:
            where_sql = "WHERE " + "\n  AND ".join(where_clauses)

        primary_sql = f"""
            {select_prefix}, {field_name}
            FROM {table_name}
            {where_sql}
            {"AND" if where_sql else "WHERE"} ROWNUM <= 10
        """
        try:
            rows = self.run_select_allow_empty(primary_sql)
            if not rows:
                status = "INCONCLUSIVO_SEM_AMOSTRA"
            else:
                has_real_value = any(self._row_has_real_value(row, field_name) for row in rows)
                status = "FUNCIONOU_COM_VALOR" if has_real_value else "FUNCIONOU_SEM_VALOR"
            return {
                "campo_testado": field_name,
                "status": status,
                "mensagem_erro": "",
                "amostra": json.dumps(rows[:10], ensure_ascii=False, default=str),
                "sql": primary_sql.strip(),
            }
        except Exception as exc:
            if prefer_not_null:
                fallback_where = f"WHERE META = {int(meta_filter)}" if meta_filter is not None else ""
                fallback_sql = f"""
                    {select_prefix}, {field_name}
                    FROM {table_name}
                    {fallback_where}
                    {"AND" if fallback_where else "WHERE"} ROWNUM <= 10
                """
                try:
                    rows = self.run_select_allow_empty(fallback_sql)
                    if not rows:
                        status = "INCONCLUSIVO_SEM_AMOSTRA"
                    else:
                        has_real_value = any(self._row_has_real_value(row, field_name) for row in rows)
                        status = "FUNCIONOU_COM_VALOR" if has_real_value else "FUNCIONOU_SEM_VALOR"
                    return {
                        "campo_testado": field_name,
                        "status": status,
                        "mensagem_erro": f"Fallback após erro no WHERE NOT NULL: {exc}",
                        "amostra": json.dumps(rows[:10], ensure_ascii=False, default=str),
                        "sql": fallback_sql.strip(),
                    }
                except Exception as fallback_exc:
                    return {
                        "campo_testado": field_name,
                        "status": "ERRO",
                        "mensagem_erro": f"Primário: {exc} | Fallback: {fallback_exc}",
                        "amostra": "",
                        "sql": fallback_sql.strip(),
                    }
            return {
                "campo_testado": field_name,
                "status": "ERRO",
                "mensagem_erro": str(exc),
                "amostra": "",
                "sql": primary_sql.strip(),
            }

    def diagnose_group_field_candidate(self, field_name: str) -> dict[str, Any]:
        sql = f"""
            SELECT META, CODDET, {field_name}
            FROM AD_DETMET
            WHERE ROWNUM <= 10
        """
        try:
            rows = self.run_select_allow_empty(sql)
            if not rows:
                status = "INCONCLUSIVO_SEM_AMOSTRA"
            elif any(self._row_has_real_value(row, field_name) for row in rows):
                status = "FUNCIONOU_COM_VALOR"
            else:
                status = "FUNCIONOU_SEM_VALOR"
            return {
                "campo_testado": field_name,
                "status": status,
                "mensagem_erro": "",
                "amostra": json.dumps(rows[:10], ensure_ascii=False, default=str),
                "sql": sql.strip(),
            }
        except Exception as exc:
            return {
                "campo_testado": field_name,
                "status": "ERRO",
                "mensagem_erro": str(exc),
                "amostra": "",
                "sql": sql.strip(),
            }
