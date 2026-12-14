"""Informações compartilhadas entre a administração e os escopos."""

from ..extensions import db
from ..models import OrganizationSetting

FIXED = "scope_fixed_info"
SALARY = "salario_minimo_vigente"
BANK = "dados_bancarios_casco"
FIXED_KEYS = (FIXED, SALARY, BANK)


def _rows(org_id):
    if not org_id:
        return {}
    rows = OrganizationSetting.query.filter(
        OrganizationSetting.organization_id == org_id,
        OrganizationSetting.key.in_(FIXED_KEYS),
    ).all()
    return {row.key: row for row in rows}


def _values(rows):
    # As instalações anteriores exibiam as chaves individuais nos escopos.
    # Uma conta é indivisível: nunca combine agência e conta de fontes distintas.
    data = {key: row.value_json or {} for key, row in rows.items()}
    fixed = data.get(FIXED, {})
    salary = data.get(SALARY, {}).get("valor")
    bank = data.get(BANK, {})
    if not any(bank.get(field) for field in ("banco", "agencia", "conta")):
        bank = fixed.get("dadosBancariosCasco") or {}
    return {
        "salarioMinimoVigente": (
            fixed.get("salarioMinimoVigente", 0) if salary is None else salary
        ),
        "dadosBancariosCasco": {
            field: str(bank.get(field) or "")
            for field in ("banco", "nome_banco", "agencia", "conta")
            if field != "nome_banco" or field in bank
        },
    }


def get_fixed_info(org_id, key=FIXED):
    rows = _rows(org_id)
    info = _values(rows)
    if key == SALARY:
        original = (rows[SALARY].value_json or {}) if SALARY in rows else {}
        value = info["salarioMinimoVigente"]
        return {**original, "valor": value} if value or original else {}
    if key == BANK:
        if BANK not in rows and FIXED not in rows:
            return {}
        original = (rows[BANK].value_json or {}) if BANK in rows else {}
        return {**original, **info["dadosBancariosCasco"]}
    return info


def save_fixed_info(user, payload):
    rows = _rows(user.organization_id)
    info = _values(rows)
    salary = float(payload["salarioMinimoVigente"])
    bank = {**info["dadosBancariosCasco"], **payload["dadosBancariosCasco"]}
    info.update(salarioMinimoVigente=salary, dadosBancariosCasco=bank)

    if FIXED not in rows:
        rows[FIXED] = OrganizationSetting(organization_id=user.organization_id, key=FIXED)
        db.session.add(rows[FIXED])
    previous = rows[FIXED].value_json or {}
    rows[FIXED].value_json = {
        **previous,
        **info,
        "dadosBancariosCasco": {**(previous.get("dadosBancariosCasco") or {}), **bank},
    }
    # Não crie cópias extras; mantenha compatíveis as chaves já existentes.
    if SALARY in rows:
        rows[SALARY].value_json = {**(rows[SALARY].value_json or {}), "valor": salary}
    if BANK in rows:
        rows[BANK].value_json = {**(rows[BANK].value_json or {}), **bank}
    for row in rows.values():
        row.updated_by_user_id = user.id
    db.session.commit()
    return info
