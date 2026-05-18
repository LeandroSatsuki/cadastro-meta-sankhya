from __future__ import annotations

from io import BytesIO

import pandas as pd


def generate_template_bytes() -> bytes:
    df = pd.DataFrame(
        [
            {
                "META": "",
                "CODVEND": 10,
                "DESCRMETA": "META MAIO 2026",
                "ANOVIGENTE": 2026,
                "VIGMETINI": "Maio",
                "CODGRUPROD": 101,
                "DESCRMET": "Meta por grupo",
                "VLRMET1": 150000.00,
                "QDTMETA": 350.00,
                "QTDPROMO": "",
                "NOMEPARC": "",
            }
        ]
    )
    buffer = BytesIO()
    df.to_excel(buffer, index=False, engine="openpyxl")
    buffer.seek(0)
    return buffer.read()
