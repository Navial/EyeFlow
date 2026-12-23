---
title: Les notions à connaître
parent: debut
order: 40
---
Six idées suffisent pour lire toute l'application.

## Une usine est un réseau de flux

- Une **ressource** est ce qui circule : électricité, eau, vapeur, mazout, billes de polystyrène. Elle a une unité et une couleur.
- Un **équipement** est un point du réseau : une machine, une cuve, un tableau électrique, un fournisseur, l'égout.
- Un **flux** est une flèche : une ressource qui va d'un équipement à un autre. Un échange dans les deux sens fait deux flux.
- Une **zone** regroupe des équipements (Énergie, Production…).

Deux zones particulières marquent l'extérieur : **Input**, d'où viennent les ressources (réseau, fournisseurs), et **Output**, où elles partent (expédition, égout, pertes de chaleur).

## Une valeur par heure

flowmon enregistre pour chaque flux **la quantité écoulée pendant une heure**. « 10 h » désigne ce qui s'est écoulé entre 10 h et 11 h. Une journée est la somme de ses heures.

## Absent n'est pas zéro

- **0** : on a mesuré, et rien n'est passé.
- **Aucune valeur** : on ne sait pas. Le capteur s'est tu, ou le flux n'est pas mesuré.

flowmon ne remplace jamais une valeur manquante par un zéro. Les totaux indiquent sur combien d'heures ils portent.

## Mesuré ou estimé

Chaque flux peut avoir plusieurs **sources** : un capteur, une estimation, un relevé manuel. La première disponible donne la valeur. Quand elle n'est pas une mesure, le signe **≈** précède le chiffre. Voir [D'où vient une valeur](wiki:sources).

## Ce que le destinataire fait de la ressource

| Usage | Sens | Exemple |
|---|---|---|
| **Consommation** | la ressource est utilisée là | l'électricité d'un compresseur |
| **Transit** | elle ne fait que passer | le tableau électrique, un collecteur d'eau |
| **Stockage** | elle est mise en réserve | une citerne, un silo, une cuve |

Cette distinction évite de compter deux fois la même énergie : ce qui entre dans un tableau électrique n'est pas une consommation, ce qui arrive à la machine en est une.

## Les pertes

Une **perte** est un flux qui sort sans avoir servi : chaleur évacuée, fuite d'air, eau rejetée, déchets. Elle est marquée comme telle et peut être masquée d'un clic sur l'écran [Usine](wiki:usine).
