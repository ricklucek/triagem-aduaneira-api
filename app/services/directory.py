"""Minimal projections for Casco's directory and its Excel reports."""

from collections import defaultdict
from datetime import timezone

from sqlalchemy import or_

from ..extensions import db
from ..models import Client, Scope, ScopeAssignment, ScopeService, ServiceCatalog, User
from ..scope_permissions import can_edit_scopes
from .scope_processor import ScopeDataProcessor


def _utc(value):
    if not value:
        return None
    if not value.tzinfo:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _payment(raw):
    value = str(raw or "").strip().upper()
    if value in {"TRANSFERENCIA", "TRANSFERECIA", "TRANSFERÊNCIA"}:
        return "TRANSFERENCIA"
    return value if value in {"BOLETO", "PIX"} else None


def _teams(ids, organization_id):
    people = defaultdict(lambda: {"da": {}, "ae": {}})
    services = defaultdict(dict)
    if not ids:
        return people, services

    roles = {
        role: group for group in ("da", "ae")
        for role in ScopeDataProcessor.BULK_ASSIGNMENT_GROUPS["analista_" + group]["roles"]
    }
    # Two set-based queries, not one request per client or per service.
    for scope_id, role, uid, name in (
        db.session.query(ScopeAssignment.scope_id, ScopeAssignment.role, User.id, User.nome)
        .join(User, ScopeAssignment.user_id == User.id)
        .filter(ScopeAssignment.scope_id.in_(ids), ScopeAssignment.active.is_(True),
                ScopeAssignment.role.in_(roles), User.organization_id == organization_id)
        .order_by(User.nome, User.id)
    ):
        people[scope_id][roles[role]][str(uid)] = name

    for scope_id, key, name in (
        db.session.query(ScopeService.scope_id, ServiceCatalog.id, ServiceCatalog.nome)
        .join(ServiceCatalog, ScopeService.service_catalog_id == ServiceCatalog.id)
        .filter(ScopeService.scope_id.in_(ids), ScopeService.enabled.is_(True),
                ServiceCatalog.organization_id == organization_id)
        .order_by(ServiceCatalog.nome, ServiceCatalog.id)
    ):
        services[scope_id][str(key)] = name
    return people, services


def directory_rows(user, area):
    org_id = user.organization_id
    processor = ScopeDataProcessor(current_user=user)
    visible = processor.scope_query_for_current_user()
    editable = can_edit_scopes(user)
    if area == "mine":
        visible = visible.filter(or_(
            Scope.created_by_id == user.id, Scope.responsible_user_id == user.id,
            Scope.assignments.any(
                (ScopeAssignment.user_id == user.id) & ScopeAssignment.active.is_(True)
                & ScopeAssignment.role.in_([
                    *processor.BULK_ASSIGNMENT_GROUPS["analista_da"]["roles"],
                    *processor.BULK_ASSIGNMENT_GROUPS["analista_ae"]["roles"],
                ])
            ),
        ))

    # Never serialize a draft or a bank account. Use the same current values as /scope/view.
    company = Scope.draft["sobreEmpresa"]
    query = visible.outerjoin(
        Client, (Scope.client_id == Client.id) & (Client.organization_id == org_id)
    ).outerjoin(
        User, (Scope.responsible_user_id == User.id) & (User.organization_id == org_id)
    ).with_entities(
        Scope.id, Scope.status, Scope.version, Scope.updated_at, Scope.created_at,
        Scope.created_by_id, Scope.draft["financeiro"]["preferencia"].as_string().label("payment"),
        Client.id.label("client_id"), Client.razao_social, Client.nome_resumido, Client.cnpj,
        company["razaoSocial"].as_string().label("draft_name"),
        company["nomeResumido"].as_string().label("draft_alias"),
        company["cnpj"].as_string().label("draft_cnpj"),
        User.id.label("manager_id"), User.nome.label("manager_name"),
    )
    if area == "clients":
        query = query.filter(Client.id.isnot(None))
    scopes = query.order_by(Scope.id).all()
    people, services = _teams([row.id for row in scopes], org_id)
    by_client = {}

    for row in scopes:
        mine = []
        if row.created_by_id == user.id:
            mine.append("created")
        if row.manager_id == user.id:
            mine.append("responsible")
        if any(str(user.id) in group for group in people[row.id].values()):
            mine.append("assigned")
        item = {
            "id": str(row.id), "scopeId": str(row.id), "linked": True,
            "canEdit": editable and row.status != "archived",
            "clientId": str(row.client_id) if row.client_id else None,
            "client": row.razao_social or row.draft_name or "",
            "alias": row.nome_resumido if row.client_id else row.draft_alias,
            "cnpj": row.cnpj or row.draft_cnpj, "date": _utc(row.updated_at or row.created_at),
            "status": row.status, "version": row.version, "payment": _payment(row.payment),
            "manager": {str(row.manager_id): row.manager_name} if row.manager_id else {},
            "mine": mine, "services": services[row.id], **people[row.id],
        }
        if area != "clients":
            yield item
        else:
            by_client[row.client_id] = item

    if area != "clients":
        return

    # The association exists even when the user cannot open a private draft or archived scope.
    for client in db.session.query(
        Client.id, Client.razao_social, Client.nome_resumido, Client.cnpj, Client.ativo,
        Client.updated_at, Client.created_at, Client.scope.has().label("linked"),
    ).filter(Client.organization_id == org_id).order_by(Client.id):
        yield {
            **by_client.get(client.id, {}),
            "id": str(client.id), "clientId": str(client.id),
            "client": client.razao_social, "alias": client.nome_resumido, "cnpj": client.cnpj,
            "active": client.ativo, "linked": client.linked,
            "date": _utc(client.updated_at or client.created_at),
        }
