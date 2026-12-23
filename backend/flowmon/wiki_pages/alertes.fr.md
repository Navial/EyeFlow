---
title: Alertes
parent: guide
order: 40
---
flowmon ouvre une alerte quand quelque chose sort de l'ordinaire, et la referme quand tout redevient normal.

![La liste des alertes](img:alertes.png)

## Lire une alerte

Chaque alerte dit ce qui se passe, depuis quand, sur quel équipement, et propose une première vérification avec un bouton qui mène au bon endroit. **Détails** donne les chiffres et la règle.

La **gravité** a trois niveaux : information, avertissement, critique.

| État | Sens |
|---|---|
| **Ouverte** | la situation dure et personne ne s'en occupe encore |
| **Acquittée** | quelqu'un s'en occupe |
| **Résolue** | tout est redevenu normal ; l'alerte reste dans l'historique |

Par défaut, la liste montre les alertes ouvertes et acquittées. Cochez **Résolue** pour voir les anciennes.

## Acquitter

![Acquitter une alerte](img:alertes-acquitter.png)

**Acquitter** prévient vos collègues que vous vous en occupez. Le commentaire est facultatif mais utile (« compresseur arrêté pour entretien »). Plus aucun e-mail ne part pour cette alerte, et elle se referme seule quand la situation est réglée.

Les administrateurs, responsables et ouvriers peuvent acquitter ; les lecteurs non.

## Régler les règles

L'onglet **Règles** liste les sept situations surveillées. Cliquez sur une ligne pour l'activer, la couper, changer sa gravité ou ses seuils.

![L'onglet Règles](img:alertes-regles.png)

Le détail de chaque règle, avec les valeurs de départ, est dans [Les règles d'alerte](wiki:regles-alertes). Pour recevoir les alertes par e-mail, voir [Notifications](wiki:notifications).
