#!/bin/sh
# Démarrage de l'API en conteneur. Relançable sans danger (chaque étape est idempotente).
set -eu

FACTORY="${FLOWMON_CONFIG:-config/usine_demo.yaml}"

echo ">> Chargement du fichier d'usine ($FACTORY) et des migrations"
flowmon load-config "$FACTORY"

# Pages de documentation livrées avec l'application, dans toutes les usines (idempotent ; ne remplace jamais un texte modifié dans l'application).
# Un échec ici ne doit pas empêcher l'API de démarrer.
echo ">> Chargement de la documentation livrée"
flowmon load-docs || echo ">> Avertissement : la documentation livrée n'a pas pu être chargée (l'application démarre quand même)"

# Comptes de TEST (essai rapide, données fictives) : seulement si SEED_TEST_USERS=1 dans le .env du serveur.
# Jamais par défaut : un vrai déploiement ne doit pas avoir d'administrateurs au mot de passe connu.
if [ "${SEED_TEST_USERS:-0}" = "1" ]; then
  : "${TEST_USERS_PASSWORD:?TEST_USERS_PASSWORD est obligatoire quand SEED_TEST_USERS=1}"
  echo ">> !! Comptes de test créés (admin, mot de passe de TEST_USERS_PASSWORD) : à retirer avant tout usage réel"
  for email in $(echo "${TEST_USERS_ADMINS:-seb@example.com vic@example.com}" | tr ',' ' '); do
    flowmon create-user --if-missing --role admin --email "$email" --password "$TEST_USERS_PASSWORD" | grep -v "^Astuce"
  done
fi

# Simulation en continu : ÉTEINTE par défaut. FLOWMON_SIMULATION=on (variable SIMULATION du .env) la lance ; flowmon serve la lit lui-même
# (valeur inconnue ou ancienne variable FLOWMON_LIVE présente : il refuse de démarrer avec un message clair). FLOWMON_SIMULATION_PARTS (SIMULATION_PARTS du .env) choisit
# les parties facultatives de la simulation (computed, stocks, prices) ; vide = toutes ; sans effet si la simulation est éteinte.
echo ">> Démarrage de l'API (FLOWMON_SIMULATION=${FLOWMON_SIMULATION:-off} ; simulation éteinte par défaut${FLOWMON_SIMULATION_PARTS:+ ; FLOWMON_SIMULATION_PARTS=${FLOWMON_SIMULATION_PARTS}})"
exec flowmon serve --host 0.0.0.0 --port 8000 --config "$FACTORY"
