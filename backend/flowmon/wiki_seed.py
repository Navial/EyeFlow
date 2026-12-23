"""Pages de documentation livrées avec l'application : dossier `flowmon/wiki_pages/`, chargées par `flowmon load-docs`.

Un fichier = une version d'une page : `<slug>.<langue>.md`, avec un en-tête entre `---` :

    ---
    title: Écran Coûts          (obligatoire)
    parent: guide               (slug de la page parente ; absent = racine)
    order: 30                   (ordre parmi les pages sœurs, plus petit d'abord ; défaut 100)
    ---
    Texte en Markdown. Une image : ![légende](img:couts.png)  (fichier dans wiki_pages/img/).
    Un lien vers une autre page : [Coûts](wiki:couts).

La première version écrite (en pratique `fr`) est la langue source de la page.

Règle d'or : un texte modifié dans l'application n'est JAMAIS écrasé. Chaque version livrée retient l'empreinte de son texte ; au rechargement,
on ne remplace que si le texte en base est encore exactement celui qui avait été livré (ou avec `force`). Le rangement (parent, ordre) n'est fixé qu'à la
création de la page : ce que quelqu'un a déplacé reste où il l'a mis.
"""
from __future__ import annotations

import base64
import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import wiki, wiki_translate

FOLDER = Path(__file__).resolve().parent / "wiki_pages"
_NAME = re.compile(r"^(?P<slug>[a-z0-9][a-z0-9-]*)\.(?P<lang>en|fr|it)\.md$")
_IMG = re.compile(r"(!\[[^\]]*\]\()img:([^)\s]+)(\))")
_LINK = re.compile(r"(\[[^\]]*\]\()wiki:([a-z0-9-]+)(\))")


class SeedError(Exception):
    pass


@dataclass
class SeedVersion:
    slug: str
    lang: str
    title: str
    body: str
    parent: str | None
    order: int
    path: Path


@dataclass
class Report:
    created: list[str] = field(default_factory=list)       # "slug/lang"
    updated: list[str] = field(default_factory=list)
    unchanged: int = 0
    kept: list[str] = field(default_factory=list)          # modifiées dans l'application : non écrasées
    translated: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    images: int = 0


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_file(path: Path) -> SeedVersion:
    m = _NAME.match(path.name)
    if m is None:
        raise SeedError(f"{path.name} : nom attendu <slug>.<fr|en|it>.md (minuscules, chiffres, tirets)")
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        raise SeedError(f"{path.name} : l'en-tête --- ... --- manque")
    head, sep, body = text[4:].partition("\n---\n")
    if not sep:
        raise SeedError(f"{path.name} : l'en-tête n'est pas fermé par ---")
    try:
        meta = yaml.safe_load(head) or {}
    except yaml.YAMLError as exc:
        raise SeedError(f"{path.name} : en-tête illisible ({exc})") from None
    title = str(meta.get("title") or "").strip()
    if not title:
        raise SeedError(f"{path.name} : title manque")
    parent = meta.get("parent")
    return SeedVersion(m["slug"], m["lang"], title, body.strip("\n") + "\n", str(parent) if parent else None, int(meta.get("order", 100)), path)


def scan(folder: Path = FOLDER) -> list[SeedVersion]:
    versions = [parse_file(p) for p in sorted(folder.glob("*.md"))] if folder.is_dir() else []
    slugs = {v.slug for v in versions}
    for v in versions:
        if v.parent and v.parent not in slugs:
            raise SeedError(f"{v.path.name} : la page parente '{v.parent}' n'existe pas")
    return versions


def rewrite(body: str, ids: dict[str, int], images: dict[str, str], warn: Callable[[str], None]) -> str:
    """`img:fichier` -> adresse de l'image envoyée ; `wiki:slug` -> lien vers la page (#/docs?page=<id>)."""
    def img(m):
        url = images.get(m[2])
        if url is None:
            warn(f"image introuvable : {m[2]}")
            return m[0]
        return f"{m[1]}{url}{m[3]}"

    def link(m):
        if m[2] not in ids:
            warn(f"lien vers une page inconnue : {m[2]}")
            return m[0]
        return f"{m[1]}#/docs?page={ids[m[2]]}{m[3]}"

    return _LINK.sub(link, _IMG.sub(img, body))


def load(conn, folder: Path = FOLDER, *, force: bool = False, translate: tuple[str, ...] = (),
         translator_factory: Callable[[str, str], wiki_translate.Translator] | None = None, user_id: int | None = None) -> Report:
    """Crée ou met à jour les pages livrées. `translate` : langues à compléter par traduction automatique (DeepL) quand la version manque
    ou que sa traduction automatique est dépassée ; une version écrite par une personne n'est jamais remplacée."""
    report = Report()
    versions = scan(folder)
    if not versions:
        return report
    warn = report.warnings.append
    by_slug: dict[str, list[SeedVersion]] = {}
    for v in versions:
        by_slug.setdefault(v.slug, []).append(v)

    # 1. images (envoyées une fois : même contenu = même adresse)
    images: dict[str, str] = {}
    wanted = {m[2] for v in versions for m in _IMG.finditer(v.body)}
    for name in sorted(wanted):
        path = folder / "img" / name
        if not path.is_file():
            continue
        images[name] = wiki.store_image(conn, user_id, name, base64.b64encode(path.read_bytes()).decode())["url"]
        report.images += 1

    # 2. pages : créées si absentes (le rangement n'est fixé qu'à la création, ou avec `force`)
    ids: dict[str, int] = {}
    existing = {r["slug"]: r["id"] for r in conn.execute("SELECT id, slug FROM wiki_page WHERE slug IS NOT NULL").fetchall()}
    parent_of = {slug: next((v.parent for v in group if v.parent), None) for slug, group in by_slug.items()}

    def depth(slug: str) -> int:
        n = 0
        while parent_of.get(slug):
            slug, n = parent_of[slug], n + 1
            if n > len(parent_of):
                raise SeedError(f"boucle dans les pages parentes autour de '{slug}'")
        return n

    for slug in sorted(by_slug, key=lambda s: (depth(s), min(v.order for v in by_slug[s]), s)):        # les parents avant leurs sous-pages
        source = next((v for v in by_slug[slug] if v.lang == "fr"), by_slug[slug][0])
        parent_id = ids.get(source.parent) if source.parent else None
        if source.parent and parent_id is None:
            parent_id = existing.get(source.parent)
        if slug in existing:
            ids[slug] = existing[slug]
            if force:                                    # rangement livré, même si quelqu'un a déplacé la page
                _place(conn, ids[slug], parent_id, source.order, by_slug)
            continue
        ids[slug] = wiki.create_page(conn, user_id, source.lang, source.title, "", parent_id, slug=slug)
        conn.execute("UPDATE wiki_translation SET seed_hash = NULL WHERE page_id = %s", (ids[slug],))
        _place(conn, ids[slug], parent_id, source.order, by_slug)
        report.created.append(slug)

    # 3. versions : source d'abord (la traduction s'appuie sur elle)
    for slug, group in by_slug.items():
        page_id = ids[slug]
        page = conn.execute("SELECT source_lang FROM wiki_page WHERE id = %s", (page_id,)).fetchone()
        for v in sorted(group, key=lambda x: x.lang != page["source_lang"]):
            body = rewrite(v.body, ids, images, lambda msg, v=v: warn(f"{v.path.name} : {msg}"))
            _seed_version(conn, page_id, v, body, force, report, user_id)

    # 4. traductions automatiques demandées
    for lang in translate:
        for slug, page_id in ids.items():
            _auto(conn, page_id, slug, lang, report, translator_factory, user_id)
    return report


def _place(conn, page_id: int, parent_id: int | None, order: int, by_slug: dict) -> None:
    """Range une page nouvelle selon `order` parmi ses sœurs déjà rangées (sans bouger celles que quelqu'un a déplacées)."""
    siblings = conn.execute("SELECT s.id, s.slug FROM wiki_page s WHERE s.parent_id IS NOT DISTINCT FROM %s AND s.id <> %s ORDER BY s.position, s.id",
                            (parent_id, page_id)).fetchall()

    def order_of(slug):
        group = by_slug.get(slug)
        return min(v.order for v in group) if group else None

    before = next((s["id"] for s in siblings if order_of(s["slug"]) is not None and order_of(s["slug"]) > order), None)
    wiki.move_page(conn, page_id, parent_id, before)


def _seed_version(conn, page_id: int, v: SeedVersion, body: str, force: bool, report: Report, user_id) -> None:
    label = f"{v.slug}/{v.lang}"
    target = digest(v.title + "\n" + body)
    row = conn.execute("SELECT title, body, rev, seed_hash FROM wiki_translation WHERE page_id = %s AND lang = %s", (page_id, v.lang)).fetchone()
    if row is None:
        wiki.save_version(conn, page_id, v.lang, v.title, body, None, user_id, seed_hash=target)
        report.created.append(label)
        return
    if row["body"] == "" and row["seed_hash"] is None and row["rev"] == 1:                 # page créée à l'instant par ce chargement : premier remplissage
        wiki.save_version(conn, page_id, v.lang, v.title, body, row["rev"], user_id, seed_hash=target)
        return
    if (row["title"], row["body"]) == (v.title, body):
        conn.execute("UPDATE wiki_translation SET seed_hash = %s WHERE page_id = %s AND lang = %s", (target, page_id, v.lang))
        report.unchanged += 1
        return
    untouched = row["seed_hash"] is not None and digest(row["title"] + "\n" + row["body"]) == row["seed_hash"]
    if untouched or force:
        wiki.save_version(conn, page_id, v.lang, v.title, body, row["rev"], user_id, seed_hash=target)
        report.updated.append(label)
    else:
        report.kept.append(label)


def _auto(conn, page_id: int, slug: str, lang: str, report: Report, factory, user_id) -> None:
    page = wiki.get_page(conn, page_id, lang)
    if page["source_lang"] == lang:
        return
    current = next((x for x in page["versions"] if x["lang"] == lang), None)
    if current is not None and not (current["origin"] == "auto" and current["stale"]):
        return
    src = wiki.source_version(conn, page_id)
    translator = factory(src["lang"], lang) if factory else wiki_translate.deepl_translator(src["lang"], lang)
    title, text = wiki_translate.translate_page(src["title"], src["body"], translator)
    wiki.save_version(conn, page_id, lang, title, text, None if current is None else current["rev"], user_id, origin="auto")
    report.translated.append(f"{slug}/{lang}")
