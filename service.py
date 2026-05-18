from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd

from config import AppSettings
from repository import MetaRepository
from sankhya_api import SankhyaAPI, SankhyaAPIError
from validators import SpreadsheetValidationResult, ValidationIssue


logger = logging.getLogger(__name__)


@dataclass
class PreviewGroup:
    codvend: int
    descrmeta: str
    anovigente: int
    meta_informada: str | None
    meta_usada: str | None
    qtd_metas_vendedor: int
    acao_matriz: str
    detail_count: int


@dataclass
class ImportPreview:
    issues: list[ValidationIssue] = field(default_factory=list)
    groups: list[PreviewGroup] = field(default_factory=list)
    preview_rows: pd.DataFrame = field(default_factory=pd.DataFrame)
    total_rows: int = 0
    metas_to_create: int = 0
    metas_to_reuse: int = 0
    details_to_insert: int = 0
    duplicates_found: int = 0
    detalhe_field_tests: list[dict[str, object]] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not any(issue.severity == "error" for issue in self.issues)


@dataclass
class ImportExecutionResult:
    success: bool
    dataframe: pd.DataFrame
    inserted_details: int
    ignored_details: int
    created_metas: list[str]
    reused_metas: list[str]
    errors: list[str]
    output_file: Path | None = None


class MetaImportService:
    def __init__(self, settings: AppSettings, api: SankhyaAPI):
        self.settings = settings
        self.api = api
        self.repository = MetaRepository(api=api, settings=settings)

    def _normalize_optional_meta(self, value: object) -> str | None:
        if value is None or pd.isna(value):
            return None
        text = str(value).strip()
        if not text:
            return None
        try:
            return str(int(float(text)))
        except Exception:
            return text

    def _resolve_matrix_for_row(
        self,
        row: pd.Series,
        resolution_cache: dict[tuple[int, str | None], dict[str, object]],
    ) -> dict[str, object]:
        codvend = int(row["CODVEND"])
        descrmeta = str(row["DESCRMETA"] or "").strip()
        anovigente = int(row["ANOVIGENTE"])
        meta_informada = self._normalize_optional_meta(row.get("META"))
        cache_key = (codvend, meta_informada)
        if cache_key in resolution_cache:
            return resolution_cache[cache_key]

        result: dict[str, object] = {
            "codvend": codvend,
            "descrmeta": descrmeta,
            "anovigente": anovigente,
            "meta_informada": meta_informada,
            "meta_encontrada": None,
            "metas_encontradas_codvend": 0,
            "action": "criar",
            "error": None,
        }

        if meta_informada:
            meta_row = self.repository.get_meta_by_id(int(meta_informada))
            if not meta_row:
                result["action"] = "erro"
                result["error"] = f"META informada não encontrada em AD_METVEND: {meta_informada}."
            elif int(meta_row["CODVEND"]) != codvend:
                result["action"] = "erro"
                result["error"] = (
                    f"META {meta_informada} pertence ao vendedor {meta_row['CODVEND']}, "
                    f"diferente do CODVEND informado {codvend}."
                )
            else:
                result["meta_encontrada"] = str(meta_row["META"])
                result["metas_encontradas_codvend"] = 1
                result["action"] = "reutilizar_meta_informada"
            resolution_cache[cache_key] = result
            return result

        metas = self.repository.list_metas_by_codvend(codvend)
        result["metas_encontradas_codvend"] = len(metas)
        if len(metas) == 1:
            result["meta_encontrada"] = str(metas[0]["META"])
            result["action"] = "reutilizar_meta_existente"
        elif len(metas) > 1:
            result["action"] = "erro"
            result["error"] = "Existem múltiplas metas para este vendedor. Informe a coluna META na planilha."

        resolution_cache[cache_key] = result
        return result

    def build_preview(self, validation_result: SpreadsheetValidationResult) -> ImportPreview:
        preview = ImportPreview(issues=list(validation_result.issues))
        if not validation_result.is_valid:
            return preview

        df = validation_result.normalized_dataframe.copy()
        df["PREVIEW_STATUS"] = "PRONTO"
        df["PREVIEW_MESSAGE"] = ""
        df["META_INFORMADA"] = df["META"].map(self._normalize_optional_meta) if "META" in df.columns else None
        df["META_USADA"] = None
        df["META_CRIADA"] = None
        df["ANOVIGENTE_PLANILHA"] = df["ANOVIGENTE"] if "ANOVIGENTE" in df.columns else None
        df["ANOVIGENTE_PAYLOAD"] = None
        df["FIELD_ANO_DETALHE_API"] = self.settings.sankhya.field_ano_detalhe_api or ""
        df["VIGMETINI_PLANILHA"] = df["VIGMETINI"] if "VIGMETINI" in df.columns else None
        df["VIGMETINI_PAYLOAD"] = None
        df["VIGMETINI_API_MODE"] = self.settings.sankhya.vigmetini_api_mode
        df["QTDMETA_PLANILHA"] = df["QDTMETA"] if "QDTMETA" in df.columns else None
        df["QTDMETA_PAYLOAD"] = None
        df["FIELD_QTD_META_API"] = self.settings.sankhya.field_qtd_meta_api or ""
        df["QTDPROMO_PLANILHA"] = df["QTDPROMO"] if "QTDPROMO" in df.columns else None
        df["QTDPROMO_PAYLOAD"] = None
        df["FIELD_QTDPROMO_API"] = self.settings.sankhya.field_qtdpromo_api or ""
        df["INCLUIR_QTDPROMO"] = self.settings.sankhya.incluir_qtdpromo
        df["QTD_METAS_VENDEDOR"] = 0
        df["ACAO_MATRIZ"] = ""
        df["CHAMOU_CREATE_META"] = "NAO"
        df["DUPLICIDADE_DETALHE"] = ""
        df["PAYLOAD_PREVIA"] = ""
        preview.total_rows = len(df)

        vendor_cache: dict[int, bool] = {}
        group_cache: dict[int, bool] = {}
        resolution_cache: dict[tuple[int, str | None], dict[str, object]] = {}

        for idx, row in df.iterrows():
            codvend = int(row["CODVEND"])
            codgruprod = int(row["CODGRUPROD"])

            try:
                if codvend not in vendor_cache:
                    vendor_cache[codvend] = self.repository.get_vendedor(codvend) is not None
            except SankhyaAPIError as exc:
                preview.issues.append(
                    ValidationIssue("error", str(exc), int(row["ROW_NUMBER"]), "CODVEND")
                )
                df.loc[idx, "PREVIEW_STATUS"] = "ERRO"
                df.loc[idx, "PREVIEW_MESSAGE"] = str(exc)
                continue

            if not vendor_cache[codvend]:
                preview.issues.append(
                    ValidationIssue(
                        "error",
                        f"Vendedor não encontrado ou inativo: {codvend}.",
                        int(row["ROW_NUMBER"]),
                        "CODVEND",
                    )
                )
                df.loc[idx, "PREVIEW_STATUS"] = "ERRO"
                df.loc[idx, "PREVIEW_MESSAGE"] = "Vendedor não encontrado ou inativo."

            try:
                if codgruprod not in group_cache:
                    group_cache[codgruprod] = self.repository.get_grupo_produto(codgruprod) is not None
            except SankhyaAPIError as exc:
                preview.issues.append(
                    ValidationIssue("error", str(exc), int(row["ROW_NUMBER"]), "CODGRUPROD")
                )
                df.loc[idx, "PREVIEW_STATUS"] = "ERRO"
                df.loc[idx, "PREVIEW_MESSAGE"] = str(exc)
                continue

            if not group_cache[codgruprod]:
                preview.issues.append(
                    ValidationIssue(
                        "error",
                        f"Grupo de produto não encontrado: {codgruprod}.",
                        int(row["ROW_NUMBER"]),
                        "CODGRUPROD",
                    )
                )
                df.loc[idx, "PREVIEW_STATUS"] = "ERRO"
                current_message = str(df.loc[idx, "PREVIEW_MESSAGE"] or "").strip()
                df.loc[idx, "PREVIEW_MESSAGE"] = f"{current_message} Grupo de produto não encontrado.".strip()

        if not preview.is_valid:
            preview.preview_rows = df
            return preview

        grouped = df.groupby(["CODVEND", "DESCRMETA", "ANOVIGENTE", "META_INFORMADA"], dropna=False)
        first_test_registered = False
        for (codvend, descrmeta, anovigente, _meta_group), group_df in grouped:
            sample_row = group_df.iloc[0]
            resolution = self._resolve_matrix_for_row(sample_row, resolution_cache)
            meta_code = resolution["meta_encontrada"]
            meta_informada = resolution["meta_informada"]
            metas_encontradas_codvend = int(resolution["metas_encontradas_codvend"])
            action = str(resolution["action"])

            if action.startswith("reutilizar"):
                preview.metas_to_reuse += 1
            elif action == "criar":
                preview.metas_to_create += 1

            preview.groups.append(
                PreviewGroup(
                    int(codvend),
                    str(descrmeta),
                    int(anovigente),
                    str(meta_informada) if meta_informada else None,
                    str(meta_code) if meta_code else None,
                    metas_encontradas_codvend,
                    action,
                    len(group_df),
                )
            )

            if not first_test_registered and len(group_df) > 0:
                preview.detalhe_field_tests = self.repository.test_detalhe_field_names(
                    meta_code or 1,
                    group_df.iloc[0].to_dict(),
                )
                first_test_registered = True

            for idx, row in group_df.iterrows():
                df.loc[idx, "META_INFORMADA"] = str(meta_informada) if meta_informada else None
                df.loc[idx, "META_USADA"] = str(meta_code) if meta_code else None
                df.loc[idx, "QTD_METAS_VENDEDOR"] = metas_encontradas_codvend
                df.loc[idx, "ACAO_MATRIZ"] = action

                if action == "erro":
                    message = str(resolution["error"] or "Não foi possível resolver a meta matriz.")
                    df.loc[idx, "PREVIEW_STATUS"] = "ERRO"
                    df.loc[idx, "PREVIEW_MESSAGE"] = message
                    df.loc[idx, "DUPLICIDADE_DETALHE"] = "NAO"
                    preview.issues.append(
                        ValidationIssue("error", message, int(row["ROW_NUMBER"]), "META")
                    )
                    continue

                if meta_informada and str(meta_code) != str(meta_informada):
                    message = "Erro de lógica: META usada difere da META informada."
                    df.loc[idx, "PREVIEW_STATUS"] = "ERRO"
                    df.loc[idx, "PREVIEW_MESSAGE"] = message
                    preview.issues.append(
                        ValidationIssue("error", message, int(row["ROW_NUMBER"]), "META")
                    )
                    continue

                duplicate = False
                if meta_code:
                    duplicate = self.repository.find_detalhe_duplicate(
                        meta_code,
                        int(row["CODGRUPROD"]),
                        int(row["ANOVIGENTE"]),
                        row["VIGMETINI"],
                    ) is not None

                if duplicate:
                    preview.duplicates_found += 1
                    df.loc[idx, "PREVIEW_STATUS"] = "DUPLICADO"
                    df.loc[idx, "DUPLICIDADE_DETALHE"] = "SIM"
                    if action == "reutilizar_meta_informada":
                        df.loc[idx, "PREVIEW_MESSAGE"] = "Será reutilizada a META informada na planilha. O detalhe já existe no Sankhya."
                    else:
                        df.loc[idx, "PREVIEW_MESSAGE"] = "Detalhe já existe no Sankhya."
                else:
                    preview.details_to_insert += 1
                    df.loc[idx, "PREVIEW_STATUS"] = "PRONTO"
                    df.loc[idx, "DUPLICIDADE_DETALHE"] = "NAO"
                    if action == "reutilizar_meta_informada":
                        df.loc[idx, "PREVIEW_MESSAGE"] = "Será reutilizada a META informada na planilha."
                    elif action == "reutilizar_meta_existente":
                        df.loc[idx, "PREVIEW_MESSAGE"] = "Será reutilizada a META existente para o vendedor."
                    else:
                        df.loc[idx, "PREVIEW_MESSAGE"] = "Será criada meta matriz e detalhe."

                try:
                    payload_preview = self.repository.build_detalhe_payload(
                        meta_code if meta_code else "__META_PENDENTE__",
                        row.to_dict(),
                    )
                    df.loc[idx, "PAYLOAD_PREVIA"] = json.dumps(payload_preview, ensure_ascii=False, default=str)
                    df.loc[idx, "VIGMETINI_PAYLOAD"] = payload_preview.get("VIGMETINI")
                    df.loc[idx, "ANOVIGENTE_PAYLOAD"] = payload_preview.get(self.settings.sankhya.field_ano_detalhe_api or "", None)
                    df.loc[idx, "QTDMETA_PAYLOAD"] = payload_preview.get(self.settings.sankhya.field_qtd_meta_api or "", None)
                    df.loc[idx, "QTDPROMO_PAYLOAD"] = payload_preview.get(self.settings.sankhya.field_qtdpromo_api or "", None)
                except Exception:
                    df.loc[idx, "PAYLOAD_PREVIA"] = ""

        preview.preview_rows = df
        return preview

    def execute_import(
        self,
        preview: ImportPreview,
        validation_result: SpreadsheetValidationResult,
    ) -> ImportExecutionResult:
        df = preview.preview_rows.copy() if not preview.preview_rows.empty else validation_result.normalized_dataframe.copy()
        df["STATUS_FINAL"] = "PENDENTE"
        df["MENSAGEM_FINAL"] = ""
        df["META_RESULTADO"] = None
        if "META_INFORMADA" not in df.columns:
            df["META_INFORMADA"] = df["META"].map(self._normalize_optional_meta) if "META" in df.columns else None
        if "META_USADA" not in df.columns:
            df["META_USADA"] = None
        if "META_CRIADA" not in df.columns:
            df["META_CRIADA"] = None
        if "ANOVIGENTE_PLANILHA" not in df.columns:
            df["ANOVIGENTE_PLANILHA"] = df["ANOVIGENTE"] if "ANOVIGENTE" in df.columns else None
        if "ANOVIGENTE_PAYLOAD" not in df.columns:
            df["ANOVIGENTE_PAYLOAD"] = None
        if "FIELD_ANO_DETALHE_API" not in df.columns:
            df["FIELD_ANO_DETALHE_API"] = self.settings.sankhya.field_ano_detalhe_api or ""
        if "VIGMETINI_PLANILHA" not in df.columns:
            df["VIGMETINI_PLANILHA"] = df["VIGMETINI"] if "VIGMETINI" in df.columns else None
        if "VIGMETINI_PAYLOAD" not in df.columns:
            df["VIGMETINI_PAYLOAD"] = None
        if "VIGMETINI_API_MODE" not in df.columns:
            df["VIGMETINI_API_MODE"] = self.settings.sankhya.vigmetini_api_mode
        if "QTDMETA_PLANILHA" not in df.columns:
            df["QTDMETA_PLANILHA"] = df["QDTMETA"] if "QDTMETA" in df.columns else None
        if "QTDMETA_PAYLOAD" not in df.columns:
            df["QTDMETA_PAYLOAD"] = None
        if "FIELD_QTD_META_API" not in df.columns:
            df["FIELD_QTD_META_API"] = self.settings.sankhya.field_qtd_meta_api or ""
        if "QTDPROMO_PLANILHA" not in df.columns:
            df["QTDPROMO_PLANILHA"] = df["QTDPROMO"] if "QTDPROMO" in df.columns else None
        if "QTDPROMO_PAYLOAD" not in df.columns:
            df["QTDPROMO_PAYLOAD"] = None
        if "FIELD_QTDPROMO_API" not in df.columns:
            df["FIELD_QTDPROMO_API"] = self.settings.sankhya.field_qtdpromo_api or ""
        if "INCLUIR_QTDPROMO" not in df.columns:
            df["INCLUIR_QTDPROMO"] = self.settings.sankhya.incluir_qtdpromo
        if "QTD_METAS_VENDEDOR" not in df.columns:
            df["QTD_METAS_VENDEDOR"] = 0
        if "ACAO_MATRIZ" not in df.columns:
            df["ACAO_MATRIZ"] = ""
        if "CHAMOU_CREATE_META" not in df.columns:
            df["CHAMOU_CREATE_META"] = "NAO"
        df["CODDET_RESULTADO"] = None
        df["CAMPO_GRUPO_SQL"] = self.settings.sankhya.field_grupo_detalhe_sql
        df["CAMPO_GRUPO_API"] = self.settings.sankhya.field_grupo_detalhe_api
        df["ENTIDADE_DETALHE"] = self.settings.sankhya.entity_meta_detalhe
        df["SQL_EXECUTADO"] = ""
        if "PAYLOAD_PREVIA" not in df.columns:
            df["PAYLOAD_PREVIA"] = ""
        df["PAYLOAD_DETALHE"] = ""
        df["RESPOSTA_API"] = ""

        if not preview.is_valid:
            return ImportExecutionResult(
                False,
                df,
                0,
                0,
                [],
                [],
                ["A validação contém erros e a gravação foi bloqueada."],
            )

        created_metas: list[str] = []
        reused_metas: list[str] = []
        inserted_details = 0
        ignored_details = 0
        errors: list[str] = []
        resolution_cache: dict[tuple[int, str | None], dict[str, object]] = {}
        created_meta_cache: dict[tuple[int, str | None], str] = {}

        grouped = df.groupby(["CODVEND", "DESCRMETA", "ANOVIGENTE", "META_INFORMADA"], dropna=False)
        for (codvend, descrmeta, anovigente, _meta_group), group_df in grouped:
            sample_row = group_df.iloc[0]
            resolution = self._resolve_matrix_for_row(sample_row, resolution_cache)
            cache_key = (int(codvend), self._normalize_optional_meta(sample_row.get("META")))
            meta_value = str(resolution["meta_encontrada"]) if resolution.get("meta_encontrada") else None
            meta_informada = self._normalize_optional_meta(sample_row.get("META"))

            if resolution.get("action") == "erro":
                message = str(resolution.get("error") or "Não foi possível resolver a meta matriz.")
                errors.append(message)
                for idx in group_df.index:
                    df.loc[idx, "STATUS_FINAL"] = "ERRO"
                    df.loc[idx, "MENSAGEM_FINAL"] = message
                    df.loc[idx, "META_INFORMADA"] = self._normalize_optional_meta(df.loc[idx, "META"])
                    df.loc[idx, "QTD_METAS_VENDEDOR"] = resolution.get("metas_encontradas_codvend", 0)
                    df.loc[idx, "ACAO_MATRIZ"] = "erro"
                continue

            if meta_informada and str(meta_value) != str(meta_informada):
                message = "Erro de lógica: META informada difere da META resolvida. Gravação bloqueada."
                errors.append(message)
                for idx in group_df.index:
                    df.loc[idx, "STATUS_FINAL"] = "ERRO"
                    df.loc[idx, "MENSAGEM_FINAL"] = message
                    df.loc[idx, "META_INFORMADA"] = meta_informada
                    df.loc[idx, "META_USADA"] = meta_value
                    df.loc[idx, "ACAO_MATRIZ"] = "erro_logica_meta"
                continue

            if meta_value:
                reused_metas.append(meta_value)
            else:
                if meta_informada:
                    message = "Erro de lógica: META informada presente e create_meta seria chamado."
                    errors.append(message)
                    for idx in group_df.index:
                        df.loc[idx, "STATUS_FINAL"] = "ERRO"
                        df.loc[idx, "MENSAGEM_FINAL"] = message
                        df.loc[idx, "META_INFORMADA"] = meta_informada
                        df.loc[idx, "META_USADA"] = meta_value
                        df.loc[idx, "CHAMOU_CREATE_META"] = "SIM"
                    continue
                if cache_key in created_meta_cache:
                    meta_value = created_meta_cache[cache_key]
                else:
                    try:
                        for idx in group_df.index:
                            df.loc[idx, "CHAMOU_CREATE_META"] = "SIM"
                        meta_value = self.repository.create_meta(int(codvend), str(descrmeta), int(anovigente))
                        created_metas.append(meta_value)
                        created_meta_cache[cache_key] = meta_value
                        for idx in group_df.index:
                            df.loc[idx, "META_CRIADA"] = meta_value
                    except Exception as exc:
                        errors.append(str(exc))
                        for idx in group_df.index:
                            df.loc[idx, "STATUS_FINAL"] = "ERRO"
                            df.loc[idx, "MENSAGEM_FINAL"] = f"Falha ao criar meta matriz: {exc}"
                            if isinstance(exc, SankhyaAPIError):
                                df.loc[idx, "SQL_EXECUTADO"] = exc.sql or ""
                                df.loc[idx, "RESPOSTA_API"] = self.api.summarize_response(exc.response or exc.raw_response)
                        continue

            for idx, row in group_df.iterrows():
                df.loc[idx, "META_INFORMADA"] = self._normalize_optional_meta(row.get("META"))
                df.loc[idx, "META_USADA"] = meta_value
                df.loc[idx, "QTD_METAS_VENDEDOR"] = resolution.get("metas_encontradas_codvend", 0)
                df.loc[idx, "ACAO_MATRIZ"] = str(resolution.get("action"))
                try:
                    payload = self.repository.build_detalhe_payload(meta_value, row.to_dict())
                    df.loc[idx, "PAYLOAD_DETALHE"] = json.dumps(payload, ensure_ascii=False, default=str)
                    df.loc[idx, "VIGMETINI_PAYLOAD"] = payload.get("VIGMETINI")
                    df.loc[idx, "ANOVIGENTE_PAYLOAD"] = payload.get(self.settings.sankhya.field_ano_detalhe_api or "", None)
                    df.loc[idx, "QTDMETA_PAYLOAD"] = payload.get(self.settings.sankhya.field_qtd_meta_api or "", None)
                    df.loc[idx, "QTDPROMO_PAYLOAD"] = payload.get(self.settings.sankhya.field_qtdpromo_api or "", None)
                except Exception:
                    pass

                if str(df.loc[idx, "PREVIEW_STATUS"]) == "DUPLICADO":
                    ignored_details += 1
                    df.loc[idx, "STATUS_FINAL"] = "IGNORADO"
                    df.loc[idx, "MENSAGEM_FINAL"] = "Detalhe já existe no Sankhya."
                    df.loc[idx, "META_RESULTADO"] = meta_value
                    df.loc[idx, "SQL_EXECUTADO"] = self.repository.build_detalhe_duplicate_sql(
                        meta_value,
                        int(row["CODGRUPROD"]),
                        int(row["ANOVIGENTE"]),
                        row["VIGMETINI"],
                    )
                    continue

                try:
                    response, payload = self.repository.create_detalhe(meta_value, row.to_dict())
                    inserted_details += 1
                    df.loc[idx, "STATUS_FINAL"] = "INSERIDO"
                    df.loc[idx, "MENSAGEM_FINAL"] = "Detalhe gravado com sucesso."
                    df.loc[idx, "META_RESULTADO"] = meta_value
                    df.loc[idx, "PAYLOAD_DETALHE"] = json.dumps(payload, ensure_ascii=False, default=str)
                    df.loc[idx, "RESPOSTA_API"] = self.api.summarize_response(response)
                    try:
                        df.loc[idx, "CODDET_RESULTADO"] = response["responseBody"]["localFields"]["CODDET"]["$"]
                    except Exception:
                        pass
                except Exception as exc:
                    errors.append(str(exc))
                    df.loc[idx, "STATUS_FINAL"] = "ERRO"
                    df.loc[idx, "MENSAGEM_FINAL"] = str(exc)
                    df.loc[idx, "META_RESULTADO"] = meta_value
                    if isinstance(exc, SankhyaAPIError):
                        df.loc[idx, "SQL_EXECUTADO"] = exc.sql or ""
                        df.loc[idx, "RESPOSTA_API"] = self.api.summarize_response(exc.response or exc.raw_response)

        output_file = self._export_status_file(df)
        return ImportExecutionResult(
            inserted_details > 0 and not errors,
            df,
            inserted_details,
            ignored_details,
            created_metas,
            reused_metas,
            errors,
            output_file,
        )

    def _export_status_file(self, dataframe: pd.DataFrame) -> Path:
        path = self.settings.output_dir / f"retorno_importacao_metas_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        dataframe.to_excel(path, index=False)
        return path
