---
title: Parcours de démonstration
order: 25
---
> **À lire d'abord.** Cette page décrit le jeu de données de **démonstration**, produit par le **simulateur** (éteint par défaut). Il n'existe que sur une usine de démonstration. Les situations ci-dessous (pannes, fuites, prix, livraisons, capteurs défaillants…) sont **scénarisées** par le simulateur : elles ne se reproduisent pas telles quelles avec de vrais capteurs.

L'usine de démonstration n'est pas qu'un décor : elle rejoue **trente situations réalistes** (pannes, fuites, météo, prix, livraisons, capteurs défaillants…) à des dates précises des 30 derniers jours. Cette page dit **quoi regarder, où, et quand**. Toutes les valeurs sont fictives : chaque flux mesuré a un capteur **simulé** (badge **Simulé** sur l'écran [Flux](wiki:flux), mention **Données simulées** en haut), et un flux qui n'a pas de source n'a pas de valeur.

> **Date de référence : mercredi 18 novembre 2026.** Les épisodes sont datés par rapport à cette journée. Si vous retrouvez la démo plus tard, les dates ci-dessous restent valables tant qu'elles sont dans l'historique (60 jours) ; la méthode pour les décaler est dans le [guide technique](wiki:technique).

**Comment se déplacer dans le temps.** Sur l'écran [Usine](wiki:usine), choisissez le jour et l'heure dans la barre du haut. Pour l'historique d'une ressource, utilisez [Consommations](wiki:couches) (période libre) ; pour la facture, [Facture](wiki:couts).

## 1. Une journée de production qui déraille

| Situation | Où | Ce qu'on voit |
|---|---|---|
| **Panne de la formeuse** (ven. 6 nov., 8 h → 18 h) | Usine, équipement *Formeuse* | consommations à zéro (0,6 kWh au lieu de 36), pas de vapeur ni d'air, 850 kg de pièces au lieu de 2 350 |
| **Carnet de commandes creux** (20 et 21 oct.) | Usine / Consommations | la formeuse tourne à moitié : ~1 170 kg de pièces par jour |
| **Billes humides** (26 → 30 oct.) | Usine, flèches vers *Déchets matière* | rebuts ×2,6 (≈ 210 kg/j au lieu de 80), vapeur +7 % |
| **Veille anormale de la chaudière** (31 oct. → 1er nov.) | Consommations, mazout | 168 L le dimanche au lieu de 36 : un purgeur resté ouvert |
| **Maintenance du compresseur** (sam. 7, 14 h → dim. 8 nov., 18 h) | Usine, *Compresseur* | plus d'électricité, plus d'air, plus de fuites pendant 28 h |
| **Chauffage des moules oublié** (du 9 nov. au soir au 13 nov.) | Usine la nuit, ou le **mer. 11 nov. (férié)** | 14,6 kWh la nuit au lieu de 0,6 ; 351 kWh un jour férié |
| **Grosse fuite d'air** (ven. 13, 12 h → dim. 15 nov., 6 h) | Usine, flux *Fuites d'air comprimé* ; Consommations, air | fuites doublées (jusqu'à 2 291 m³ par jour au lieu de ~940) |
| **Pic du lundi matin** (chaque lundi, 5 h → 7 h) | *Chaudière*, courbe sur 2 semaines | une bosse hebdomadaire de mazout (remise en température) |

![Panne de la formeuse, vendredi 6 novembre à 10 h](img:demo-panne-formeuse.png)

> **Jour férié.** Le 11 novembre, aucune pièce n'est produite : si le chauffage des moules est resté allumé, il se voit tout de suite dans la consommation.

## 2. Soleil, prix et facture

| Situation | Où | Ce qu'on voit |
|---|---|---|
| **Dimanche ensoleillé : le surplus solaire part au réseau** (dim. 15 nov., 12 h) | Usine, *Panneaux solaires* ; Facture | ≈ 50 kWh injectés dans la journée, revenu à 0,06 €/kWh, plus-value de l'heure positive |
| **Même soleil, mais en semaine** (mar. 17 nov.) | Usine / Consommations, électricité | tout est autoconsommé (120 kWh solaires), rien n'est injecté |
| **Journées couvertes** (mar. 10 et sam. 14 nov.) | Consommations, électricité | solaire quasi nul, réseau à 1 500 kWh ; part d'eau de pluie plus forte le 10 |
| **Prix de marché négatif** (dim. 15 nov., 9 h → 16 h) | [Prix](wiki:prix), Électricité, *Courbe* | la courbe passe sous zéro (jusqu'à −0,05 €/kWh) |
| **Pic de prix** (jeu. 12 nov., 16 h → 21 h) | Prix, *Courbe* | un maximum à 0,40 €/kWh |
| **Heures sans prix** (mar. 10 nov., 14 h → 20 h) | Facture | « 6 heures n'ont pas de tarif : leur coût n'est pas compté » ; jamais 0 € |
| **Changement de contrat** (1er nov.) | Prix, Électricité, *Historique* | trois versions : HP/HC, puis contrat dynamique indexé sur le marché, puis 2027 |
| **Ressources sans prix** (toujours) | Prix ; Consommations | « Sans prix » sur 8 ressources sur 13 ; bouton € indisponible, « pas de tarif » sur la fiche d'un équipement |

![La courbe des prix de l'électricité : changement de contrat, pic du 12 nov., prix négatif du 15 nov.](img:demo-prix.png)

## 3. Citerne, silo et stock de sel

Voir [Stocks livrés et pleins](wiki:stocks) pour le principe.

| Situation | Où | Ce qu'on voit |
|---|---|---|
| **Citerne presque vide** (aujourd'hui) | Usine, *Citerne mazout* | 1 923 L sur 10 000 : le camion prévu le 17/11 est en retard (attendu le 20) |
| **Plein partiel à chiffrer** (ven. 13 nov., 8 h) | Prix, *Pleins et livraisons* | 2 479 L livrés (camion à moitié plein), état **À chiffrer** |
| **Silo quasi vide, camion d'urgence** (30 oct. → 31 oct., 9 h) | Usine, *Silo de billes brutes* | 731 kg (6 %) puis un plein de 9 082 kg |
| **Silo bas aujourd'hui** (aujourd'hui) | Usine, Facture, Prix | 1 395 kg sur 12 000 ; trois pleins attendent leur prix |
| **Niveau et débitmètre ne s'accordent pas** (7 derniers jours) | Usine, panneau de la citerne | citerne **À surveiller** (écart d'environ 6 %), silo **Cohérent** (moins de 1 %) |
| **Stock sans capteur : niveau déduit** (aujourd'hui) | Usine, *Stock de sel* | **≈ 523 kg** sur 800, déduit du relevé de jauge du 1er nov. (260 kg), de la livraison du 5 nov. (500 kg) et des sorties mesurées |
| **Livraison saisie à chiffrer** (jeu. 5 nov., 10 h 15) | Prix, *Pleins et livraisons* (étiquette *saisie*) | 500 kg de sel, état **À chiffrer** ; celle du 5 oct. est chiffrée (0,31 €/kg, prix **fictif**) |
| **Relevé de jauge mensuel et recoupement** (1er du mois, 8 h) | Usine, panneau du *Stock de sel* | relevés de 225 kg (1er oct.) et 260 kg (1er nov.) ; écart d'environ 3 % : **À surveiller** |

![Silo de billes brutes presque vide, le 31 octobre à 8 h](img:demo-silo.png)

## 4. Capteurs, estimations et alertes

Voir [Origine de la valeur d'un flux](wiki:sources). Le plus simple : écran [Flux](wiki:flux), case **En alerte (4)**.

![Les quatre flux en alerte](img:demo-alertes.png)

| Situation | Où | Ce qu'on voit |
|---|---|---|
| **Compteur réseau principal en panne** (depuis le 17 nov., 14 h) | Flux : *Réseau → Tableau général* | bascule en cours : le compteur de secours fournit la valeur |
| **Bascules terminées** (réseau le 13 nov., chaudière le 12 nov.) | fiche du flux, étape *Contrôle* | lignes « Terminée » ; sur la chaudière, une estimation a pris le relais 6 heures (≈) |
| **Deux dérives en cours** | Flux : *Tableau général → Chaudière* (+19 %), *Compresseur → Prémousseur* (+22 %) | l'estimation s'écarte du capteur de plus de 15 % |
| **Une dérive fermée** | fiche *Adoucisseur → Osmoseur*, étape *Contrôle* | capteur encrassé (+30 %) du 5 au 14 nov., puis recalibré : l'écart disparaît |
| **Capteur posé en retard** (28 oct.) | fiche *Compresseur → Prémousseur* | avant : valeurs ≈ estimées ; après : mesurées |
| **Capteur en défaut** | fiche *Radiateur → Formeuse* | source « En défaut », l'estimation fait référence |
| **Relevé d'index oublié** (lundi 16 nov.) | fiche *Eau de ville → Adoucisseur* | bascule ouverte, valeurs ≈ estimées ; saisir le relevé manquant (**Saisir un relevé**) les remplace par des valeurs relevées |
| **Couverture très inégale** | Facture, bandeau *Couverture mesurée* | 72 % mesuré au global : électricité 99 %, air 16 %, eau osmosée 0 % |

![La fiche d'un flux : une dérive de 19 % entre une estimation et le compteur](img:sources-section.png)

> **À dire à l'oral.** Une estimation reste une estimation : pendant le chauffage des moules oublié, l'air de la formeuse (estimé à partir de son électricité) gonfle alors que l'air réel ne bouge pas. C'est exactement ce que les alertes de dérive sont faites pour attraper.

## 5. Données manquantes

| Situation | Où | Ce qu'on voit |
|---|---|---|
| **Coupure de communication globale** (23 oct., 14 h → 18 h) | Usine, curseur sur 15 h | 8 flux sur 33 seulement, message « Peu de flux actifs à cette heure » ; des bascules sur estimation ailleurs |
| **Remontée en retard** (jour de la reconstruction de la démo, 9 h → 15 h) | Usine, barre de temps | l'« instant présent » reste à l'heure d'avant tant que l'osmoseur n'a pas remonté ses valeurs |

![Coupure de communication du 23 octobre à 15 h](img:demo-trou.png)

> **Rôle « ouvrier ».** Cette personne ne voit aucun montant : ni prix, ni coûts, ni pleins. À tester avec un compte de ce rôle.
