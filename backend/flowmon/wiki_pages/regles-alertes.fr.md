---
title: Les règles d'alerte
parent: mesures
order: 70
---
Sept situations sont surveillées. Les seuils ci-dessous sont des valeurs de départ : ajustez-les dans **Alertes > Règles** après quelques semaines de données réelles.

| Règle | S'ouvre quand… | Valeur de départ |
|---|---|---|
| **Données absentes** | un flux mesuré n'a plus aucune valeur | 3 h ; critique après 12 h |
| **Consommation hors ouverture** | l'usine est fermée et un flux consomme bien plus que d'habitude à ces heures-là | 35 % du niveau d'ouverture, 2 h de suite |
| **Consommation anormalement haute** | un flux dépasse nettement ce qu'il consomme aux mêmes jour et heure des 8 dernières semaines | sensibilité 4, 2 h de suite |
| **Maximum dépassé** | la quantité dépasse le maximum saisi dans la fiche du flux | 1 h |
| **Stock bas** | le niveau passe sous le seuil | 15 % de la capacité |
| **Bascule de source** | la source principale ne répond plus | délai de la source |
| **Dérive de source** | deux sources s'écartent trop | 15 % sur 24 h |

## Ce qui évite les fausses alertes

- **Une valeur absente n'est jamais prise pour zéro.** Sans donnée, seule la règle « Données absentes » réagit.
- **Fermé ne veut pas dire zéro** : les veilles et les frigos consomment. La règle compare avec les fermetures passées.
- L'alerte se referme après **2 heures** normales, pour éviter les allers-retours.
- Pendant une **fermeture déclarée** dans les [horaires](wiki:projet), les règles « hors ouverture » et « anormalement haute » sont suspendues.
- Sans historique suffisant, les règles qui comparent au passé attendent.

## Ce qu'il faut régler pour en profiter

| Pour cette règle | Réglez… |
|---|---|
| Hors ouverture | les **horaires d'ouverture** ; sans eux, elle reste inactive |
| Maximum dépassé | le **maximum** dans la fiche du [flux](wiki:flux), étape Trajet |
| Stock bas | le **seuil** dans la fiche du flux qui remplit le stock |
| Dérive | l'**écart toléré**, étape Contrôle |

Les règles sont évaluées toutes les heures et à l'arrivée de nouvelles lectures. Une modification compte dès l'évaluation suivante.
