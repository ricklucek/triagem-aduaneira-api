def can_maintain_scope(user) -> bool:
    """Roles used by the existing scope maintenance actions in the web app."""
    return getattr(user, "role", None) in ("admin", "comercial")


def can_manage_scope_lifecycle(user) -> bool:
    """Single policy for deactivation, reactivation and inactive-scope access."""
    return getattr(user, "role", None) == "admin"
