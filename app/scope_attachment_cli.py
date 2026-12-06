from datetime import datetime

import click
from flask.cli import with_appcontext
from sqlalchemy import or_

from app.extensions import db
from app.models import ScopeAttachment
from app.services.scope_attachments import try_cleanup


@click.group("scope-attachments")
def scope_attachment_cli():
    """Limpeza de uploads expirados e arquivos removidos."""


@scope_attachment_cli.command("cleanup")
@click.option(
    "--apply", is_flag=True, help="Exclui os objetos; sem esta opção apenas simula."
)
@click.option("--limit", default=100, type=click.IntRange(1, 1000))
@with_appcontext
def cleanup(apply, limit):
    now = datetime.utcnow()
    ids = [
        row.id
        for row in ScopeAttachment.query.filter(
            ScopeAttachment.purged_at.is_(None),
            or_(
                ScopeAttachment.scope_id.is_(None),
                ScopeAttachment.status == "deleted",
                (ScopeAttachment.status == "pending")
                & (ScopeAttachment.expires_at <= now),
            ),
        )
        .order_by(ScopeAttachment.created_at)
        .limit(limit)
        .all()
    ]
    cleaned = 0
    for row_id in ids:
        if not apply:
            continue
        row = (
            db.session.query(ScopeAttachment)
            .filter_by(id=row_id)
            .populate_existing()
            .with_for_update()
            .one()
        )
        # Recheck under the row lock: an upload may have completed after discovery.
        if row.purged_at or (row.scope_id and row.status == "ready"):
            db.session.rollback()
            continue
        row.status, row.deleted_at = "deleted", row.deleted_at or now
        db.session.commit()
        cleaned += int(try_cleanup(row))
    click.echo(
        f"{'Aplicação' if apply else 'Simulação'}: candidatos={len(ids)}, removidos={cleaned}"
    )
