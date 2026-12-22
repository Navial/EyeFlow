---
title: Stocks livrés, livraisons et niveau
parent: guide
order: 38
---
Une citerne de mazout, un silo de billes de polystyrène, un petit stock de sel : ces **stocks sont remplis par un camion**, pas par un équipement de l'usine. flowmon suit leur niveau et leurs livraisons, pour que le coût de la ressource livrée soit juste. **La façon de connaître le niveau dépend du matériel installé** : trois cas.

![Trois façons de connaître le niveau d'un stock](img:stocks-trois-cas.png)

| Cas | Le niveau | Les livraisons | Dans la démo |
|---|---|---|---|
| **1. Avec capteur de niveau** | **lu** par le capteur, heure par heure | **détectées** : le niveau monte | citerne de mazout, silo de billes brutes |
| **2. Sans capteur** | **déduit** et affiché avec **≈** | **saisies** à la main (« Saisir une livraison ») | stock de sel de régénération |
| **3. Sans capteur, avec relevé de jauge** | recalé sur le niveau **lu** sur la jauge | idem | le sel, relevé de jauge chaque 1er du mois |

Le capteur de niveau est un **matériel déclaré** (comme un capteur de débit) : il a un code, un modèle, un état. Dans la démo il est **simulé** (état *Simulé*). Un stock livré **sans** capteur déclaré passe automatiquement en niveau déduit.

## Cas 1 : le capteur de niveau détecte les pleins

![Du niveau au plein chiffré](img:stocks-principe.png)

1. Un capteur de niveau donne le niveau du stock, heure par heure.
2. Quand le niveau **monte nettement** (au moins 3 % de la capacité) et **reste haut trois heures**, flowmon y voit une livraison et crée un **plein à chiffrer**. Le plein apparaît donc environ trois heures après le camion. Un saut de la sonde qui retombe avant n'est pas un plein.
3. Une fenêtre orange apparaît sur l'écran [Usine](wiki:usine) : **Quel prix ce plein a-t-il coûté ?**
4. Vous saisissez le **prix par unité** (par litre, par kilo…) ; le total s'en déduit. Un prix nul n'est jamais accepté : un prix inconnu n'est pas gratuit.
5. Le prix recalcule le coût de la ressource : l'**achat** apparaît dans la facture le jour du plein, et le **prix moyen** du stock sert à valoriser ce que consomment les équipements.

![Un plein détecté, en attente de prix](img:usine-plein-detecte.png)

Trois réponses possibles dans la fenêtre : **Enregistrer le prix**, **Plus tard** (le plein reste en attente), ou **Pas une livraison** si la hausse du niveau n'est pas un achat (la hausse n'est alors pas comptée, et les consommations déduites du niveau sont recalculées aussitôt).

> **Seuls les stocks livrés ont des pleins.** Un stock rempli par un équipement de l'usine (le silo de billes pré-expansées, alimenté par le prémousseur) n'en a jamais, même si sa ressource peut aussi être livrée ailleurs : une hausse de niveau y est une production, pas un achat.

## Où retrouver les pleins

L'écran [Prix](wiki:prix), section **Pleins et livraisons**, liste tous les pleins avec leur date, quantité, prix, total et leur état :

| État | Sens |
|---|---|
| **À chiffrer** | détecté, prix à saisir (**Saisir le prix**) |
| **Chiffré** | prix saisi (**Corriger** pour le changer) |
| **Pas une livraison** | écarté |

Un prix marqué **fictif** a été inventé par le simulateur pour l'historique : saisissez le vrai pour le remplacer. Les pleins à chiffrer sont aussi rappelés sur l'écran [Usine](wiki:usine) et sur l'écran [Facture](wiki:couts).

Qui peut chiffrer ? Les administrateurs et les responsables. Les lecteurs voient la liste sans pouvoir la modifier.

### Quand le capteur de niveau ne transmet plus

Beaucoup de sondes n'envoient une lecture que **lorsque le niveau change**. Un silence n'est donc pas forcément une panne : pendant l'**écart maximal** réglé pour ce capteur, flowmon garde la dernière lecture, en **pointillés**. Quand une nouvelle lecture arrive à un autre niveau, un trait pointillé droit relie les deux. La consommation déduite du niveau est alors répartie à parts égales sur la durée du silence : le total est juste, le détail heure par heure est une moyenne.

Au-delà de l'écart maximal, le capteur est considéré comme muet :

Un capteur qui se tait ne fait pas disparaître le stock : flowmon repart du **dernier niveau connu** (relevé du capteur, ou relevé de jauge s'il est plus récent) et applique la même règle que sans capteur : *+ livraisons saisies − sorties mesurées*. Le niveau s'affiche alors avec **≈**, la courbe passe en **pointillés** sur ces heures, et le panneau indique d'où part l'estimation. Dès que le capteur retransmet, il **reprend la main** : le niveau est de nouveau lu, en trait plein.

Capteur muet ou jamais reçu : le bouton **Saisir un relevé de jauge** apparaît dans le panneau du stock, pour donner à flowmon un nouveau point de départ. Sans point de départ, ou si une sortie n'est pas mesurée, le niveau reste **inconnu** (jamais 0). L'alerte « Stock bas » travaille sur ce niveau estimé.

## Cas 2 : sans capteur, on saisit les livraisons

Un stock sans capteur n'a **aucun moyen de voir une livraison arriver** : c'est à vous de la saisir. Sur l'écran [Prix](wiki:prix), section **Pleins et livraisons**, ou dans le panneau de détail du stock sur l'écran [Usine](wiki:usine), cliquez **Saisir une livraison** et indiquez :

* la **date et l'heure** de la livraison (pas dans le futur) ;
* la **quantité reçue** (strictement positive) ;
* le **prix par unité**, **facultatif** : laissez vide si vous ne le connaissez pas encore, la livraison attend alors son prix (**À chiffrer**) comme un plein détecté. Un prix nul est refusé.

La livraison saisie compte **une seule fois** : elle fait monter le niveau déduit, devient la mesure du flux de livraison de son heure, et une fois chiffrée crée les mêmes tarifs qu'un plein (achat dans la facture, prix moyen du stock). Une livraison saisie par erreur se supprime dans la liste (**Supprimer**). On ne peut pas saisir une livraison à l'heure d'un plein déjà détecté par le capteur : chiffrez ce plein à la place.

Le niveau est alors **déduit** : *dernier relevé de jauge + livraisons saisies − sorties mesurées*, heure par heure. Il est affiché avec **≈** (sur le nœud du stock, dans le panneau de détail et sur la courbe) pour rappeler qu'il est approximatif. Sans aucun relevé de jauge, **il n'y a pas de niveau** : flowmon ne devine pas un point de départ, il le dit et vous invite à relever la jauge. Si des mesures de sortie manquent, la déduction s'interrompt (niveau inconnu, jamais 0) jusqu'au relevé suivant.

## Cas 3 : le relevé de jauge recale le niveau

Tant que le niveau n'est que déduit, de petites erreurs s'accumulent (débitmètre qui lit un peu bas, livraison mal quantifiée). Relevez de temps en temps la **jauge** du stock (une fois par mois, par exemple) et saisissez-la : **Saisir un relevé de jauge** dans le panneau de détail du stock. Le niveau lu **remplace** le niveau déduit à cet instant et la déduction repart de lui. Un stock avec capteur n'a pas de relevé de jauge : le capteur relève déjà le niveau.

Les derniers relevés sont listés dans le panneau (un relevé saisi par erreur se supprime). Un relevé n'est pas accepté s'il est dans le futur ou au-dessus de la capacité du stock ; **0 est valable** (réservoir vide).

La saisie des livraisons et des relevés de jauge est réservée à ceux qui peuvent chiffrer (administrateurs et responsables) ; la liste est visible de ceux qui voient les coûts.

## Recouper les mesures

### Avec un capteur : niveau et débitmètre

Le panneau de détail d'un stock avec capteur compare, sur les **7 derniers jours** et hors heures de plein, la **baisse du niveau** (capteur de niveau) et la **sortie mesurée** (débitmètre). Les deux doivent s'accorder :

| Verdict | Écart |
|---|---|
| **Cohérent** | jusqu'à 3 % |
| **À surveiller** | de 3 à 8 % |
| **Incohérent** | au-delà de 8 % |
| **Pas assez de données** | trop peu d'heures sans plein pour conclure |

![Recoupement niveau / débitmètre](img:stocks-coherence.png)

Un écart durable signale un capteur de niveau décalé, un débitmètre mal étalonné, ou une fuite : c'est le bon moment de vérifier le matériel.

### Sans capteur : niveau déduit et jauge

À chaque relevé de jauge, flowmon compare le niveau **lu** à celui que la déduction **annonçait juste avant** (relevé précédent + livraisons − sorties mesurées). Le panneau montre les derniers relevés (niveau lu, niveau déduit, écart) sur les **3 derniers mois**. Un écart **positif** signifie que le stock est plus bas que prévu : le débitmètre de sortie lit trop peu, ou une livraison saisie est trop forte. Mêmes seuils que ci-dessus, l'écart étant rapporté à la sortie mesurée entre les deux relevés.

> **Côté fichier.** Un stock livré est un équipement de type stock dont l'entrée est calculée depuis une zone fournisseur (`boundary: in`). Le capteur de niveau se déclare sur l'équipement : `level_sensor: { code: niv_citerne_mazout, protocol: modbus, status: installed }` (sans bloc `level_sensor`, le stock est en niveau déduit). Les prix de pleins et de livraisons créent des tarifs dérivés `plein_<n>` / `plein_d<n>` (prix moyen du stock) et `achat_<n>` / `achat_d<n>` (facture du jour). Voir le [guide technique](wiki:technique).
