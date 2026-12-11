# Citerne de mazout simulée dans Home Assistant

Fichier : `flowmon_citerne.yaml`. Il fabrique dans HA un capteur `sensor.niveau_citerne_mazout` qui se comporte comme une vraie citerne de 10 000 L, pour tester toute la chaîne (HA → collecteur → flowmon) **avant** d'avoir le vrai capteur.

| Ce que fait la simulation | Valeur (exemple fictif) |
|---|---|
| Consommation de la chaudière | 32 L/h du lundi au vendredi, de 4 h à 22 h (heure de HA) ; rien sinon |
| Plein | lundi-vendredi à 10 h 00 si le niveau est sous 20 % : +60 % (6 000 L) en 6 paliers de 5 min |
| Niveau de départ (premier démarrage) | 45 % |
| Rapport du capteur | toutes les 5 minutes (unité `%`, `state_class: measurement`) |

Avec ces valeurs, le niveau passe sous 20 % après quatre à cinq jours ouvrés, puis un plein arrive le prochain jour ouvré à 10 h : on voit donc l'alerte « Stock bas » puis le plein à chiffrer dans flowmon.

> Les valeurs envoyées à flowmon sont des valeurs **réelles du point de vue de flowmon** (pas de pastille « simulé »). Elles vont dans l'usine `usine_pilote`, séparée de la démo : ne jamais brancher ce fichier sur une vraie usine cliente.

## Installer (une fois)

1. HA : installer le module **File editor** (ou Samba / Terminal & SSH) pour modifier les fichiers de configuration.
2. Dans `configuration.yaml`, ajouter (si ce n'est pas déjà fait) :
   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```
3. Créer le dossier `/config/packages/` et y copier **`flowmon_citerne.yaml`**.
4. *Outils de développement > YAML > Vérifier la configuration*, puis **Redémarrer** HA.
5. Au redémarrage, le niveau démarre à 45 %. Contrôler dans *Paramètres > Appareils et services > Entités* : `sensor.niveau_citerne_mazout` existe et affiche un niveau en %.
6. Vérifier que le **fuseau horaire de HA** est Europe/Brussels (*Paramètres > Système > Général*) : les horaires de consommation en dépendent.

## Brancher le collecteur

Dans la configuration du module « flowmon collector » (voir `collector/README.md`) :

```yaml
flowmon_url: https://bepos.be
flowmon_token: <le jeton fmi_ créé POUR l'usine usine_pilote>   # jamais dans le dépôt
sensors:
  - entity_id: sensor.niveau_citerne_mazout
    sensor: niv_citerne_mazout
    unit: "%"
interval_minutes: 5
catchup_days: 10
```

Le jeton se crée sur le serveur, pour l'usine pilote : `flowmon ingest-token create --name "Collecteur Raspberry" --project usine_pilote`.

## Utiliser

- **Plein tout de suite** (sans attendre 10 h) : *Paramètres > Automatisations et scènes > Scripts > « Citerne mazout : livrer un plein maintenant »* > Exécuter. Le niveau monte de 60 % en 25 minutes ; flowmon détecte le plein et demande son prix.
- **Changer le niveau à la main** : *Paramètres > Appareils et services > Entités > « Citerne mazout : niveau simulé (%) »* (réglage de l'entité d'aide). Un saut vers le haut sera vu comme un plein.
- **Arrêter la simulation** : désactiver l'automatisation « Citerne mazout simulée : consommation et pleins ». Le niveau reste stable (flowmon continue de recevoir le même niveau toutes les 5 minutes).
- **Ne rien changer au niveau 0** : un niveau à 0 arrête la simulation (HA ne fait plus baisser ni remplir). Remettre une valeur dans le réglage ci-dessus.

## Les autres capteurs de l'usine pilote

Paquet `flowmon_usine.yaml` (même dossier `/config/packages/`) : 26 capteurs simulés (énergie, vapeur, air, eau, matière, silo, solaire), avec 3 bascules et une dérive. Mode d'emploi complet : `tools/test_kit/SIMULATION_PILOTE.md`.

## Tester flowmon sans HA

`python tools\test_kit\essai_pilote.py historique ...` rejoue la **même simulation** (mêmes règles, à la décimale près) et l'envoie à flowmon ; `... verifier` contrôle ce qui s'affiche. Voir `tools/test_kit/SCENARIOS_PILOTE.md`.
