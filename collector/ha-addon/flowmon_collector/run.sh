#!/command/with-contenv bashio
# shellcheck shell=bash
# Démarrage du module : une vérification (journalisée), puis la boucle d'envoi.
# Les réglages sont dans /data/options.json (écrit par le Supervisor) ; les curseurs dans /data/flowmon_collector_state.json.
# SUPERVISOR_TOKEN est fourni par le Supervisor (homeassistant_api: true) : jamais affiché.
cd /opt/flowmon || exit 1
bashio::log.info "Vérification de l'accès à Home Assistant et à flowmon..."
if ! python3 -m flowmon_collector --config /data/options.json check; then
    bashio::log.warning "La vérification signale un problème (voir ci-dessus). Le collecteur démarre quand même et réessaie à chaque passage."
fi
bashio::log.info "Démarrage de la boucle d'envoi."
exec python3 -m flowmon_collector --config /data/options.json run
