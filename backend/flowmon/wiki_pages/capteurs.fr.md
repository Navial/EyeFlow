---
title: Brancher un capteur
parent: configurer
order: 60
---
Le chemin complet, du compteur dans l'atelier à la valeur dans l'application.

## Le principe

flowmon **reçoit** les lectures ; il ne va jamais les chercher dans l'usine. Un petit programme installé sur place, le **collecteur**, les lui envoie.

```
compteur  →  Home Assistant  →  collecteur  →  Internet  →  flowmon
```

Il faut trois choses : un **capteur** déclaré dans flowmon, un **jeton** qui autorise l'envoi, et un **collecteur** réglé avec les deux.

## 1. Déclarer le capteur

**Administration > Capteurs > Ajouter un capteur**.

![Déclarer un capteur](img:capteur-formulaire.png)

| Champ | Que mettre |
|---|---|
| **Code** | un nom court et parlant, par exemple `cpt_chaudiere_elec` ; il ne changera plus et le collecteur l'utilisera |
| **Un flux** ou **le niveau d'un stock** | ce que mesure l'appareil |
| **Modèle**, **Protocole** | pour mémoire |
| **Ce que le capteur envoie** | un index cumulé, ou un débit instantané |
| **Facteur** | la conversion vers l'unité de la ressource |
| **Valeur de rebouclage** | seulement pour un compteur qui repart de zéro |
| **Écart maximal** | 15 minutes ; plus pour un appareil peu bavard |
| **État** | **En service** pour recevoir des lectures |

Ces réglages sont expliqués dans [Du capteur à la valeur d'une heure](wiki:calcul-heures). On peut aussi créer le capteur d'un flux depuis sa fiche, étape **Valeur**.

## 2. Créer un jeton

Plus bas sur la même page, **Jetons d'envoi** : un nom, puis **Créer un jeton**.

![Les capteurs à vérifier et les jetons d'envoi](img:admin-jetons.png)

Le jeton complet ne s'affiche **qu'une fois**. Copiez-le tout de suite dans le réglage du collecteur, et nulle part ailleurs : il se traite comme un mot de passe. Faites-en un par collecteur. Il ne vaut que pour le projet où il a été créé.

## 3. Régler le collecteur

- Avec Home Assistant : [Installer le collecteur Home Assistant](wiki:home-assistant).
- Avec un autre système : [Envoyer des lectures par programme](wiki:envoi-lectures).

## 4. Vérifier

Dans la liste des capteurs, l'état passe à **OK** et la colonne **Dernière lecture** se remplit. La première valeur horaire apparaît une fois l'heure terminée.

Puis comparez avec le terrain : notez l'index du compteur à deux moments, et vérifiez que flowmon donne la même différence.

## Si l'état reste NOK

| Message | À vérifier |
|---|---|
| **ne reçoit aucune lecture** | le code dans le collecteur est-il exactement le même ? le collecteur tourne-t-il ? |
| **muet depuis…** | l'appareil est-il alimenté et à portée ? l'écart maximal est-il trop court pour lui ? |
| **déclaré en défaut** | c'est votre réglage : remettez **En service** |

Si les valeurs arrivent mais semblent fausses, regardez dans l'ordre : index ou débit, facteur, écart maximal.
