# Charte d'interface flowmon

Référence du nettoyage page par page (décidé le 07/12/2026, principes validés le 10/12/2026).
Chaque page est vérifiée contre cette charte avant d'être livrée. Une règle qui change ici change dans `DECISIONS.md`.

État : **proposition, à valider par Victor** (les points marqués « à valider »).

---

## 1. Qui regarde l'application

**En attente** (décision du 10/12/2026) : l'usage réel de chaque rôle (Administrateur, Responsable, Ouvrier, Lecteur)
sera fixé quand on en saura plus sur les utilisateurs du client. D'ici là, une seule exigence : une page de lecture
doit rester compréhensible sans formation.

## 2. Une page = une question

Une page répond à une question principale et au plus deux questions secondaires. Ce qui ne sert aucune
des trois questions sort de la page (vers une autre page ou nulle part).

| Page | Question principale | Questions secondaires | État |
|---|---|---|---|
| **Usine** | Que se passe-t-il dans l'usine maintenant (ou à l'heure choisie) ? | Où va chaque ressource ? Quel équipement regarder de plus près ? | à nettoyer (3) |
| **Consommations** | Qui consomme, quand, combien ? | Combien ça coûte par équipement ? Comment évolue un stock ? | fait |
| **Flux** | D'où vient la valeur de chaque flux, et peut-on s'y fier ? | Quel capteur est muet ? Quelle estimation a pris le relais ? | à nettoyer (5) |
| **Alertes** | Qu'est-ce qui demande une action, et laquelle ? | Qu'est-ce qui a déjà été vu ? Depuis quand ça dure ? | à nettoyer (4) |
| **Facture** | Combien l'usine paie, pour quoi, et est-ce que ça monte ? | Quels pleins restent à chiffrer ? | fait |
| **Prix** | À quel prix l'usine achète chaque ressource ? | Quels pleins restent à chiffrer ? | fait (textes : T5) |
| **Administration** | Qui a accès, qui a changé quoi, comment les capteurs sont branchés ? | Corriger une valeur fausse. | à nettoyer (6), avec O8 |
| **Paramètres** | Comment est réglée cette usine (nom, fuseau, horaires) ? | – | hors périmètre du nettoyage |
| **Documentation** | Comment ça marche ? | – | mise à jour à la passe finale |

Détail par page (contenu actuel, ce qui sert la question, propositions) : `PAGES.md`.

## 3. Règles sur les valeurs (déjà décidées)

1. **Absent n'est jamais 0.** Une valeur inconnue est vide : pas de barre, pas de point, un trou dans la courbe.
2. **On n'invente rien.** Aucune valeur, aucun seuil ni scénario codé en dur ; ce qui n'est pas implémenté n'apparaît pas.
3. **Prix inconnu ≠ 0 €.** Un coût sans prix connu est « — », jamais 0 €.
4. **Rien avant la première donnée réelle** de l'usine (estimations comprises).
5. **Une valeur estimée porte « ≈ »**, partout et de la même façon (avant le nombre : « ≈ 64 L »).
6. **Une valeur simulée est signalée** (« Valeur de démo ») ; une valeur réelle ne l'est jamais.
7. **Un trou est expliqué.** Quand une période n'a pas toutes ses valeurs, l'écran le dit en une phrase
   (« Données du … au … : 25 h sur 168 »), et un graphique garde toute la période choisie.

## 4. Vocabulaire

Un mot = un sens, le même sur toutes les pages. À valider : la colonne « Mot retenu ».

| Situation | Mot retenu | À remplacer (vu dans l'app) |
|---|---|---|
| Pas de valeur dans un tableau ou une carte | « — » | – |
| Pas de valeur sur une période, en phrase | « Aucune valeur » | « aucune valeur », « pas de mesures », « Pas de relevé » |
| Zone vide d'un graphique | « Aucune valeur » | « pas de mesures », « Pas de relevé » |
| Capteur qui n'a jamais rien envoyé | « Jamais reçu » | – |
| Capteur qui s'est tu | « Muet depuis {durée} » | à vérifier dans l'audit |
| Flux sans capteur déclaré | « Sans capteur » | – |
| Valeur venant d'une estimation | « Estimé » / « ≈ » | « Estimée » (accord variable) |
| Entrées et sorties d'un équipement | « Input » / « Output » (fiche : « Reçoit (Input) » / « Fournit (Output) ») | – |
| Remplissage d'un stock | « Plein » (détecté) / « Livraison » (saisie) | « Remplissage » |
| Heure la plus récente | « En direct » (point vert) / « Dernières données » | – |
| Usine hors horaires | « Fermée » | – |

## 5. Mise en page

- **En haut, la réponse.** La première chose lue répond à la question de la page (un chiffre, un état, une liste courte).
  Le détail vient en dessous.
- **Filtres sur une ligne**, au-dessus du contenu, dans le même ordre sur toutes les pages :
  usine, zones et équipements, ressources, période.
- **Une période choisie s'applique à toute la page.** Pas de deuxième période cachée dans un bloc.
- **Les réglages techniques ne sont pas sur les pages de lecture.** Un lien « Voir les sources » ou « Configurer »
  mène à la page qui les gère.
- **Un bouton dit ce qu'il fait** (« Acquitter », « Saisir une livraison », « Exporter en CSV ») ; le message qui suit
  reprend le même mot.
- **Une liste longue se filtre et se cherche** ; elle ne se pagine que si nécessaire.
- **Même élément, même aspect** : une ressource a la même icône et la même couleur partout ; un équipement est toujours
  un lien vers sa fiche Consommations.

## 6. États à prévoir sur chaque page

Chaque page est vérifiée dans ces cinq états sur l'usine pilote :

| État | Ce que l'écran doit faire |
|---|---|
| Données complètes | Répondre à la question en haut de page |
| Données partielles | Afficher ce qui est connu et dire ce qui manque (règle 3.7) |
| Aucune donnée | Une phrase qui dit pourquoi et quoi faire (« Aucun capteur n'a encore envoyé de valeur. Voir Administration > Capteurs. ») |
| Chargement | Un indicateur discret, sans faire sauter la mise en page |
| Erreur | Ce qui s'est passé et quoi faire, sans excuse ni code brut |

Et pour chaque rôle : une action sans droit est absente, pas grisée sans explication.

## 7. Textes

- Phrases courtes, verbes simples, pas de jargon interne (`source`, `fallback`, `stale`, `ingest` n'apparaissent pas à l'écran).
- Un terme du métier est expliqué une fois, au survol ou dans la documentation.
- Tout texte passe par l'i18n (en, fr, it) ; le français fait foi pour le sens, l'anglais pour les clés.
- Dates et nombres au format de la langue ; unités toujours affichées.

## 8. Comment une page est livrée

1. Audit de la page contre cette charte, dans les cinq états, sur l'usine pilote.
2. Liste de changements proposée à Victor (maquette si la mise en page bouge). Victor tranche.
3. Implémentation, tests au vert, captures avant / après.
4. Victor déploie et valide sur bepos.be. Décision notée dans `DECISIONS.md`.
