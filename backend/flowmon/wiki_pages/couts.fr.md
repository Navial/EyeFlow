---
title: Écran Facture
parent: guide
order: 30
---
Combien l'usine paie, pour quoi, et est-ce que ça monte. L'écran (anciennement « Coûts ») ne dépend pas du filtre de zones.

![L'écran Facture](img:couts.png)

> **Droits.** Les montants sont visibles par les administrateurs, responsables et lecteurs ; pas par le rôle « ouvrier ».

## Ce qu'on y trouve

1. **Trois repères** : facture nette, moyenne par jour, plus gros poste.
2. **La facture** par jour, semaine ou mois, empilée par ressource. L'injection du surplus solaire est un revenu : elle passe sous zéro.
3. **Le tableau par ressource.**

La période se choisit parmi 7, 30 ou 90 jours, le mois en cours ou des dates libres. Le tableau par ressource s'exporte en CSV (séparateur `;`, compatible Excel).

## Bon à savoir

- Le bandeau **Couverture mesurée** indique la part des quantités qui viennent d'une mesure et non d'une estimation ; un **≈** devant un montant signale un calcul fait en tout ou en partie sur des quantités estimées. Voir [Origine de la valeur d'un flux](wiki:sources).

- Les heures **sans tarif** sont signalées, jamais comptées pour zéro.
- Quand des pleins de stocks livrés attendent leur prix, un rappel (« 2 pleins à chiffrer ») mène à la section **Pleins et livraisons** de l'écran [Prix](wiki:prix), où ils se chiffrent (voir [Stocks livrés et pleins](wiki:stocks)).
- Les prix eux-mêmes (électricité, eau, matières…) se définissent et s'historisent sur l'écran [Prix](wiki:prix).
- Le coût de chaque équipement se lit sur l'écran [Consommations](wiki:couches), en euros.
- Chaque bloc se **replie** et se **déplace** : saisissez la poignée à gauche du titre pour réordonner l'écran à votre goût. L'ordre est mémorisé.
- Dans la démonstration, la série de prix du marché de l'électricité est produite par le simulateur (valeurs fictives). Sur une autre usine, une série se saisit à la main sur l'écran [Prix](wiki:prix) : rien ne la remplit automatiquement.
