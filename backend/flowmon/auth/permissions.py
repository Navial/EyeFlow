"""Registre unique des rôles et des permissions.

Pour ajouter un droit : l'ajouter à `PERMISSIONS`, le donner aux rôles voulus dans `ROLE_PERMISSIONS`, puis protéger la
route avec `Depends(require_permission("le.droit"))` (voir `flowmon/api/auth_deps.py`). Rien d'autre à toucher : ni la base
ni l'interface (qui lit `permissions` dans GET /auth/me et GET /admin/roles).

`data.read` : tous les rôles ; `finance.read` (euros, tarifs, prix du marché, écran Coûts) : tous SAUF ouvrier ;
`finance.edit` (saisir le prix d'un plein de mazout) : admin et manager ;
`users.manage` : admin ; `config.edit` (ajouter / modifier zones, ressources et équipements depuis l'interface, et lire le
contenu complet de la configuration) : admin et manager ;
`wiki.edit` (écrire, traduire et supprimer des pages de documentation ; les lire ne demande que `data.read`) : admin et manager.
"""
from __future__ import annotations

# code -> description (anglais ; affichée telle quelle seulement aux administrateurs)
PERMISSIONS: dict[str, str] = {
    "data.read": "View the factory data (diagram, series, configuration)",
    "finance.read": "View costs: amounts in euros, tariffs, market prices and the Costs screen",
    "finance.edit": "Enter the price paid for a delivery (e.g. heating oil refill)",
    "users.manage": "Manage user accounts and roles",
    "config.edit": "Add and edit zones, resources and equipment (written to the factory file)",
    "wiki.edit": "Write and translate documentation pages (reading needs only data.read)",
}

# Ordre = ordre d'affichage. Les codes sont ceux de la table `role` (db/migrations/002_auth.sql).
ROLES: tuple[str, ...] = ("admin", "manager", "ouvrier", "viewer")
DEFAULT_ROLE = "viewer"

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "admin": frozenset({"data.read", "finance.read", "finance.edit", "users.manage", "config.edit", "wiki.edit"}),
    "manager": frozenset({"data.read", "finance.read", "finance.edit", "config.edit", "wiki.edit"}),
    "ouvrier": frozenset({"data.read"}),
    "viewer": frozenset({"data.read", "finance.read"}),
}


def permissions_for(role: str) -> list[str]:
    """Permissions d'un rôle, dans l'ordre du registre `PERMISSIONS`. Rôle inconnu : aucune permission."""
    granted = ROLE_PERMISSIONS.get(role, frozenset())
    return [p for p in PERMISSIONS if p in granted]


def has_permission(role: str, permission: str) -> bool:
    if permission not in PERMISSIONS:
        raise KeyError(f"permission inconnue : {permission!r}")      # une faute de frappe ne doit jamais ouvrir ni fermer un accès en silence
    return permission in ROLE_PERMISSIONS.get(role, frozenset())


def role_sort_key(code: str) -> tuple[int, str]:
    """Rôles dans l'ordre du registre, les rôles inconnus (ajoutés en base à la main) à la fin."""
    return (ROLES.index(code), code) if code in ROLES else (len(ROLES), code)
