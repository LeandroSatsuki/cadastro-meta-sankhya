from __future__ import annotations

import json
from io import BytesIO
import logging
from pathlib import Path

import pandas as pd
import streamlit as st

from config import load_settings, settings_dict
from sankhya_api import SankhyaAPI, SankhyaAPIError
from service import MetaImportService
from template_excel import generate_template_bytes
from validators import load_excel_file, validate_spreadsheet


def configure_logging(log_file: Path) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[logging.FileHandler(log_file, encoding="utf-8")],
        force=True,
    )


def render_issues(issues) -> None:
    if not issues:
        st.success("Nenhum erro de validação encontrado.")
        return
    for issue in issues:
        prefix = f"Linha {issue.row_number} - " if issue.row_number else ""
        text = f"{prefix}{issue.message}"
        if issue.severity == "error":
            st.error(text)
        else:
            st.warning(text)


def build_diagnostic_excel_bytes(
    baseline_rows: list[dict[str, object]],
    diagnostic_rows: list[dict[str, object]],
) -> bytes:
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        pd.DataFrame(baseline_rows).to_excel(writer, index=False, sheet_name="baseline_ad_detmet")
        pd.DataFrame(diagnostic_rows).to_excel(writer, index=False, sheet_name="diagnostico_campos")
    buffer.seek(0)
    return buffer.read()


def build_qtdpromo_diagnostic_excel_bytes(
    metadata_attempts: list[dict[str, object]],
    highlighted_rows: list[dict[str, object]],
    base_rows: list[dict[str, object]],
    candidate_rows: list[dict[str, object]],
    candidate_rows_by_meta: list[dict[str, object]],
) -> bytes:
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        pd.DataFrame(metadata_attempts).to_excel(writer, index=False, sheet_name="metadados_ad_detmet")
        pd.DataFrame(highlighted_rows).to_excel(writer, index=False, sheet_name="campos_destacados")
        pd.DataFrame(base_rows).to_excel(writer, index=False, sheet_name="registros_base")
        pd.DataFrame(candidate_rows).to_excel(writer, index=False, sheet_name="candidatos_qtdpromo")
        pd.DataFrame(candidate_rows_by_meta).to_excel(writer, index=False, sheet_name="candidatos_por_meta")
    buffer.seek(0)
    return buffer.read()


def build_group_diagnostic_excel_bytes(candidate_rows: list[dict[str, object]]) -> bytes:
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        pd.DataFrame(candidate_rows).to_excel(writer, index=False, sheet_name="grupo_ad_detmet")
    buffer.seek(0)
    return buffer.read()


def main() -> None:
    settings = load_settings()
    configure_logging(settings.logs_dir / "app.log")
    st.set_page_config(page_title="Importador de Metas Sankhya", layout="wide")

    st.title("Importador de Metas Comerciais via Sankhya API")
    st.caption(
        "Fluxo via SankhyaClient, sem Oracle direto: autenticação, validação, prévia e gravação nas entidades customizadas."
    )

    api = SankhyaAPI(settings)
    service = MetaImportService(settings, api)

    with st.sidebar:
        st.header("Configuração")
        st.json(settings_dict(settings), expanded=False)
        st.download_button(
            "Baixar modelo Excel",
            data=generate_template_bytes(),
            file_name="modelo_importacao_metas.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    st.subheader("1. Conexão com Sankhya")
    if st.button("Testar conexão", type="primary"):
        try:
            connection_info = api.test_connection()
            st.session_state["connection_ok"] = True
            st.success(f"Conexão validada. Data do servidor: {connection_info.get('DATA_ATUAL')}")
        except Exception as exc:
            st.session_state["connection_ok"] = False
            st.error(str(exc))

    connection_ok = bool(st.session_state.get("connection_ok"))
    if connection_ok:
        st.success("Conexão pronta para validação e gravação.")
    else:
        st.warning("Valide a conexão antes de gravar no Sankhya.")

    st.subheader("1.1 Diagnóstico")
    meta_diagnostico_qtdpromo = st.number_input(
        "META para diagnóstico manual de promotores",
        min_value=1,
        value=19,
        step=1,
        disabled=not connection_ok,
    )
    if st.button("Consultar registros reais do Sankhya", disabled=not connection_ok):
        diagnostics_queries = {
            "AD_METVEND - primeiros 20": """
                SELECT META, CODVEND, DESCRMETA
                FROM AD_METVEND
                WHERE ROWNUM <= 20
            """,
            "AD_DETMET - primeiros 20": """
                SELECT META, CODDET, CODGRUPOPROD, ANOVIGENTE, VIGMETINI, NOMEPARC, VLRMET1, QTDMETA, DESCRMET
                FROM AD_DETMET
                WHERE ROWNUM <= 20
            """,
            "AD_DETMET - META 21": """
                SELECT META, CODDET, CODGRUPOPROD, ANOVIGENTE, VIGMETINI, NOMEPARC, VLRMET1, QTDMETA, DESCRMET
                FROM AD_DETMET
                WHERE META = 21
            """,
        }
        diagnostic_results: dict[str, pd.DataFrame | str] = {}
        for label, sql in diagnostics_queries.items():
            try:
                rows = api.client.execute_query(sql)
                if rows is None:
                    diagnostic_results[label] = "Consulta sem linhas retornadas."
                elif hasattr(rows, "empty") and bool(rows.empty):
                    diagnostic_results[label] = "Consulta sem linhas retornadas."
                elif isinstance(rows, (list, tuple)) and len(rows) == 0:
                    diagnostic_results[label] = "Consulta sem linhas retornadas."
                elif isinstance(rows, dict):
                    diagnostic_results[label] = pd.DataFrame(
                        rows.get("rows") or rows.get("result") or rows.get("data") or []
                    )
                else:
                    diagnostic_results[label] = pd.DataFrame(rows)
            except Exception as exc:
                diagnostic_results[label] = str(exc)
        st.session_state["diagnostic_results"] = diagnostic_results

    if st.button("Diagnosticar campos AD_DETMET", disabled=not connection_ok):
        baseline_sql = """
            SELECT META, CODDET, CODGRUPOPROD, ANOVIGENTE, VIGMETINI, NOMEPARC, VLRMET1, DESCRMET
            FROM AD_DETMET
            WHERE META = 19
        """
        ano_candidates = ["ANOVIGENTE", "ANO", "ANO_VIGENTE", "VIGANO", "ANOMETA"]
        qtd_meta_candidates = [
            "QDTMETA",
            "QTDMETA",
            "QTD_META",
            "QUANTMETA",
            "QUANTIDADEMETA",
            "QTDUNIDADE",
            "QTDUNIDPADRAO",
        ]
        qtd_promo_candidates = [
            "QTDPROMO",
            "QDTPROMO",
            "QTDPROM",
            "QTD_PROMO",
            "QTDPROMOTOR",
            "QTDPROMOTORES",
            "QTDPROMOVENDA",
            "QTD_PROMOTORES",
        ]

        baseline_rows: list[dict[str, object]] = []
        diagnostic_rows: list[dict[str, object]] = []

        try:
            baseline_rows = service.repository.run_select_allow_empty(baseline_sql)
            st.session_state["ad_detmet_baseline"] = baseline_rows
        except Exception as exc:
            st.session_state["ad_detmet_baseline_error"] = str(exc)
            baseline_rows = []

        for field_name in ano_candidates:
            diagnostic_rows.append(service.repository.diagnose_ad_detmet_field(19, field_name, "ANO"))
        for field_name in qtd_meta_candidates:
            diagnostic_rows.append(service.repository.diagnose_ad_detmet_field(19, field_name, "QTD_META"))
        for field_name in qtd_promo_candidates:
            diagnostic_rows.append(service.repository.diagnose_ad_detmet_field(19, field_name, "QTD_PROMO"))

        st.session_state["ad_detmet_field_diagnostics"] = diagnostic_rows

        excel_bytes = build_diagnostic_excel_bytes(baseline_rows, diagnostic_rows)
        diagnostic_file = settings.output_dir / "diagnostico_ad_detmet.xlsx"
        diagnostic_file.write_bytes(excel_bytes)
        st.session_state["ad_detmet_diagnostic_file"] = diagnostic_file

    if st.button("Diagnosticar Quantidade de Promotores", disabled=not connection_ok):
        metadata_queries = [
            (
                "USER_TAB_COLUMNS",
                """
                SELECT COLUMN_NAME, DATA_TYPE, DATA_LENGTH, DATA_PRECISION, DATA_SCALE
                FROM USER_TAB_COLUMNS
                WHERE TABLE_NAME = 'AD_DETMET'
                ORDER BY COLUMN_ID
                """,
            ),
            (
                "ALL_TAB_COLUMNS",
                """
                SELECT COLUMN_NAME, DATA_TYPE, DATA_LENGTH, DATA_PRECISION, DATA_SCALE
                FROM ALL_TAB_COLUMNS
                WHERE TABLE_NAME = 'AD_DETMET'
                ORDER BY COLUMN_ID
                """,
            ),
        ]
        qtdpromo_candidates = [
            "QTDROMO",
            "QTDPROMO",
            "QDTPROMO",
            "QTDPROM",
            "QTDPROMOT",
            "QTDPROMOTOR",
            "QTDPROMOTORES",
            "QTDPROMVENDA",
            "QTDPROMOVENDA",
            "QTD_PROMO",
            "QTD_PROMOTOR",
            "QTD_PROMOTORES",
            "QTD_PROMO_VENDA",
            "QTD_PROMOTORES_VENDA",
            "QTPROMO",
            "QTPROMOTOR",
            "QTPROMOTORES",
            "QUANTPROMO",
            "QUANTPROMOTOR",
            "QUANTPROMOTORES",
            "QUANTIDADEPROMO",
            "QUANTIDADE_PROMO",
            "QUANTIDADE_PROMOTORES",
            "NUMPROMO",
            "NUMPROMOTOR",
            "NUMPROMOTORES",
        ]

        metadata_attempts: list[dict[str, object]] = []
        metadata_rows_all: list[dict[str, object]] = []
        for label, sql in metadata_queries:
            result = service.repository.diagnose_query(sql)
            metadata_attempts.append(
                {
                    "fonte": label,
                    "status": result["status"],
                    "mensagem_erro": result["mensagem_erro"],
                    "amostra": json.dumps(result["rows"][:10], ensure_ascii=False, default=str),
                    "sql": result["sql"],
                }
            )
            if result["status"] == "OK" and result["rows"] and not metadata_rows_all:
                metadata_rows_all = list(result["rows"])

        metadata_highlighted = [
            row
            for row in metadata_rows_all
            if any(
                token in str(row.get("COLUMN_NAME", "")).upper()
                for token in ["PROM", "PROMO", "PROMOTOR", "QTD", "QUANT", "QT", "VENDA"]
            )
        ]

        registros_base: list[dict[str, object]] = []
        base_queries = [
            (
                "base_50",
                """
                SELECT META, CODDET, CODGRUPOPROD, ANOVIGENTE, VIGMETINI, NOMEPARC, VLRMET1, QTDMETA, DESCRMET
                FROM AD_DETMET
                WHERE ROWNUM <= 50
                """,
            ),
            (
                "base_meta",
                f"""
                SELECT META, CODDET, CODGRUPOPROD, ANOVIGENTE, VIGMETINI, NOMEPARC, VLRMET1, QTDMETA, DESCRMET
                FROM AD_DETMET
                WHERE META = {int(meta_diagnostico_qtdpromo)}
                """,
            ),
        ]
        for label, sql in base_queries:
            result = service.repository.diagnose_query(sql)
            registros_base.append(
                {
                    "campo_testado": label,
                    "status": result["status"] if result["status"] != "OK" else ("INCONCLUSIVO_SEM_AMOSTRA" if not result["rows"] else "FUNCIONOU_COM_VALOR"),
                    "mensagem_erro": result["mensagem_erro"],
                    "amostra_retornada": json.dumps(result["rows"][:10], ensure_ascii=False, default=str),
                    "sql_executado": result["sql"],
                }
            )

        candidate_rows = [
            service.repository.diagnose_qtdpromo_candidate(field_name)
            for field_name in qtdpromo_candidates
        ]
        candidate_rows = [
            {
                "campo_testado": row["campo_testado"],
                "status": row["status"],
                "mensagem_erro": row["mensagem_erro"],
                "amostra_retornada": row["amostra"],
                "sql_executado": row["sql"],
            }
            for row in candidate_rows
        ]

        candidate_rows_by_meta = [
            service.repository.diagnose_candidate_field(
                field_name=field_name,
                table_name="AD_DETMET",
                select_prefix="SELECT META, CODDET",
                meta_filter=int(meta_diagnostico_qtdpromo),
                prefer_not_null=True,
            )
            for field_name in qtdpromo_candidates
        ]
        candidate_rows_by_meta = [
            {
                "campo_testado": row["campo_testado"],
                "status": row["status"],
                "mensagem_erro": row["mensagem_erro"],
                "amostra_retornada": row["amostra"],
                "sql_executado": row["sql"],
            }
            for row in candidate_rows_by_meta
        ]

        st.session_state["ad_detmet_metadata_attempts"] = metadata_attempts
        st.session_state["ad_detmet_metadata_rows"] = metadata_rows_all
        st.session_state["ad_detmet_metadata_highlighted"] = metadata_highlighted
        st.session_state["ad_detmet_registros_base"] = registros_base
        st.session_state["ad_detmet_qtdpromo_candidates"] = candidate_rows
        st.session_state["ad_detmet_qtdpromo_candidates_by_meta"] = candidate_rows_by_meta

        excel_bytes = build_qtdpromo_diagnostic_excel_bytes(
            metadata_attempts,
            metadata_highlighted,
            registros_base,
            candidate_rows,
            candidate_rows_by_meta,
        )
        diagnostic_file = settings.output_dir / "diagnostico_qtdpromo_campos.xlsx"
        diagnostic_file.write_bytes(excel_bytes)
        st.session_state["ad_detmet_qtdpromo_diagnostic_file"] = diagnostic_file

    if st.button("Diagnosticar campo de grupo AD_DETMET", disabled=not connection_ok):
        group_candidates = [
            "CODGRUPROD",
            "CODGRUPOPROD",
            "CODGRUPO",
            "GRUPOPROD",
            "GRUPROD",
            "CODGRUMETA",
            "CODGRUPOMETA",
            "CODGRUPRODMETA",
            "CODGRUPOPRODMETA",
        ]
        candidate_rows = [
            service.repository.diagnose_group_field_candidate(field_name)
            for field_name in group_candidates
        ]
        st.session_state["ad_detmet_group_candidates"] = candidate_rows
        excel_bytes = build_group_diagnostic_excel_bytes(candidate_rows)
        diagnostic_file = settings.output_dir / "diagnostico_grupo_ad_detmet.xlsx"
        diagnostic_file.write_bytes(excel_bytes)
        st.session_state["ad_detmet_group_diagnostic_file"] = diagnostic_file

    diagnostic_results = st.session_state.get("diagnostic_results")
    if diagnostic_results:
        for label, content in diagnostic_results.items():
            st.write(label)
            if isinstance(content, pd.DataFrame):
                st.dataframe(content, use_container_width=True)
            else:
                st.info(str(content))

    baseline_error = st.session_state.get("ad_detmet_baseline_error")
    if baseline_error:
        st.error(f"Erro no baseline de AD_DETMET: {baseline_error}")

    baseline_rows = st.session_state.get("ad_detmet_baseline")
    if baseline_rows is not None:
        st.write("AD_DETMET real para META = 19")
        st.dataframe(pd.DataFrame(baseline_rows), use_container_width=True)

    ad_detmet_field_diagnostics = st.session_state.get("ad_detmet_field_diagnostics")
    if ad_detmet_field_diagnostics:
        st.write("Diagnóstico de campos candidatos em AD_DETMET")
        st.dataframe(pd.DataFrame(ad_detmet_field_diagnostics), use_container_width=True)
        diagnostic_file = st.session_state.get("ad_detmet_diagnostic_file")
        if diagnostic_file and diagnostic_file.exists():
            st.download_button(
                "Baixar Excel de diagnóstico AD_DETMET",
                data=diagnostic_file.read_bytes(),
                file_name=diagnostic_file.name,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

    metadata_attempts = st.session_state.get("ad_detmet_metadata_attempts")
    if metadata_attempts:
        st.write("Tentativas de metadados para AD_DETMET")
        st.dataframe(pd.DataFrame(metadata_attempts), use_container_width=True)

    metadata_rows = st.session_state.get("ad_detmet_metadata_rows")
    if metadata_rows:
        st.write("Campos reais encontrados em AD_DETMET")
        st.dataframe(pd.DataFrame(metadata_rows), use_container_width=True)

    metadata_highlighted = st.session_state.get("ad_detmet_metadata_highlighted")
    if metadata_highlighted:
        st.write("Campos destacados por similaridade com Promotores")
        st.dataframe(pd.DataFrame(metadata_highlighted), use_container_width=True)

    registros_base = st.session_state.get("ad_detmet_registros_base")
    if registros_base:
        st.write("Registros base para conferência")
        st.dataframe(pd.DataFrame(registros_base), use_container_width=True)

    qtdpromo_candidates = st.session_state.get("ad_detmet_qtdpromo_candidates")
    if qtdpromo_candidates:
        st.write("Diagnóstico dos candidatos para Quantidade de Promotores")
        order_map = {
            "FUNCIONOU_COM_VALOR": 0,
            "FUNCIONOU_SEM_VALOR": 1,
            "INCONCLUSIVO_SEM_AMOSTRA": 2,
            "ERRO": 3,
        }
        qtdpromo_df = pd.DataFrame(qtdpromo_candidates)
        if not qtdpromo_df.empty and "status" in qtdpromo_df.columns:
            qtdpromo_df["_ordem"] = qtdpromo_df["status"].map(order_map).fillna(99)
            qtdpromo_df = qtdpromo_df.sort_values(["_ordem", "campo_testado"]).drop(columns=["_ordem"])
        st.dataframe(qtdpromo_df, use_container_width=True)
        qtdpromo_by_meta = st.session_state.get("ad_detmet_qtdpromo_candidates_by_meta")
        if qtdpromo_by_meta:
            st.write(f"Diagnóstico dos candidatos filtrando META = {int(meta_diagnostico_qtdpromo)}")
            qtdpromo_meta_df = pd.DataFrame(qtdpromo_by_meta)
            if not qtdpromo_meta_df.empty and "status" in qtdpromo_meta_df.columns:
                qtdpromo_meta_df["_ordem"] = qtdpromo_meta_df["status"].map(order_map).fillna(99)
                qtdpromo_meta_df = qtdpromo_meta_df.sort_values(["_ordem", "campo_testado"]).drop(columns=["_ordem"])
            st.dataframe(qtdpromo_meta_df, use_container_width=True)
        diagnostic_file = st.session_state.get("ad_detmet_qtdpromo_diagnostic_file")
        if diagnostic_file and diagnostic_file.exists():
            st.download_button(
                "Baixar Excel de diagnóstico QTDPROMO",
                data=diagnostic_file.read_bytes(),
                file_name=diagnostic_file.name,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

    group_candidates = st.session_state.get("ad_detmet_group_candidates")
    if group_candidates:
        st.write("Diagnóstico do campo SQL de Grupo de Produto em AD_DETMET")
        st.dataframe(pd.DataFrame(group_candidates), use_container_width=True)
        diagnostic_file = st.session_state.get("ad_detmet_group_diagnostic_file")
        if diagnostic_file and diagnostic_file.exists():
            st.download_button(
                "Baixar Excel de diagnóstico do grupo",
                data=diagnostic_file.read_bytes(),
                file_name=diagnostic_file.name,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

    st.subheader("2. Upload da planilha")
    st.caption("`VIGMETINI` = `Mês da Meta`. Use valores como `Janeiro`, `Fevereiro`, `Março`, `Abril`, `Maio` etc.")
    uploaded_file = st.file_uploader("Selecione a planilha Excel", type=["xlsx"])
    if uploaded_file is not None:
        try:
            dataframe = load_excel_file(uploaded_file)
            st.session_state["raw_df"] = dataframe
            st.dataframe(dataframe, use_container_width=True)
        except Exception as exc:
            st.exception(exc)

    if uploaded_file is not None and st.button("Validar planilha", disabled=not connection_ok):
        try:
            validation_result = validate_spreadsheet(st.session_state["raw_df"])
            st.session_state["validation_result"] = validation_result
            st.success("Planilha validada.")
        except Exception as exc:
            st.exception(exc)

    validation_result = st.session_state.get("validation_result")
    if validation_result:
        st.subheader("3. Resultado da validação")
        st.dataframe(validation_result.normalized_dataframe, use_container_width=True)
        render_issues(validation_result.issues)

        if st.button("Gerar prévia de importação", disabled=not connection_ok):
            try:
                preview = service.build_preview(validation_result)
                st.session_state["preview"] = preview
                st.success("Prévia gerada.")
            except SankhyaAPIError as exc:
                st.error(str(exc))
            except Exception as exc:
                st.exception(exc)

    preview = st.session_state.get("preview")
    if preview:
        st.subheader("4. Prévia")
        col1, col2, col3, col4, col5, col6 = st.columns(6)
        col1.metric("Total de linhas", preview.total_rows)
        col2.metric("Metas a criar", preview.metas_to_create)
        col3.metric("Metas a reaproveitar", preview.metas_to_reuse)
        col4.metric("Detalhes a inserir", preview.details_to_insert)
        col5.metric("Duplicidades", preview.duplicates_found)
        col6.metric("Erros", sum(1 for issue in preview.issues if issue.severity == "error"))

        if preview.groups:
            st.write("Resumo por grupo")
            st.dataframe(pd.DataFrame([group.__dict__ for group in preview.groups]), use_container_width=True)

        if preview.detalhe_field_tests:
            st.write("Diagnóstico do campo de grupo no detalhe")
            st.dataframe(pd.DataFrame(preview.detalhe_field_tests), use_container_width=True)

        st.write("Prévia segura por linha")
        st.dataframe(preview.preview_rows, use_container_width=True)
        st.caption("Revise `META_INFORMADA`, `META_USADA`, `ACAO_MATRIZ`, `CHAMOU_CREATE_META` e `PAYLOAD_PREVIA` antes de gravar.")
        render_issues(preview.issues)

        st.info(
            "Modo API Sankhya: o app faz validação prévia para reduzir risco, mas não controla transação Oracle direta."
        )

        if st.button("Gravar no Sankhya", type="primary", disabled=not preview.is_valid):
            try:
                result = service.execute_import(preview, validation_result)
                st.session_state["execution_result"] = result
                if result.success:
                    st.success("Importação concluída com sucesso.")
                else:
                    st.warning("Importação concluída com ocorrências. Revise o relatório final.")
            except Exception as exc:
                st.exception(exc)

    result = st.session_state.get("execution_result")
    if result:
        st.subheader("5. Resultado final")
        st.write(
            {
                "inserted_details": result.inserted_details,
                "ignored_details": result.ignored_details,
                "created_metas": result.created_metas,
                "reused_metas": result.reused_metas,
                "errors": result.errors,
                "output_file": str(result.output_file) if result.output_file else None,
            }
        )
        st.dataframe(result.dataframe, use_container_width=True)
        if result.output_file and result.output_file.exists():
            st.download_button(
                "Baixar relatório final",
                data=result.output_file.read_bytes(),
                file_name=result.output_file.name,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )


if __name__ == "__main__":
    main()
