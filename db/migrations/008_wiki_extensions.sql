-- Migration 008 : extensions de la recherche dans la documentation. Idempotente. Script COMMUN (base entière, pas par projet :
-- voir GLOBAL_MIGRATIONS dans flowmon/projects.py). `unaccent` : recherche sans tenir compte des accents ; `pg_trgm` : tolérance aux
-- fautes de frappe. Toutes deux sont des extensions « de confiance » de PostgreSQL (le propriétaire de la base peut les créer).
CREATE EXTENSION IF NOT EXISTS unaccent SCHEMA public;
CREATE EXTENSION IF NOT EXISTS pg_trgm SCHEMA public;
