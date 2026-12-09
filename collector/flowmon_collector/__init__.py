"""Collecteur flowmon : lit Home Assistant (HA) et envoie les lectures brutes à flowmon (`POST /api/v1/ingest/readings`).

Autonome : bibliothèque standard Python seulement (3.10 ou plus récent), aucune dépendance au backend flowmon.
Règle « on n'invente rien » : une lecture envoyée porte TOUJOURS un instant où HA a réellement reçu la valeur du capteur
(`last_changed` / `last_updated` d'une ligne d'historique, ou `last_reported` de l'état courant) ; jamais un horodatage fabriqué,
jamais une valeur pour un état absent (`unavailable`, `unknown`, non numérique : rien n'est envoyé, jamais 0).
Détails : collector/README.md.
"""
__version__ = "0.1.0"
