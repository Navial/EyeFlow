#!/usr/bin/env python3
"""Met à jour README/CLAUDE/NOTES_G/YAML (commentaires) pour le lot « fiches d'équipement + machine -> équipement ». Idempotent, sans écraser."""
import re, sys, pathlib
root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else '.')

RULES = [
    (r"\bpar machine\b", "par équipement"), (r"\bPar machine\b", "Par équipement"),
    (r"Zones et machines", "Zones et équipements"), (r"zones/machines", "zones/équipements"),
    (r"zone > machine", "zone > équipement"), (r"zones, machines,", "zones, équipements,"),
    (r"\bd'une machine\b", "d'un équipement"), (r"\bD'une machine\b", "D'un équipement"),
    (r"\bd'une machine\b", "d'un équipement"),
    (r"\bcette machine\b", "cet équipement"), (r"\bCette machine\b", "Cet équipement"),
    (r"\bUne machine\b", "Un équipement"), (r"\bune machine\b", "un équipement"),
    (r"\bla machine\b", "l'équipement"), (r"\bLa machine\b", "L'équipement"),
    (r"\bchaque machine\b", "chaque équipement"), (r"\bChaque machine\b", "Chaque équipement"),
    (r"\bles machines\b", "les équipements"), (r"\bLes machines\b", "Les équipements"),
    (r"\bdes machines\b", "des équipements"), (r"\bde machines\b", "d'équipements"),
    (r"\bPlusieurs machines\b", "Plusieurs équipements"), (r"\bsur une machine\b", "sur un équipement"),
    (r"\bentre machines\b", "entre équipements"), (r"\bses machines\b", "ses équipements"),
    (r"\bToutes les machines\b", "Tous les équipements"), (r"\btoutes ses machines\b", "tous ses équipements"),
    (r"\bmachines\b", "équipements"), (r"\bmachine\b", "équipement"), (r"\bMachine\b", "Équipement"),
]
KEEP = re.compile(r"(`[^`]*`)")          # le code entre accents graves ne change pas (MachineSankey, copy_machines...)

def prose(line: str) -> str:
    parts = KEEP.split(line)
    for i in range(0, len(parts), 2):
        for a, b in RULES:
            parts[i] = re.sub(a, b, parts[i])
    return "".join(parts)

def patch(name, fn):
    p = root / name
    raw = p.read_bytes()
    crlf = b"\r\n" in raw
    text = raw.decode("utf-8").replace("\r\n", "\n")
    new = fn(text)
    if new != text:
        p.write_bytes((new.replace("\n", "\r\n") if crlf else new).encode("utf-8"))
        print("modifié :", name)
    else:
        print("déjà à jour :", name)

FIX = [("; chacune consomme", "; chacun consomme"), ("toutes ses équipements", "tous ses équipements"),
       ("du fichier la **désactive** (elle disparaît", "du fichier le **désactive** (il disparaît"),
       ("Retirer un équipement = la", "Retirer un équipement = le"),
       ("réseau, équipement, cuve, sortie", "réseau, chaudière, cuve, sortie"), ("(source, équipement...)", "(source, chaudière...)")]

def fixes(text):
    for a, b in FIX:
        text = text.replace(a, b)
    return text

def whole(text):
    return fixes("\n".join(prose(l) for l in text.split("\n")))

def readme(text):
    text = text.replace("Écran Coûts (facture, comparaison de contrats, coût par machine)", "Écran Coûts (facture, pleins de citerne, coût par équipement)")
    text = text.replace("| 6. Documentation | `/wiki/config`, `/wiki/pages`", "| 6. Documentation | `/wiki/equipment/{code}` (GET lit, PUT écrit la fiche d'un équipement), `/wiki/config`, `/wiki/pages`") if "/wiki/equipment/" not in text else text
    return whole(text)

def yaml_comments(text):
    out = []
    for l in text.split("\n"):
        out.append(prose(l) if l.lstrip().startswith("#") else l)
    return fixes("\n".join(out))

NOTE = """
## Lot 7 — fiches d'équipement et mot « équipement » (15 nov. 2026)

- **Vocabulaire** : on ne dit plus « machine » nulle part dans l'application (demande du client) mais « équipement » : interface en/fr/it, documentation, textes de l'API. Les identifiants de code, les clés `layersView: 'machine'` (localStorage) et le champ d'API `copy_machines` ne changent pas (compatibilité). Dans les anciennes notes, « machine » se lit « équipement ». En italien, le mot choisi est « apparecchiatura » : à faire relire.
- **Écran Coûts** : la comparaison de contrats n'existe plus (déjà retirée du code) ; la documentation (Coûts, Accueil, Guide) ne la mentionne plus. Les pleins de citerne se chiffrent sur l'écran Coûts, pas dans Administration.
- **Équipement ↔ documentation** : chaque équipement peut avoir UNE page de documentation (colonne `wiki_page.entity_code`, index unique partiel ; migration `012_wiki_equipment.sql`, par projet, idempotente ; `db/schema.sql` section 7). Titre = nom de l'équipement dans la langue d'écriture, corps = la description en Markdown. La PREMIÈRE description non vide écrite (formulaire d'équipement, champ « Documentation », ou page de la documentation) crée la page, sous la page `equipements` (« Fiches d'équipement », livrée dans `wiki_pages/equipements.fr.md`, créée au besoin).
- **API** : `GET /wiki/equipment/{code}?lang=` (`data.read`) renvoie `{code, page|null}` ; `PUT /wiki/equipment/{code}` (`wiki.edit`, corps `{lang, body, base_rev}`) crée ou met à jour (409 si la révision est périmée). La description YAML n'est plus écrite par l'éditeur ; les anciennes descriptions du fichier d'usine servent de repli dans le panneau et `flowmon load-docs` les adopte UNE fois en fiches (langue `fr`) ; ensuite la fiche fait foi.
- **Interface** : panneau de l'écran Usine = section « Documentation » (début de la fiche + « Lire la fiche complète ») ; formulaire d'équipement = éditeur riche (visible si droit `wiki.edit`, ou authentification désactivée) ; éditeur de la documentation = bouton « Lien vers un équipement » (clé à molette) ; page de fiche = bouton « Voir dans l'usine ».
- **Lien vers un équipement** : adresse `#/usine?entity=<code>` (le Markdown accepte maintenant les liens `#/...`). Au clic : écran Usine, panneau de l'équipement ouvert, diagramme cadré sur lui et ses voisins (filtre levé si l'équipement était masqué). La documentation sert ainsi de moteur de recherche d'équipements dans une grande usine.
- **À faire sur le serveur** : redéployer ; la migration 012 s'applique au démarrage ; `flowmon load-docs` (automatique) crée la page « Fiches d'équipement » et adopte les descriptions existantes. `frontend/src/features/edit/MarkdownEditor.tsx` n'est plus utilisé (supprimé du sandbox).
- Tests : backend 380, frontend 240.
"""

def notes(text):
    return text if "## Lot 7 — fiches d'équipement" in text else text.rstrip("\n") + "\n" + NOTE

patch("README.md", readme)
patch("CLAUDE.md", whole)
patch("config/usine_demo.yaml", yaml_comments)
patch("NOTES_G.md", notes)
