---
title: Écran Coûts
parent: guide
order: 30
---
Ce que l'usine paie : la facture de la période, les pleins des stocks livrés (mazout, billes…) qui fixent leur coût, et ce que consomme chaque équipement en euros. L'écran ne dépend pas du filtre de zones.

![L'écran Coûts](img:couts.png)

> **Droits.** Les montants sont visibles par les administrateurs, responsables et lecteurs ; pas par le rôle « ouvrier ».

## Ce qu'on y trouve

1. **Trois repères** : facture nette, moyenne par jour, plus gros poste.
2. **Les remplissages** : les pleins des stocks livrés (citerne, silo…) détectés, avec leur date, leur quantité, leur prix et leur état (**à chiffrer**, **chiffré**, **pas une livraison**). C'est ici qu'on saisit ou corrige un prix (voir [Stocks livrés et pleins](wiki:stocks)) ; un prix marqué « fictif » a été inventé par le simulateur pour l'historique.
3. **La facture** par jour, semaine ou mois, empilée par ressource. L'injection du surplus solaire est un revenu : elle passe sous zéro.
4. **Le tableau par ressource.**
5. **Le coût par équipement** (vue « consommation ») : à ne **pas** additionner à la facture, il la répartit.

La période se choisit parmi 7, 30 ou 90 jours, le mois en cours ou des dates libres. Chaque bloc s'exporte en CSV (séparateur `;`, compatible Excel).

## Bon à savoir

- Le bandeau **Couverture mesurée** indique la part des quantités qui viennent d'une mesure et non d'une estimation ; un **≈** devant un montant signale un calcul fait en tout ou en partie sur des quantités estimées. Voir [Origine de la valeur d'un flux](wiki:sources).

- Les heures **sans tarif** sont signalées, jamais comptées pour zéro.
- Les prix eux-mêmes (électricité, eau, matières…) se définissent et s'historisent sur l'écran [Prix](wiki:prix) ; ici on ne chiffre que les pleins des stocks livrés.
- Chaque bloc se **replie** et se **déplace** : saisissez la poignée à gauche du titre pour réordonner l'écran à votre goût. L'ordre est mémorisé.
- Dans la démonstration, la série de prix du marché de l'électricité est produite par le simulateur (valeurs fictives). Sur une autre usine, une série se saisit à la main sur l'écran [Prix](wiki:prix) : rien ne la remplit automatiquement.
