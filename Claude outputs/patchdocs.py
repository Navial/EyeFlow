"""Applique les corrections de doc du lot 2 au dossier donné (INT2 ou copie PC). Chaque remplacement doit trouver sa cible une fois."""
import sys, pathlib
root = pathlib.Path(sys.argv[1])
R = {
'CLAUDE.md': [
("Une perte = un flux `is_loss` vers une entité `kind = 'sink'`.",
 "Une perte = un flux `is_loss` (marqué « Output (perte) » à l'édition ; destination quelconque, en général une entité de la zone frontière `out`).\n"
 "- **Modèle sans rôle ni type** (lot 2, `NOTES_G.md`) : une entité n'a ni `kind`, ni `type`, ni `attributes` ; tout est déduit des lignes de flux. `flow.usage` dit comment la\n"
 "  DESTINATION utilise le flux : `consumption` (défaut), `transit` (tableau, collecteur) ou `storage` (stock) ; `flow.max_quantity` = consommation max par heure (ou capacité\n"
 "  du stock), dans l'unité de la ressource. `zone.boundary` (`in`|`out`|NULL) marque l'extérieur de l'usine (« Extérieur : Input / Output »). YAML : clés `usage`, `max`, `boundary`.\n"
 "  Migration `005_no_roles.sql`."),
("- Un stock (silo) est une entité `kind: storage`. Sans capteur de niveau (silo de polystyrène), son niveau n'est **pas mesuré** : il est calculé (`v_storage_level` =\n  `attributes.initial_level` + cumul entrées - sorties) et peut dériver.",
 "- Un stock (silo) = une entité qui a une entrée d'usage `storage` pour une ressource (capacité = `max`). Sans capteur de niveau (silo de polystyrène), son niveau n'est **pas mesuré** : il est calculé (`v_storage_level` =\n  0,5 × capacité au départ (valeur fixe) + cumul entrées - sorties) et peut dériver."),
("(flux sortant des entités `source` : achats moins injection)","(flux qui touchent une entité de la zone frontière `in` : achats moins injection)"),
("Une zone qui contient sources ET sorties (« Extérieur ») est scindée en deux groupes\n  (`buildStructure`).","Une zone = un groupe (les zones frontière « Extérieur : Input / Output » sont des zones comme les autres ; `nodeRoles` déduit origine / extérieur / stock)."),
("les entités `distribution` et `storage` sont des relais (pas de couche, sinon double compte).",
 "un équipement qui reçoit la ressource en `transit` ou `storage` est un relais (pas de couche de production, et ce qu'il reçoit n'est pas une consommation : sinon double compte) ; couche « consommation » = lignes d'usage `consumption`."),
("`ResourceChips` = légende groupée. ",""),
],
'NOTES_F.md': [("retenu s'il dépasse `attributes.refill_min` (défaut 3 % de la capacité)","retenu s'il dépasse 3 % de la capacité (seuil fixe depuis le lot 2)")],
'NOTES_A.md': [("revenu à `initial_level` à la fin","revenu à son niveau de départ (0,5 × capacité) à la fin")],
'NOTES_C.md': [
("(`attr.*`, `tariff.period.*`, `kind.*`, `group.*`...)","(`tariff.period.*`, `group.*`...)"),
("de type d'élément (`kind.*`), de catégorie de ressource (`group.*`), les caractéristiques de configuration (`attr.*`, repli lisible\n« puissance kw » -> « Puissance kw » pour une clé inconnue) sont des clés de dictionnaire.","de catégorie de ressource (`group.*`) sont des clés de dictionnaire."),
],
}
for name, reps in R.items():
    p = root / name
    if not p.exists(): print('absent', p); continue
    s = p.read_text(encoding='utf-8')
    for a, b in reps:
        if s.count(a) != 1: print('CIBLE', s.count(a), name, a[:60]); continue
        s = s.replace(a, b)
    p.write_text(s, encoding='utf-8', newline='\n')
