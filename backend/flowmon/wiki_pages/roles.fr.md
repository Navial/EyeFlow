---
title: Les rôles et les droits
parent: administration
order: 20
---
Chaque compte a un rôle, le même pour tous les projets.

| | Administrateur | Responsable | Lecteur | Ouvrier |
|---|:---:|:---:|:---:|:---:|
| Voir l'usine, les consommations, les flux, les alertes | oui | oui | oui | oui |
| Lire la documentation | oui | oui | oui | oui |
| Voir les montants, la facture et les prix | oui | oui | oui | non |
| Acquitter une alerte | oui | oui | non | oui |
| Saisir un prix, une livraison, un relevé de jauge | oui | oui | non | non |
| Modifier ou supprimer les éléments de l'usine, les sources, les règles d'alerte | oui | oui | non | non |
| Écrire la documentation | oui | oui | non | non |
| Gérer les capteurs et les jetons | oui | oui | non | non |
| Corriger une donnée | oui | oui | non | non |
| Créer un projet | oui | oui | non | non |
| Supprimer un projet | oui | non | non | non |
| Gérer les comptes et les notifications | oui | non | non | non |
| Lire le journal | oui | non | non | non |

## Lequel choisir ?

- **Ouvrier** : la personne surveille les machines et réagit aux alertes, sans voir les montants.
- **Lecteur** : elle consulte tout, y compris les coûts, sans rien changer. Pour une direction ou une comptabilité.
- **Responsable** : elle fait vivre la description de l'usine et les prix.
- **Administrateur** : elle gère en plus les personnes. Deux administrateurs suffisent en général.
