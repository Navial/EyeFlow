# Guide : installer le Raspberry Pi avec Home Assistant pour flowmon

Destinataires : Victor, et l'agent qui l'accompagne pendant l'installation.
État au 09/12/2026 : matériel reçu, **SSD pas encore arrivé**, 2 cartes micro SD de 128 Go disponibles.
Première fois que Victor touche à un Raspberry Pi : chaque terme technique est expliqué la première fois qu'il apparaît.

Règles à respecter (voir `CLAUDE.md` et `DECISIONS.md`) :
- **Aucun secret dans le dépôt** : mots de passe, jeton Home Assistant, jeton flowmon `fmi_…`, identifiants Tuya. Ils vont dans un gestionnaire de mots de passe ou un `.env` ignoré par git.
- **Ne rien inventer** : si un réglage dépend de l'usine (modèle du capteur de la citerne, réseau de l'usine), on le demande à Victor ou au client.
- **Victor commite lui-même.** L'agent ne fait ni commit ni push.

---

## 1. À quoi sert ce Raspberry Pi

```
 capteurs de l'usine ──► Home Assistant (sur le Raspberry Pi, dans l'usine) ──► Internet ──► flowmon (bepos.be)
 (Tuya, Zigbee, Wi-Fi…)    lit les capteurs, garde un historique horaire          envoi des lectures avec un jeton
```

- **Home Assistant (HA)** est un logiciel libre de domotique. Il sait parler à des centaines de marques de capteurs, garde leur historique et les affiche. Ici, il sert de **passerelle** : il collecte les mesures dans l'usine.
- **flowmon** reçoit ces mesures par son API d'envoi (`POST /api/v1/ingest/readings`), avec un **jeton** propre à l'usine (voir la page de doc `capteurs` de flowmon).
- Le **collecteur** (tâche O9) est un module complémentaire de HA qui lit les capteurs et les envoie à flowmon : section 10 et `collector/README.md`.
- Premier vrai capteur visé : **le niveau de la citerne de mazout**. Modèle, unité (cm, %, L), forme et capacité de la citerne : **inconnus à ce jour**, à demander au client.

---

## 2. Notions de base

| Terme | Ce que c'est |
|---|---|
| **Raspberry Pi 5** | Un petit ordinateur complet sur une seule carte (processeur, mémoire vive, réseau, USB). Il n'a pas de disque : son système démarre depuis une carte micro SD, un SSD ou une clé USB. |
| **RAM (mémoire vive)** | Mémoire de travail. 4 Go suffisent largement pour Home Assistant. |
| **Carte micro SD** | Petite carte mémoire. Pratique pour démarrer, mais elle s'use avec les écritures répétées, et HA écrit beaucoup (historique). C'est pourquoi on veut un SSD à terme. |
| **SSD NVMe** | Disque rapide et durable. « NVMe » est le langage qu'utilise le disque ; « M.2 » est son format (une barrette) ; 2230, 2242, 2280 sont ses longueurs en mm (22 mm de large, 30 à 80 mm de long). |
| **PCIe** | La liaison rapide entre le processeur et le SSD. Le Pi 5 a un petit connecteur PCIe relié au SSD par une **nappe** (câble plat souple). |
| **HAT / carte d'extension** | Une carte qui se pose sur le Pi. Ici, la **Geekworm X1001** porte le SSD (2230 à 2280). Elle respecte mal la norme officielle « HAT+ », donc le Pi ne la détecte pas tout seul au démarrage : il faut un réglage (`PCIE_PROBE=1`, section 6). |
| **Bootloader / EEPROM** | Le tout premier programme qui s'exécute à l'allumage. Il est stocké dans une petite puce mémoire du Pi (l'EEPROM) et décide **où** chercher le système : carte SD, USB, SSD… dans un ordre réglable (`BOOT_ORDER`). |
| **Image système** | Un fichier qui contient un système d'exploitation complet, prêt à être **écrit** (« flashé ») sur une carte SD ou un SSD. Flasher efface tout le support. |
| **Raspberry Pi Imager** | Le logiciel officiel, gratuit, pour flasher une image sur une carte SD depuis un PC. |
| **Raspberry Pi OS** | Le système « normal » du Pi (un Linux). On s'en sert seulement comme **outil** pour régler le démarrage et préparer le SSD (section 6). |
| **Home Assistant OS (HAOS)** | Système dédié à Home Assistant, maintenu par l'équipe HA. Il se met à jour tout seul et se gère par le navigateur. **C'est la méthode recommandée** et celle qu'on utilise. |
| **Supervisor** | La partie de HAOS qui gère les mises à jour, les sauvegardes et les modules complémentaires. |
| **Module complémentaire (add-on / app)** | Un programme supplémentaire installé depuis HA (accès à distance, éditeur de fichiers…). |
| **Intégration** | Le « pilote » qui permet à HA de parler à une marque ou un protocole (Tuya, Zigbee…). |
| **Entité** | Une mesure ou une commande dans HA, par exemple `sensor.niveau_citerne`. Un appareil peut avoir plusieurs entités. |
| **`state_class`** | Une étiquette d'une entité capteur qui dit à HA comment garder son **historique long terme** (statistiques horaires). Sans elle, HA ne garde que ~10 jours de détail. `measurement` = valeur instantanée (niveau, température) ; `total_increasing` = compteur qui ne fait que monter (kWh, m³). Le collecteur flowmon lit l'historique détaillé (pas ces statistiques) ; la `state_class` reste conseillée. |
| **Adresse IP / DHCP** | L'adresse du Pi sur le réseau. Le **DHCP** est le service de la box ou du routeur qui distribue les adresses. Une **réservation DHCP** donne toujours la même adresse au Pi : à faire dans la box, pas dans le Pi. |
| **`homeassistant.local`** | Le nom sous lequel le Pi se présente sur le réseau local ; on l'ouvre dans le navigateur sur le port 8123 : `http://homeassistant.local:8123`. |
| **SSH** | Accès en ligne de commande à distance. Utile pour Raspberry Pi OS ; pas nécessaire pour HAOS au quotidien. |

---

## 3. Le matériel et sa compatibilité

| Élément | Rôle | Point d'attention |
|---|---|---|
| Raspberry Pi 5 (4 ou 8 Go) | L'ordinateur | — |
| Alimentation officielle **27 W USB-C** | Courant | Indispensable : le Pi 5 + SSD tire plus qu'un chargeur de téléphone. Une alimentation trop faible donne des plantages aléatoires et un éclair ⚡ à l'écran. |
| Refroidisseur actif officiel (Active Cooler) | Ventilateur | Le boîtier P579 n'en a pas d'origine. Se monte **avant** la carte X1001. |
| Geekworm **X1001** + boîtier métal **P579** | Porte le SSD | Pas « HAT+ » : réglage `PCIE_PROBE=1` nécessaire. Geekworm ne garantit officiellement que Raspberry Pi OS ; HAOS fonctionne en pratique, mais des erreurs d'entrée/sortie ont été signalées **hors boîtier métal** : garder le Pi **dans le boîtier fermé**. |
| SSD NVMe M.2 (2230 à 2280) | Stockage durable | **Pas encore reçu.** Vérifier qu'il est NVMe (pas SATA) et M-key. |
| 2 cartes micro SD 128 Go | Démarrage, outil | Voir l'usage de chacune en section 4. |
| Câble Ethernet | Réseau | **Préférer le câble au Wi-Fi** pour une installation fixe en usine. |

Pas besoin d'écran ni de clavier : tout se fait par le navigateur. Un écran en **micro HDMI** aide seulement en cas de panne au démarrage.

---

## 4. Faut-il attendre le SSD ? Non.

Home Assistant propose officiellement de **démarrer sur la carte SD et de déplacer ses données sur un SSD plus tard** (« Déplacer le disque de données », section 6, option A). C'est même la configuration que la communauté HA conseille pour un Pi 5 avec SSD. Donc :

1. **Maintenant** : HAOS sur la **carte SD n°1**. On découvre HA, on règle le réseau, les sauvegardes, Tuya.
2. **À l'arrivée du SSD** : on le monte et on y **déplace les données**. Rien n'est perdu.

La **carte SD n°2** sert d'**outil** : on y met Raspberry Pi OS pour mettre à jour le bootloader et vérifier que le SSD est bien vu (section 6). Elle reste ensuite dans un tiroir comme carte de secours.

Note : 128 Go est largement suffisant ; HAOS n'en utilise que quelques Go au début.

---

## 5. Étape 1 : installer Home Assistant OS sur la carte SD n°1

Avant de commencer : un PC avec un lecteur de cartes, le Pi, l'alimentation, le câble réseau branché sur la box.

1. **Monter le Pi** (sans le SSD pour l'instant) : refroidisseur actif collé sur le processeur et branché sur le connecteur « FAN », puis le Pi dans le boîtier. La X1001 peut être montée tout de suite, sans SSD, ou plus tard.
2. **Installer Raspberry Pi Imager** sur le PC (site officiel raspberrypi.com/software).
3. Dans Imager : *Appareil* = **Raspberry Pi 5** ; *Système* = **Other specific-purpose OS > Home automation > Home Assistant** (libellés en anglais dans Imager) ; *Stockage* = **la carte SD n°1** (vérifier deux fois : tout est effacé).
4. Écrire, attendre la vérification, éjecter la carte.
5. Carte dans le Pi, câble réseau branché, **alimentation en dernier**. Le Pi démarre tout seul (il n'y a pas d'interrupteur à actionner).
6. Attendre **5 à 20 minutes** : au premier démarrage, HA se télécharge et s'installe.
7. Sur le PC, ouvrir `http://homeassistant.local:8123`. Si ce nom ne répond pas : chercher l'adresse IP du Pi dans l'interface de la box (appareil nommé « homeassistant ») et ouvrir `http://<adresse-ip>:8123`.
8. **Créer le compte propriétaire.** Mot de passe fort, gardé dans un gestionnaire de mots de passe. Fuseau horaire : **Europe/Brussels**. Emplacement : celui de l'usine (sert au calcul du lever du soleil ; on peut le mettre approximatif).
9. **Mettre à jour** : Paramètres > Système > Mises à jour. Installer ce qui est proposé.

Vérification : la page d'accueil de HA s'affiche, *Paramètres > Système > Matériel* indique un Raspberry Pi 5.

---

## 6. Étape 2 (à l'arrivée du SSD) : passer sur le SSD

Deux options. **Choisir A** sauf raison particulière.

### Préparation commune : bootloader à jour et SSD visible (carte SD n°2)

Le bootloader doit être récent et savoir chercher le SSD.

1. Éteindre HA proprement (*Paramètres > Système > ⋮ > Arrêter le système*), débrancher.
2. Monter le SSD sur la X1001, nappe PCIe bien enfoncée **dans le bon sens** des deux côtés (c'est la cause n°1 de « SSD non vu »).
3. Avec Imager, écrire **Raspberry Pi OS Lite (64-bit)** sur la carte SD n°2. Dans les réglages d'Imager (roue dentée ou « Modifier les réglages ») : activer **SSH**, définir un nom d'utilisateur et un mot de passe.
4. Démarrer le Pi sur cette carte. Se connecter en SSH depuis le PC : `ssh <utilisateur>@<adresse-ip>`.
5. Mettre à jour : `sudo apt update && sudo apt full-upgrade -y`, puis `sudo rpi-eeprom-update -a` et redémarrer (`sudo reboot`).
6. Régler le bootloader : `sudo rpi-eeprom-config --edit`, et s'assurer d'avoir ces deux lignes :
   ```
   BOOT_ORDER=0xf416
   PCIE_PROBE=1
   ```
   - `BOOT_ORDER` se lit **de droite à gauche** : `6` = SSD NVMe d'abord, puis `1` = carte SD, puis `4` = USB, puis `f` = recommencer. Donc **le SSD est prioritaire**, la carte SD ne sert que si le SSD ne démarre pas.
   - `PCIE_PROBE=1` : oblige le bootloader à chercher le SSD sur la X1001 (qui ne s'annonce pas elle-même).
   Enregistrer (Ctrl+O, Entrée, Ctrl+X), redémarrer.
7. Vérifier que le SSD est vu : `lsblk` doit afficher une ligne `nvme0n1`. Si non : couper, revérifier la nappe, réessayer.

### Option A (recommandée) : HA démarre sur la carte SD n°1, ses données vont sur le SSD

1. Éteindre, retirer la carte SD n°2, remettre la **carte SD n°1** (HAOS). Démarrer.
2. Dans HA : *Paramètres > Système > Stockage > ⋮ > Déplacer le disque de données*, choisir le SSD. HA copie ses données et redémarre.
3. Avec `BOOT_ORDER=0xf416`, le Pi essaie le SSD d'abord : le SSD ne contient que des données (pas de système), donc il démarre sur la carte SD. C'est voulu.

Avantage : méthode officielle, rien à refaire. La carte SD n'est presque plus sollicitée (le gros des écritures va sur le SSD).

### Option B : tout sur le SSD (sans carte SD)

1. Faire une **sauvegarde complète** de HA et la télécharger sur le PC (section 8).
2. Démarrer sur la carte SD n°2 (Raspberry Pi OS), installer Imager sur le Pi (`sudo apt install rpi-imager`) et y écrire Home Assistant OS **sur le SSD**.
3. Éteindre, **retirer toutes les cartes SD**, démarrer : le Pi démarre sur le SSD.
4. Pendant la création du compte, choisir **« Restaurer depuis une sauvegarde »** avec le fichier du PC.

Attention : ne jamais laisser une carte SD **démarrable** dans le Pi quand il tourne sur le SSD. Une mise à jour du bootloader par HAOS a déjà remis l'ordre « carte SD d'abord » et fait démarrer le Pi sur la carte (problème signalé en 2026 sur le GitHub de HAOS).

---

## 7. Étape 3 : réseau et accès

1. **Adresse fixe** : dans la box (à la maison pour les essais, puis dans l'usine), faire une **réservation DHCP** pour le Pi. Ne pas régler d'adresse fixe dans HA sans savoir quel réseau aura l'usine.
2. **Le Pi va déménager** : il sera préparé chez Victor puis installé dans l'usine. Le réseau change alors : avec le DHCP, il prend automatiquement une adresse du réseau de l'usine. Demander au client : prise réseau disponible près du tableau électrique ou des capteurs, filtrage éventuel de la sortie Internet.
3. **Accès à distance** (pour intervenir sans aller à l'usine) : **à décider avec Victor**, ne rien installer sans son accord. Les deux choix courants :
   - **Home Assistant Cloud (Nabu Casa)** : abonnement payant, le plus simple, soutient le projet HA.
   - **Tailscale** (module complémentaire) : réseau privé gratuit pour un petit usage, demande un compte Tailscale.
   Ne **jamais** ouvrir un port de la box de l'usine vers HA.
4. **Vérifier que HA atteint flowmon** : la vérification affichée au démarrage du collecteur (section 10) le teste.

---

## 8. Étape 4 : sauvegardes

1. *Paramètres > Système > Sauvegardes* : activer les **sauvegardes automatiques** (par exemple chaque jour, en garder 7).
2. Choisir un **emplacement hors du Pi** (partage réseau, Google Drive via module, ou Home Assistant Cloud). Une sauvegarde qui reste sur la carte SD meurt avec elle.
3. Noter la **clé de chiffrement** des sauvegardes dans le gestionnaire de mots de passe : sans elle, la sauvegarde est inutilisable.
4. Faire une sauvegarde manuelle avant chaque changement important (passage au SSD, ajout d'une intégration).

---

## 9. Étape 5 : les capteurs

### Tuya (ce que le client utilise aujourd'hui)

Trois façons de relier des appareils Tuya à HA :

| Méthode | Fonctionnement | Pour / contre |
|---|---|---|
| **Intégration officielle « Tuya »** (incluse dans HA) | Passe par les serveurs Tuya (le « cloud »). | La plus simple : on se connecte avec l'application Smart Life / Tuya. Dépend d'Internet et des serveurs Tuya. |
| **Tuya Local** (`make-all/tuya-local`) | Parle à l'appareil directement sur le réseau local. | Marche sans Internet, plus rapide. Installation via **HACS** (magasin communautaire), demande la « clé locale » de chaque appareil. |
| **LocalTuya** (forks) | Même idée que Tuya Local. | Plusieurs versions concurrentes, entretien variable. |

**Recommandation pour démarrer : l'intégration officielle Tuya**, pour voir vite ce que les capteurs existants remontent. Passer en local seulement si la dépendance au cloud pose problème.

### Ce qu'il faut vérifier pour chaque capteur utile à flowmon

Dans *Paramètres > Appareils et services > Entités*, ouvrir l'entité, puis *Paramètres* et *Attributs* :
- **unité** (`unit_of_measurement`) : par exemple `%`, `cm`, `L`, `kWh` ;
- **`state_class`** : doit valoir `measurement` (niveau) ou `total_increasing` (compteur). Si elle manque, HA ne garde pas l'historique long terme (statistiques) ; le collecteur flowmon fonctionne quand même (il lit l'historique détaillé), mais elle reste conseillée. On peut l'ajouter dans HA (*personnalisation* de l'entité), ou créer un capteur dérivé (modèle / « template ») qui l'a ;
- **régularité** : la valeur change-t-elle bien ? *Outils de développement > Statistiques* doit lister l'entité.

Pour la **citerne de mazout** : noter le **nom de l'entité**, son unité et la fréquence de mise à jour. Si le capteur mesure une hauteur (cm), flowmon ne convertit pas encore une hauteur en volume : le noter, la conversion dépend de la forme de la citerne (à demander au client).

### Futurs capteurs

Les nouveaux capteurs choisis pour l'usine doivent, si possible, **fonctionner en local** (Zigbee, Wi-Fi avec intégration locale, Modbus) et exposer une `state_class`. Une clé **Zigbee** USB sur le Pi permet d'ajouter des capteurs Zigbee sans passerelle Tuya ; à discuter avec Victor avant tout achat.

---

## 10. Étape 6 : le collecteur flowmon

Le collecteur est un **module complémentaire** de HA, dans le dépôt (`collector/`). Pas à pas complet, cas d'un dépôt GitHub privé et limites : **`collector/README.md`**.

1. **flowmon** : le capteur est déclaré dans le fichier d'usine (citerne : `level_sensor:` avec `status: installed`, page de doc `capteurs`), et un jeton d'envoi existe : `flowmon ingest-token create --name "Collecteur Pi usine" --project <code_usine>`. Le jeton va dans le gestionnaire de mots de passe, **jamais dans le dépôt**.
2. **HA** : *Paramètres > Modules complémentaires > Boutique > ⋮ > Dépôts*, ajouter `https://github.com/Navial/EyeFlow`, installer **flowmon collector** (le Pi le construit en quelques minutes).
3. **Configuration** du module : adresse de flowmon, jeton, et la liste `entité HA → code du capteur flowmon` (ex. `sensor.niveau_citerne → niv_citerne_mazout`). Pas de jeton HA à créer : le module passe par le Supervisor.
4. **Démarrer**, puis lire l'onglet **Journal** : la vérification de départ indique l'unité, la `state_class` et le **dernier rapport** de l'entité, et si flowmon connaît le code du capteur.
5. Pour la citerne, regarder dans ce journal si le « dernier rapport » avance quand le niveau ne bouge pas. S'il n'avance pas (capteur qui ne rapporte qu'au changement), flowmon aura des heures sans niveau : en parler avant de toucher au réglage `max_gap_minutes` du capteur (README, section 6).

L'utilisateur HA « flowmon » (non administrateur, accès local) et son jeton longue durée servent au **mode script** (tests depuis une autre machine) ou à limiter les droits du module (option `ha_token`).

## 11. Problèmes fréquents

| Symptôme | Cause probable | Que faire |
|---|---|---|
| `homeassistant.local:8123` ne répond pas | Première installation en cours, ou nom non résolu | Attendre 20 min ; utiliser l'adresse IP vue dans la box. |
| Éclair ⚡ à l'écran, redémarrages aléatoires | Alimentation trop faible | Utiliser l'alimentation officielle 27 W. |
| SSD non vu (`lsblk` sans `nvme0n1`) | Nappe mal mise, `PCIE_PROBE=1` absent, SSD SATA | Revoir la nappe, l'EEPROM, le type de SSD. |
| Erreurs disque, plantages avec le SSD | Perturbations sur la liaison PCIe | Pi dans le **boîtier métal fermé** ; à défaut, forcer le PCIe en Gen 2 (c'est le réglage par défaut ; ne pas activer le Gen 3). |
| Le Pi démarre sur la carte SD au lieu du SSD | Ordre de démarrage remis à zéro par une mise à jour | Retirer la carte SD (option B) ; revérifier `BOOT_ORDER`. |
| Une entité n'apparaît pas dans *Statistiques* | Pas de `state_class` | Voir section 9. |
| Le Pi chauffe | Ventilateur non branché | Vérifier le connecteur FAN. |

---

## 12. Liste de contrôle finale

- [ ] HAOS installé, à jour, compte propriétaire créé (mot de passe dans le gestionnaire).
- [ ] Fuseau Europe/Brussels.
- [ ] Réservation DHCP dans la box.
- [ ] Sauvegardes automatiques hors du Pi + clé de chiffrement notée.
- [ ] (À l'arrivée du SSD) bootloader à jour, `BOOT_ORDER=0xf416`, `PCIE_PROBE=1`, données déplacées sur le SSD.
- [ ] Intégration Tuya ajoutée ; capteurs existants listés avec entité, unité et `state_class`.
- [ ] Entité de la citerne identifiée (ou noté qu'elle manque) ; questions au client listées : modèle, unité, forme et capacité de la citerne, prise réseau, filtrage Internet.
- [ ] Accès à distance : décision de Victor notée dans `DECISIONS.md`.
- [ ] Collecteur installé et démarré ; journal sans erreur ; lectures visibles dans flowmon (`/api/v1/sensors`).
- [ ] Ce qui a été fait et décidé reporté dans `DECISIONS.md` (par Victor) ; rien de secret écrit dans le dépôt.

---

## Sources

- Home Assistant, installation sur Raspberry Pi : https://www.home-assistant.io/installation/raspberrypi
- Home Assistant OS 12 (prise en charge du Pi 5) : https://www.home-assistant.io/blog/2024/02/26/home-assistant-os-12-support-for-raspberry-pi-5/
- Communauté HA, HAOS sur SSD NVMe avec un Pi 5 : https://community.home-assistant.io/t/installing-home-assistant-os-on-an-nvme-drive/692913
- Communauté HA, démarrer sur la carte SD et déplacer les données : https://community.home-assistant.io/t/boot-home-assistant-off-pi-5-nvme-disk-instead-of-the-sd-card/716038
- HAOS, ordre de démarrage modifié par une mise à jour du bootloader : https://github.com/home-assistant/operating-system/issues/4811
- Geekworm X1001 : https://wiki.geekworm.com/X1001 et FAQ démarrage NVMe : https://wiki.geekworm.com/NVMe_SSD_boot_with_the_Raspberry_Pi_5
- Jeff Geerling, démarrage NVMe sur Pi 5 (`BOOT_ORDER`, `PCIE_PROBE`) : https://www.jeffgeerling.com/blog/2023/nvme-ssd-boot-raspberry-pi-5
- Tuya Local : https://github.com/make-all/tuya-local
