# Image de l'API flowmon (contexte de construction = racine du dépôt : voir docker-compose.prod.yml).
# La disposition /app/backend, /app/db, /app/config est voulue : le code cherche db/migrations et config/ à partir de son emplacement.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY backend/pyproject.toml backend/pyproject.toml
COPY backend/constraints.txt backend/constraints.txt
COPY backend/flowmon backend/flowmon
# Installation « éditable » : le paquet reste dans /app/backend, à côté de /app/db et /app/config. tzdata : fuseaux horaires (Europe/Brussels).
# constraints.txt : versions figées (une mise à jour automatique de FastAPI a déjà cassé l'API, voir le fichier).
RUN pip install -c /app/backend/constraints.txt -e /app/backend tzdata

COPY db db
COPY config config
COPY deploy/api-entrypoint.sh /usr/local/bin/api-entrypoint.sh

# Utilisateur sans droits : le fichier d'usine (config/) doit rester modifiable depuis l'interface. /app/projects : fichiers des autres usines
# (projets créés depuis l'interface), monté sur un volume par le compose pour survivre aux reconstructions.
RUN chmod +x /usr/local/bin/api-entrypoint.sh \
 && useradd --system --home /app --shell /usr/sbin/nologin flowmon \
 && mkdir -p /app/projects \
 && chown -R flowmon:flowmon /app/config /app/projects
USER flowmon

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4)"
ENTRYPOINT ["api-entrypoint.sh"]
