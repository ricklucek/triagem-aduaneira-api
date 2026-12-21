def can_maintain_scope(user) -> bool:
    """Base roles for creation, deletion and attachment management."""
    return getattr(user, "role", None) in ("admin", "comercial")


def can_manage_scope_lifecycle(user) -> bool:
    """Single policy for deactivation, reactivation and inactive-scope access."""
    return getattr(user, "role", None) == "admin"


def can_edit_scopes(user) -> bool:
    """Edit and publish within the existing scope visibility rules only."""
    if not user.ativo or not user.organization_id:
        return False
    if can_maintain_scope(user):
        return True
    return any(
        tag is not None
        and tag.organization_id == user.organization_id
        and tag.is_system
        and tag.code == "comercial"
        and tag.active
        for tag in (assignment.tag for assignment in user.tag_assignments)
    )
