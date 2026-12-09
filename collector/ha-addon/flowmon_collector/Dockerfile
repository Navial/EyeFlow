# Image de base officielle des modules complémentaires HA (Alpine + S6 overlay + bashio), multi-architecture.
# Depuis le Supervisor 2026.04, l'image de base doit être écrite ici (build.yaml n'est plus lu).
FROM ghcr.io/home-assistant/base:3.24

RUN apk add --no-cache python3 ca-certificates

COPY flowmon_collector /opt/flowmon/flowmon_collector
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD [ "/run.sh" ]
