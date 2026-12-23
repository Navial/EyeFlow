---
title: Le fichier du projet
parent: technique
order: 30
---
Toute la description d'un projet tient dans un fichier texte au format YAML. Ce que vous modifiez dans l'application y est écrit. On n'a besoin de l'ouvrir que pour déclarer un **rendement**, que l'application ne propose pas encore.

## Son contenu

| Clé | Contenu |
|---|---|
| `site` | code, nom, fuseau, devise, horaires, fermetures |
| `resources` | ressources : unité, famille, couleur |
| `zones` | zones ; `boundary: in` ou `out` pour l'extérieur |
| `entities` | équipements ; `level_sensor` pour une sonde de niveau |
| `flows` | flux : `from`, `to`, `resource`, `usage`, `max`, `sources` |
| `conversions` | rendements attendus |
| `tariffs`, `price_series` | prix et séries de prix |

## Où il se trouve

| Projet | Emplacement dans le conteneur `api` |
|---|---|
| par défaut | `/app/config/usine_demo.yaml` |
| les autres | `/app/projects/<code>.yaml` |

Les fichiers des autres projets sont dans un volume Docker : ils survivent aux mises à jour. Celui du projet **par défaut** fait partie du programme : une mise à jour le remplace par la version du dépôt. Pour une vraie usine, créez donc un [projet supplémentaire](wiki:usines).

## Le modifier

```bash
C="docker compose -f docker-compose.prod.yml"
$C cp api:/app/projects/mon_usine.yaml .
cp mon_usine.yaml mon_usine.avant.yaml
nano mon_usine.yaml
$C cp mon_usine.yaml api:/tmp/mon_usine.yaml
$C exec api flowmon check-config /tmp/mon_usine.yaml
$C exec api flowmon load-project /tmp/mon_usine.yaml
```

`check-config` signale les erreurs sans rien changer. `load-project` met la nouvelle version en place ; aucun redémarrage n'est nécessaire.

Prévenez vos collègues : ce qui est modifié dans l'application entre la copie et le renvoi serait perdu.

## Retirer un élément

Le plus simple est le bouton [Supprimer](wiki:ajouter) de l'application. Dans le fichier : supprimez ses lignes, ainsi que les flux et les prix qui le citent : `check-config` signale ceux que vous auriez oubliés. L'élément est **masqué** : il disparaît des écrans, son historique reste en base. Remettre les lignes le fait revenir.

## Déclarer un rendement

```yaml
conversions:
  - { entity: chaudiere, input: mazout, output: vapeur, nominal_ratio: 12.0 }
```

Ici, 12 kg de vapeur attendus par litre de mazout. La [fiche de l'équipement](wiki:couches) affiche alors le rendement constaté à côté de cette valeur.

## Deux précautions

- Ne changez jamais un **code** : l'historique y est attaché.
- Pour un nouveau prix, ajoutez un tarif avec une nouvelle date de début ; ne modifiez pas l'ancien.
