---
title: Données simulées
parent: technique
order: 60
---
flowmon peut fabriquer des mesures fictives pour une démonstration ou une formation. La simulation est **éteinte par défaut** et ne concerne que le projet par défaut.

> **Jamais sur une vraie usine** : on ne distinguerait plus un exemple d'une mesure.

## L'allumer

`SIMULATION=on` dans le fichier `.env`, puis relancer. Elle écrit l'historique manquant, puis une heure de plus à chaque heure.

`SIMULATION_PARTS` choisit ce qu'elle produit en plus des capteurs : `computed` (pertes), `stocks` (niveaux et livraisons), `prices` (prix du marché). Vide : tout. `none` : rien d'autre.

## La reconnaître

Toute ligne produite est marquée comme simulée en base. L'application affiche **Données simulées** dans l'en-tête, **Simulé** sur les capteurs concernés et **fictif** sur les prix inventés.

## La retirer

1. `SIMULATION=off`, puis relancer.
2. `flowmon purge-simulated` montre ce qui serait supprimé.
3. `flowmon purge-simulated --yes` supprime.

La configuration, les saisies faites par des personnes et le journal ne sont pas touchés.
