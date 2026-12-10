# Audit UI — étape 1 (10/12/2026)

Base : captures « avant » sur `usine_pilote` (Usine, Alertes, Règles, Flux, Prix > Remplissages ; Administration non capturable en local sans authentification) + relevé du vocabulaire dans `fr.ts`.
Aucun code modifié. Les corrections sont celles des étapes 2 à 6.

## 1. Vocabulaire : écarts à la charte (étape 2)

Règle : « Aucune valeur » pour toute absence de valeur ; « Plein » (détecté) / « Livraison » (saisie) ; « Jamais reçu », « Muet depuis {durée} », « Sans capteur », « Estimé / ≈ », « En direct ».

| Où | Texte actuel | Devient |
|---|---|---|
| Fiche stock (courbe) | « Pas de relevé », « Pas de relevé de niveau avant … » | « Aucune valeur », « Aucune valeur de niveau avant … » |
| Barre de temps | « Aucune mesure disponible » | « Aucune valeur disponible » |
| Panneau bilan | « Aucune mesure sur la période. » | « Aucune valeur sur la période. » |
| Écart (calque) | « Input sans aucune mesure », « n'a pas de mesure » | « Input sans aucune valeur », « n'a aucune valeur » |
| Bandeau usine vide | « Aucune mesure reçue pour l'instant. » | « Aucune valeur reçue pour l'instant. » |
| Paramètres | « Aucune mesure pour l'instant. » | « Aucune valeur pour l'instant. » |
| Flux (liste) | « Pas de valeur » (badge), « Pas de valeur de référence » | « Aucune valeur » |
| Sources | « Pas de valeur sur la période » | « Aucune valeur sur la période » |
| Légende conso | « pas de valeur » | « aucune valeur » |
| Prix | section « Remplissages » (titre, liens, 3 commentaires de code, 5 textes) | « Pleins et livraisons » |
| Prix | « Pas de prix à cette heure (… n'a pas de valeur) » | « Aucun prix à cette heure (… n'a aucune valeur) » |
| Alertes | « Aucune valeur reçue depuis {h} h » | déjà conforme |

Déjà conformes : « Aucune valeur » (conso, fiche, séries de prix), « Sans capteur », « Jamais reçu », « Plein ».
Manquants : « Muet depuis {durée} » n'existe nulle part (état de capteur à créer à l'étape 5).

## 2. Les 5 états par page

| Page | Complet | Partiel | Vide | Chargement | Erreur |
|---|---|---|---|---|---|
| Usine | OK | OK (flux sans valeur marqués) | bandeau « aucune valeur » OK | à vérifier | à vérifier |
| Alertes (liste) | OK | — | message « aucune alerte » à vérifier | texte « Chargement des alertes… » OK | à vérifier |
| Alertes (règles) | OK | — | — | OK | à vérifier |
| Flux | OK | OK | « sans source » OK | OK | à vérifier |
| Prix > pleins | OK | OK (à chiffrer / chiffré) | OK (`refill.list.empty`) | à vérifier | à vérifier |
| Administration | OK | — | à vérifier | OK | « indisponible » OK (serveur sans authentification) |

« À vérifier » = à tester en provoquant l'état (API coupée, projet vide) à l'étape 7 : l'audit actuel n'a pas pu les observer tous.

## 3. Constats par page (captures)

**Usine**
- Deux barres au-dessus du plan (filtres + barre de temps) puis une 3e ligne d'options du plan : trois étages avant d'arriver au plan. Le libellé « jeu. 10 déc., 01 h – 02 h » double la date et l'heure déjà choisies.
- Le bouton « Dernières données » reste sans point vert quand les données sont anciennes (ici : « Données jusqu'à mer. 9 déc., 04 h ») ; à confirmer en situation réelle sur bepos.be (corrigé en sync44).
- La fenêtre « Plein détecté » masque le bas du plan et la mini-carte.
- Lignes de ressources (Prix / Heure affichée / Aujourd'hui) : « — » partout quand il n'y a pas de prix : cohérent avec « absent ≠ 0 », mais répétitif ; à revoir à l'étape 3.

**Alertes**
- Chaque alerte n'a qu'un bouton « Acquitter » et « Détails » : pas de phrase d'action ni de lien vers l'endroit à regarder.
- Tri actuel non lisible (toutes « Information » ici) ; à trier par gravité puis date.
- Les noms de sources viennent de la config en anglais (« Softened-water flow meter », « Fixed rate during working hours ») : ils s'affichent tels quels dans un message en français. À traiter côté config du pilote (noms des sources), pas côté code.
- Onglet Règles : 7 grandes cartes avec tous les champs ouverts ; une règle = une carte entière. Se lit comme un formulaire, pas comme une liste.

**Flux**
- Colonne « Origine de la valeur » : un badge (« Estimée », « Pas de valeur », « Sans capteur ») sans la raison. « Pas de valeur » ne dit pas si le capteur n'a jamais parlé ou s'est tu.
- Même badge « Estimée » pour un débit fixe et un ratio sur un autre flux.

**Prix > Remplissages**
- Liste triée à chiffrer d'abord : OK. Aucun filtre.
- Texte d'introduction de 4 lignes avant le premier plein.
- Le bouton « Saisir une livraison » est visible sans le droit finance.edit à vérifier.

**Administration**
- Non vérifiable en local (serveur sans authentification) : à capturer sur bepos.be, ou avec un serveur local authentifié à l'étape 6.

## 4. Ce que l'audit change dans le plan

- Étape 2 : table de vocabulaire ci-dessus (≈ 12 textes + renommage de la section Remplissages). Pas de changement de logique.
- Étape 5 : l'état « Muet depuis {durée} » doit être calculé (dernière valeur du capteur) : donnée déjà disponible via `flow_source_value`, pas de migration.
- Hors périmètre code : noms anglais des sources du pilote (config YAML).
