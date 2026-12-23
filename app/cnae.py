from __future__ import annotations

from typing import Any


def format_cnae_code(value: Any) -> str:
    """Normaliza um código CNAE de sete dígitos para ``0000-0/00``."""

    digits = "".join(character for character in str(value or "") if character.isdigit())
    if len(digits) != 7:
        raise ValueError("O código CNAE deve conter exatamente 7 dígitos.")
    return f"{digits[:4]}-{digits[4]}/{digits[5:]}"


def format_cnae(value: Any, description: Any) -> str:
    normalized_description = " ".join(str(description or "").split())
    if not normalized_description:
        raise ValueError("A descrição do CNAE é obrigatória.")
    return f"{format_cnae_code(value)} - {normalized_description}"


def normalize_cnae(value: Any) -> str:
    """Conserva a máscara e a descrição do escopo, inclusive em republicações."""
    return str(value or "").strip()


def normalize_cnae_list(value: Any) -> str:
    lines = str(value or "").splitlines()
    return "\n".join(normalize_cnae(line) for line in lines if line.strip())


def company_cnaes(payload: dict[str, Any]) -> tuple[str, str]:
    """Converte o payload da BrasilAPI para os campos textuais do escopo."""

    principal = format_cnae(
        payload.get("cnae_fiscal"),
        payload.get("cnae_fiscal_descricao"),
    )
    secondary = "\n".join(
        format_cnae(item.get("codigo"), item.get("descricao"))
        for item in (payload.get("cnaes_secundarios") or [])
        if item.get("codigo") and item.get("descricao")
    )
    return principal, secondary
