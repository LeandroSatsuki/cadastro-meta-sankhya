from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

import pandas as pd


REQUIRED_COLUMNS = [
    "CODVEND",
    "DESCRMETA",
    "ANOVIGENTE",
    "VIGMETINI",
    "CODGRUPROD",
    "DESCRMET",
    "VLRMET1",
    "QDTMETA",
]

OPTIONAL_COLUMNS = ["NOMEPARC", "META", "CODDET", "QTDPROMO"]
ALL_SUPPORTED_COLUMNS = REQUIRED_COLUMNS + OPTIONAL_COLUMNS
MONTH_MAP = {
    "janeiro": "Janeiro",
    "fevereiro": "Fevereiro",
    "marco": "Março",
    "março": "Março",
    "abril": "Abril",
    "maio": "Maio",
    "junho": "Junho",
    "julho": "Julho",
    "agosto": "Agosto",
    "setembro": "Setembro",
    "outubro": "Outubro",
    "novembro": "Novembro",
    "dezembro": "Dezembro",
}


@dataclass
class ValidationIssue:
    severity: str
    message: str
    row_number: int | None = None
    column_name: str | None = None


@dataclass
class SpreadsheetValidationResult:
    raw_dataframe: pd.DataFrame
    normalized_dataframe: pd.DataFrame
    issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not any(issue.severity == "error" for issue in self.issues)


def normalize_column_name(name: Any) -> str:
    value = "" if name is None else str(name)
    value = unicodedata.normalize("NFKD", value)
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = re.sub(r"[^A-Za-z0-9]+", "_", value.strip().upper())
    return value.strip("_")


def load_excel_file(file) -> pd.DataFrame:
    return pd.read_excel(file, engine="openpyxl")


def _normalize_number(value: Any) -> Any:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    if not text or text.upper() in {"NAN", "NONE", "NAT"}:
        return None
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".")
    elif "," in text:
        text = text.replace(",", ".")
    return text


def _coerce_numeric(
    df: pd.DataFrame,
    column: str,
    *,
    integer: bool,
    issues: list[ValidationIssue],
) -> None:
    if column not in df.columns:
        return

    series = df[column]
    normalized = series.map(_normalize_number)
    converted = pd.to_numeric(normalized, errors="coerce")

    invalid_mask = series.notna() & converted.isna()
    for idx in df.index[invalid_mask]:
        issues.append(
            ValidationIssue(
                severity="error",
                message=f"Valor inválido para {column}.",
                row_number=int(idx) + 2,
                column_name=column,
            )
        )

    if integer:
        non_integer_mask = converted.notna() & (converted % 1 != 0)
        for idx in df.index[non_integer_mask]:
            issues.append(
                ValidationIssue(
                    severity="error",
                    message=f"{column} deve ser inteiro.",
                    row_number=int(idx) + 2,
                    column_name=column,
                )
            )
        df[column] = converted.round().astype("Int64")
    else:
        df[column] = converted.astype("Float64")


def _coerce_text(df: pd.DataFrame, column: str) -> None:
    if column not in df.columns:
        return
    df[column] = df[column].map(
        lambda value: None if value is None or pd.isna(value) else str(value).strip()
    )


def _normalize_month_text(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    if not text:
        return None
    normalized_key = unicodedata.normalize("NFKD", text)
    normalized_key = "".join(char for char in normalized_key if not unicodedata.combining(char))
    normalized_key = normalized_key.strip().lower()
    return MONTH_MAP.get(normalized_key)


def _coerce_month(df: pd.DataFrame, column: str, issues: list[ValidationIssue]) -> None:
    if column not in df.columns:
        return
    normalized = df[column].map(_normalize_month_text)
    invalid_mask = df[column].notna() & normalized.isna()
    for idx in df.index[invalid_mask]:
        issues.append(
            ValidationIssue(
                severity="error",
                message=f"Valor inválido para {column}. Informe um mês válido.",
                row_number=int(idx) + 2,
                column_name=column,
            )
        )
    df[column] = normalized


def validate_spreadsheet(dataframe: pd.DataFrame) -> SpreadsheetValidationResult:
    issues: list[ValidationIssue] = []
    raw_df = dataframe.copy()
    normalized_df = dataframe.copy()
    normalized_df.columns = [normalize_column_name(column) for column in normalized_df.columns]

    duplicate_columns = normalized_df.columns[normalized_df.columns.duplicated()].tolist()
    for column in duplicate_columns:
        issues.append(
            ValidationIssue(
                severity="error",
                message=f"Coluna duplicada após padronização: {column}.",
                column_name=column,
            )
        )

    missing_columns = [column for column in REQUIRED_COLUMNS if column not in normalized_df.columns]
    for column in missing_columns:
        issues.append(
            ValidationIssue(
                severity="error",
                message=f"Coluna obrigatória ausente: {column}.",
                column_name=column,
            )
        )

    unexpected_columns = [
        column for column in normalized_df.columns if column not in ALL_SUPPORTED_COLUMNS
    ]
    for column in unexpected_columns:
        issues.append(
            ValidationIssue(
                severity="warning",
                message=f"Coluna não mapeada será ignorada: {column}.",
                column_name=column,
            )
        )

    # A planilha usa nomes de negócio; o mapeamento técnico para a API acontece depois no repository.
    for column in ["CODVEND", "ANOVIGENTE", "CODGRUPROD", "META", "CODDET"]:
        _coerce_numeric(normalized_df, column, integer=True, issues=issues)
    for column in ["VLRMET1", "QDTMETA", "QTDPROMO"]:
        _coerce_numeric(normalized_df, column, integer=False, issues=issues)
    for column in ["DESCRMETA", "DESCRMET", "NOMEPARC"]:
        _coerce_text(normalized_df, column)
    _coerce_month(normalized_df, "VIGMETINI", issues)

    for column in REQUIRED_COLUMNS:
        if column not in normalized_df.columns:
            continue
        empty_mask = normalized_df[column].isna()
        if column in {"DESCRMETA", "DESCRMET"}:
            empty_mask = normalized_df[column].isna() | (normalized_df[column] == "")
        for idx in normalized_df.index[empty_mask]:
            issues.append(
                ValidationIssue(
                    severity="error",
                    message=f"Campo obrigatório sem valor: {column}.",
                    row_number=int(idx) + 2,
                    column_name=column,
                )
            )

    if "NOMEPARC" not in normalized_df.columns:
        normalized_df["NOMEPARC"] = None

    normalized_df["ROW_NUMBER"] = normalized_df.index + 2
    return SpreadsheetValidationResult(
        raw_dataframe=raw_df,
        normalized_dataframe=normalized_df,
        issues=issues,
    )
