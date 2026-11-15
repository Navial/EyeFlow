"""Documentation (mini-wiki) : pages, versions par langue, recherche. Tables : voir la SECTION 7 de db/schema.sql.

Règles :
  * une page a UNE langue source ; chaque langue (en / fr / it) a au plus une version ;
  * modifier la version source augmente `page.source_rev` : les traductions qui s'appuient sur un `source_rev` plus ancien sont
    « à mettre à jour » (calculé ici, jamais stocké) ;
  * une version se modifie avec la `rev` qu'on a lue : si quelqu'un l'a modifiée entre-temps, on refuse (WikiError 409) ;
  * les pages forment une arborescence (`parent_id`, `position` parmi les pages sœurs) ; supprimer une page remonte ses sous-pages ;
  * une page peut être la FICHE d'un équipement (`entity_code`) : elle porte sa description. Elle est créée à la première description écrite,
    rangée sous la page « Équipements » (slug `equipements`) ; l'écran Usine la lit, la documentation la retrouve comme n'importe quelle page ;
  * la recherche ignore les accents et la casse, comprend les mots de la langue de chaque version (racines), et tolère les fautes de
    frappe (pg_trgm) ; l'extrait montré est calculé ici, en texte brut, sans HTML.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import re
import unicodedata

import psycopg

LANGS = ("en", "fr", "it")
MAX_TITLE, MAX_BODY = 200, 200_000
_TYPO_THRESHOLD = 0.55          # word_similarity minimum pour un mot mal orthographié
_TITLE_THRESHOLD = 0.3
MAX_IMAGE_BYTES = 5 * 1024 * 1024
_IMAGE_TYPES = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif"))


class WikiError(Exception):
    """Erreur métier : `status` HTTP, `code` stable (lu par l'interface), `detail` en anglais."""

    def __init__(self, status: int, code: str, detail: str):
        super().__init__(detail)
        self.status, self.code, self.detail = status, code, detail


def _check_lang(lang: str) -> None:
    if lang not in LANGS:
        raise WikiError(422, "wiki_invalid", f"Unknown language '{lang}' (expected one of {', '.join(LANGS)})")


def _check_text(title: str, body: str) -> tuple[str, str]:
    title = (title or "").strip()
    if not title or len(title) > MAX_TITLE:
        raise WikiError(422, "wiki_invalid", f"The title must have 1 to {MAX_TITLE} characters")
    if len(body or "") > MAX_BODY:
        raise WikiError(422, "wiki_invalid", f"The page is too long (maximum {MAX_BODY} characters)")
    return title, body or ""


# ----------------------------------------------------------------------------- lecture
def _version(row: dict, source_lang: str, source_rev: int, with_body: bool = False) -> dict:
    out = {"lang": row["lang"], "title": row["title"], "origin": row["origin"], "rev": row["rev"],
           "stale": row["lang"] != source_lang and row["based_on"] < source_rev,
           "updated_at": row["updated_at"].isoformat(), "updated_by": row.get("author")}
    if with_body:
        out["body"] = row["body"]
    return out


def _titles(conn, ids: list[int], lang: str | None) -> dict[int, str]:
    """Titre de chaque page dans `lang` si la version existe, sinon dans sa langue source."""
    if not ids:
        return {}
    rows = conn.execute(
        "SELECT p.id, COALESCE(t.title, s.title) AS title FROM wiki_page p "
        "JOIN wiki_translation s ON s.page_id = p.id AND s.lang = p.source_lang "
        "LEFT JOIN wiki_translation t ON t.page_id = p.id AND t.lang = %s WHERE p.id = ANY(%s)", (lang, ids)).fetchall()
    return {r["id"]: r["title"] for r in rows}


def ancestors(conn, page_id: int) -> list[int]:
    """Identifiants des pages au-dessus de `page_id`, de la racine jusqu'au parent."""
    rows = conn.execute(
        "WITH RECURSIVE up AS (SELECT id, parent_id, 0 AS depth FROM wiki_page WHERE id = %s "
        "  UNION ALL SELECT p.id, p.parent_id, up.depth + 1 FROM wiki_page p JOIN up ON p.id = up.parent_id) "
        "SELECT id FROM up WHERE id <> %s ORDER BY depth DESC", (page_id, page_id)).fetchall()
    return [r["id"] for r in rows]


def descendants(conn, page_id: int) -> list[int]:
    rows = conn.execute(
        "WITH RECURSIVE down AS (SELECT id FROM wiki_page WHERE parent_id = %s "
        "  UNION ALL SELECT p.id FROM wiki_page p JOIN down ON p.parent_id = down.id) SELECT id FROM down", (page_id,)).fetchall()
    return [r["id"] for r in rows]


def get_page(conn, page_id: int, lang: str | None = None) -> dict:
    """La page, la liste de ses versions et le texte de la version demandée, plus sa place dans l'arborescence.

    `lang` absent ou sans version : on montre la version source (`shown.fallback` vrai quand la langue demandée n'existe pas).
    `breadcrumb` : pages parentes (racine d'abord) ; `children` : sous-pages dans l'ordre.
    """
    page = conn.execute("SELECT id, source_lang, source_rev, parent_id, slug, entity_code, created_at, updated_at FROM wiki_page WHERE id = %s", (page_id,)).fetchone()
    if page is None:
        raise WikiError(404, "wiki_unknown_page", "Unknown page")
    rows = conn.execute(
        "SELECT t.lang, t.title, t.body, t.origin, t.based_on, t.rev, t.updated_at, u.display_name AS author "
        "FROM wiki_translation t LEFT JOIN public.app_user u ON u.id = t.updated_by WHERE t.page_id = %s", (page_id,)).fetchall()
    order = {code: i for i, code in enumerate(LANGS)}
    rows.sort(key=lambda r: (r["lang"] != page["source_lang"], order[r["lang"]]))
    versions = [_version(r, page["source_lang"], page["source_rev"]) for r in rows]
    by_lang = {r["lang"]: r for r in rows}
    wanted = lang if lang in by_lang else page["source_lang"]
    shown = _version(by_lang[wanted], page["source_lang"], page["source_rev"], with_body=True)
    shown["fallback"] = lang is not None and lang != wanted
    up = ancestors(conn, page_id)
    kids = [r["id"] for r in conn.execute("SELECT id FROM wiki_page WHERE parent_id = %s ORDER BY position, id", (page_id,)).fetchall()]
    titles = _titles(conn, up + kids, lang)
    return {"id": page["id"], "source_lang": page["source_lang"], "source_rev": page["source_rev"], "parent_id": page["parent_id"],
            "slug": page["slug"], "entity_code": page["entity_code"], "created_at": page["created_at"].isoformat(), "updated_at": page["updated_at"].isoformat(),
            "breadcrumb": [{"id": i, "title": titles[i]} for i in up], "children": [{"id": i, "title": titles[i]} for i in kids],
            "versions": versions, "shown": shown}


def list_pages(conn, lang: str) -> list[dict]:
    """Toutes les pages dans l'ordre de l'arborescence (position parmi les sœurs) ; titre dans `lang` si la version existe, sinon dans la langue source.
    L'interface reconstruit l'arbre avec `parent_id`."""
    _check_lang(lang)
    rows = conn.execute(
        "SELECT p.id, p.source_lang, p.source_rev, p.parent_id, p.position, p.slug, p.entity_code, p.updated_at, "
        "       COALESCE(t.lang, s.lang) AS lang, COALESCE(t.title, s.title) AS title "
        "FROM wiki_page p JOIN wiki_translation s ON s.page_id = p.id AND s.lang = p.source_lang "
        "LEFT JOIN wiki_translation t ON t.page_id = p.id AND t.lang = %s "
        "ORDER BY p.position, p.id", (lang,)).fetchall()
    langs: dict[int, list[str]] = {}
    for r in conn.execute("SELECT page_id, lang FROM wiki_translation ORDER BY lang").fetchall():
        langs.setdefault(r["page_id"], []).append(r["lang"])
    return [{"id": r["id"], "title": r["title"], "lang": r["lang"], "source_lang": r["source_lang"], "langs": langs.get(r["id"], []),
             "parent_id": r["parent_id"], "position": r["position"], "slug": r["slug"], "entity_code": r["entity_code"], "updated_at": r["updated_at"].isoformat()} for r in rows]


# ----------------------------------------------------------------------------- écriture
def _check_parent(conn, parent_id: int | None) -> None:
    if parent_id is not None and conn.execute("SELECT 1 FROM wiki_page WHERE id = %s", (parent_id,)).fetchone() is None:
        raise WikiError(422, "wiki_invalid", "Unknown parent page")


def _next_position(conn, parent_id: int | None) -> int:
    return conn.execute("SELECT COALESCE(max(position) + 1, 0) AS n FROM wiki_page WHERE parent_id IS NOT DISTINCT FROM %s", (parent_id,)).fetchone()["n"]


def create_page(conn, user_id: int | None, source_lang: str, title: str, body: str, parent_id: int | None = None, slug: str | None = None,
                seed_hash: str | None = None, entity_code: str | None = None) -> int:
    """Nouvelle page, placée à la fin des sous-pages de `parent_id` (racine si absent)."""
    _check_lang(source_lang)
    title, body = _check_text(title, body)
    with conn.transaction():
        _check_parent(conn, parent_id)
        page_id = conn.execute("INSERT INTO wiki_page (source_lang, created_by, parent_id, position, slug, entity_code) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                               (source_lang, user_id, parent_id, _next_position(conn, parent_id), slug, entity_code)).fetchone()["id"]
        conn.execute("INSERT INTO wiki_translation (page_id, lang, title, body, updated_by, seed_hash) VALUES (%s, %s, %s, %s, %s, %s)",
                     (page_id, source_lang, title, body, user_id, seed_hash))
    return page_id


def move_page(conn, page_id: int, parent_id: int | None, before_id: int | None = None) -> None:
    """Place la page sous `parent_id` (racine si absent), juste avant la page sœur `before_id` (à la fin si absent).
    Refusé si le nouveau parent est la page elle-même ou l'une de ses sous-pages."""
    with conn.transaction():
        conn.execute("LOCK TABLE wiki_page IN SHARE ROW EXCLUSIVE MODE")
        if conn.execute("SELECT 1 FROM wiki_page WHERE id = %s", (page_id,)).fetchone() is None:
            raise WikiError(404, "wiki_unknown_page", "Unknown page")
        _check_parent(conn, parent_id)
        if parent_id is not None and (parent_id == page_id or parent_id in descendants(conn, page_id)):
            raise WikiError(422, "wiki_invalid", "A page cannot be moved under itself or under one of its own sub-pages")
        old = conn.execute("SELECT parent_id FROM wiki_page WHERE id = %s", (page_id,)).fetchone()["parent_id"]
        siblings = [r["id"] for r in conn.execute("SELECT id FROM wiki_page WHERE parent_id IS NOT DISTINCT FROM %s AND id <> %s ORDER BY position, id",
                                                  (parent_id, page_id)).fetchall()]
        if before_id is not None and before_id not in siblings:
            raise WikiError(422, "wiki_invalid", "The page to insert before must have the same parent")
        siblings.insert(siblings.index(before_id) if before_id is not None else len(siblings), page_id)
        conn.execute("UPDATE wiki_page SET parent_id = %s WHERE id = %s", (parent_id, page_id))
        _renumber(conn, siblings)
        if old != parent_id:
            _renumber(conn, [r["id"] for r in conn.execute("SELECT id FROM wiki_page WHERE parent_id IS NOT DISTINCT FROM %s ORDER BY position, id", (old,)).fetchall()])


def _renumber(conn, ids: list[int]) -> None:
    for position, i in enumerate(ids):
        conn.execute("UPDATE wiki_page SET position = %s WHERE id = %s AND position <> %s", (position, i, position))


def save_version(conn, page_id: int, lang: str, title: str, body: str, base_rev: int | None, user_id: int | None, origin: str = "manual",
                 seed_hash: str | None = None) -> None:
    """Crée la version `lang` (base_rev absent) ou la modifie (base_rev = la `rev` lue ; sinon 409 « modifiée entre-temps »)."""
    _check_lang(lang)
    title, body = _check_text(title, body)
    with conn.transaction():
        page = conn.execute("SELECT source_lang, source_rev FROM wiki_page WHERE id = %s FOR UPDATE", (page_id,)).fetchone()
        if page is None:
            raise WikiError(404, "wiki_unknown_page", "Unknown page")
        current = conn.execute("SELECT title, body, rev FROM wiki_translation WHERE page_id = %s AND lang = %s FOR UPDATE", (page_id, lang)).fetchone()
        if current is None and base_rev is not None:
            raise WikiError(409, "wiki_conflict", "This version no longer exists")
        if current is not None and base_rev != current["rev"]:
            raise WikiError(409, "wiki_conflict", "This version was changed by someone else since you opened it")
        source_rev = page["source_rev"]
        if lang == page["source_lang"] and (current is None or (current["title"], current["body"]) != (title, body)):
            source_rev += 1
            conn.execute("UPDATE wiki_page SET source_rev = %s WHERE id = %s", (source_rev, page_id))
        if current is None:
            conn.execute("INSERT INTO wiki_translation (page_id, lang, title, body, origin, based_on, updated_by, seed_hash) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                         (page_id, lang, title, body, origin, source_rev, user_id, seed_hash))
        else:
            conn.execute("UPDATE wiki_translation SET title = %s, body = %s, origin = %s, based_on = %s, rev = rev + 1, updated_by = %s, updated_at = now(), "
                         "seed_hash = COALESCE(%s, seed_hash) WHERE page_id = %s AND lang = %s", (title, body, origin, source_rev, user_id, seed_hash, page_id, lang))
        conn.execute("UPDATE wiki_page SET updated_at = now() WHERE id = %s", (page_id,))


def delete_version(conn, page_id: int, lang: str) -> None:
    _check_lang(lang)
    with conn.transaction():
        page = conn.execute("SELECT source_lang FROM wiki_page WHERE id = %s FOR UPDATE", (page_id,)).fetchone()
        if page is None:
            raise WikiError(404, "wiki_unknown_page", "Unknown page")
        if lang == page["source_lang"]:
            raise WikiError(409, "wiki_source_version", "The source version cannot be deleted: delete the page instead")
        if conn.execute("DELETE FROM wiki_translation WHERE page_id = %s AND lang = %s", (page_id, lang)).rowcount == 0:
            raise WikiError(404, "wiki_unknown_version", "This page has no version in that language")
        conn.execute("UPDATE wiki_page SET updated_at = now() WHERE id = %s", (page_id,))


def delete_page(conn, page_id: int) -> None:
    """Supprime la page ; ses sous-pages remontent d'un niveau (elles ne sont jamais supprimées avec elle)."""
    with conn.transaction():
        row = conn.execute("SELECT parent_id FROM wiki_page WHERE id = %s FOR UPDATE", (page_id,)).fetchone()
        if row is None:
            raise WikiError(404, "wiki_unknown_page", "Unknown page")
        parent = row["parent_id"]
        start = _next_position(conn, parent)
        for i, kid in enumerate(r["id"] for r in conn.execute("SELECT id FROM wiki_page WHERE parent_id = %s ORDER BY position, id", (page_id,)).fetchall()):
            conn.execute("UPDATE wiki_page SET parent_id = %s, position = %s WHERE id = %s", (parent, start + i, kid))
        conn.execute("DELETE FROM wiki_page WHERE id = %s", (page_id,))


def source_version(conn, page_id: int) -> dict:
    """La version source (titre, texte, langue) d'une page : ce qu'on envoie à la traduction automatique."""
    row = conn.execute("SELECT p.source_lang AS lang, p.source_rev, t.title, t.body FROM wiki_page p "
                       "JOIN wiki_translation t ON t.page_id = p.id AND t.lang = p.source_lang WHERE p.id = %s", (page_id,)).fetchone()
    if row is None:
        raise WikiError(404, "wiki_unknown_page", "Unknown page")
    return row


# ----------------------------------------------------------------------------- fiche d'un équipement
EQUIPMENT_SLUG = "equipements"
_EQUIPMENT_ROOT = {
    "fr": ("Équipements", "Une page par équipement de l'usine : sa description, écrite depuis l'écran Usine (crayon du panneau d'un équipement) ou ici."),
    "en": ("Equipment", "One page per piece of equipment in the plant: its description, written from the Factory screen (pencil in the equipment panel) or here."),
    "it": ("Apparecchiature", "Una pagina per ogni apparecchiatura dello stabilimento: la sua descrizione, scritta dalla schermata Stabilimento (matita nel pannello) o qui."),
}


def _entity_name(conn, code: str, lang: str) -> str:
    row = conn.execute("SELECT name, name_i18n FROM entity WHERE code = %s", (code,)).fetchone()
    if row is None:
        raise WikiError(404, "wiki_unknown_equipment", "Unknown equipment")
    names = row["name_i18n"] or {}
    return names.get(lang) or row["name"]


def equipment_page_id(conn, code: str) -> int | None:
    row = conn.execute("SELECT id FROM wiki_page WHERE entity_code = %s", (code,)).fetchone()
    return row["id"] if row else None


def _equipment_root(conn, lang: str, user_id: int | None) -> int:
    row = conn.execute("SELECT id FROM wiki_page WHERE slug = %s", (EQUIPMENT_SLUG,)).fetchone()
    if row:
        return row["id"]
    title, body = _EQUIPMENT_ROOT[lang]
    return create_page(conn, user_id, lang, title, body, slug=EQUIPMENT_SLUG)


def equipment_doc(conn, code: str, lang: str) -> dict:
    """La fiche de l'équipement `code` dans `lang` (sinon dans sa langue source), ou `page: null` s'il n'en a pas encore."""
    _check_lang(lang)
    _entity_name(conn, code, lang)
    page_id = equipment_page_id(conn, code)
    if page_id is None:
        return {"code": code, "page": None}
    page = get_page(conn, page_id, lang)
    shown = page["shown"]
    return {"code": code, "page": {"id": page_id, "title": shown["title"], "body": shown["body"], "lang": shown["lang"], "rev": shown["rev"],
                                   "origin": shown["origin"], "source_lang": page["source_lang"], "fallback": shown["fallback"]}}


def save_equipment_doc(conn, code: str, lang: str, body: str, base_rev: int | None, user_id: int | None) -> dict:
    """Écrit la description de l'équipement : crée sa page à la première description (titre = nom de l'équipement), sinon modifie la version `lang`
    (`base_rev` = la `rev` lue ; 409 si quelqu'un l'a changée entre-temps). Une description vide ne crée rien."""
    _check_lang(lang)
    body = (body or "").rstrip()
    name = _entity_name(conn, code, lang)
    page_id = equipment_page_id(conn, code)
    if page_id is None:
        if not body.strip():
            return {"code": code, "page": None}
        try:
            with conn.transaction():
                create_page(conn, user_id, lang, name, body, parent_id=_equipment_root(conn, lang, user_id), entity_code=code)
        except psycopg.errors.UniqueViolation:
            raise WikiError(409, "wiki_conflict", "Someone else has just created this page") from None
    else:
        current = conn.execute("SELECT title FROM wiki_translation WHERE page_id = %s AND lang = %s", (page_id, lang)).fetchone()
        save_version(conn, page_id, lang, current["title"] if current else name, body, base_rev if current else None, user_id)
    return equipment_doc(conn, code, lang)


def adopt_entity_descriptions(conn, lang: str = "fr") -> list[str]:
    """Crée la fiche des équipements actifs qui ont une description dans le fichier d'usine mais pas de page (une seule fois : ensuite, la page fait foi).
    `lang` : langue de ces descriptions (celle du fichier d'usine)."""
    rows = conn.execute("SELECT e.code, e.description FROM entity e WHERE e.active AND btrim(COALESCE(e.description, '')) <> '' "
                        "AND NOT EXISTS (SELECT 1 FROM wiki_page p WHERE p.entity_code = e.code) ORDER BY e.position, e.code").fetchall()
    for r in rows:
        save_equipment_doc(conn, r["code"], lang, r["description"], None, None)
    return [r["code"] for r in rows]


# ----------------------------------------------------------------------------- recherche
def fold(text: str) -> tuple[str, list[int]]:
    """Minuscules sans accents, et pour chaque caractère du résultat l'indice du caractère d'origine."""
    out: list[str] = []
    index: list[int] = []
    for i, ch in enumerate(text):
        base = "".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c)).lower()
        out.append(base)
        index.extend([i] * len(base))
    return "".join(out), index


_MD_STEPS = (
    (re.compile(r"(?m)^[ \t]*\|?[ \t:|-]*-{2,}[ \t:|-]*$\n?"), ""),                   # ligne de séparation d'un tableau
    (re.compile(r"```[^\n]*\n?"), ""),
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),
    (re.compile(r"(?m)^[ \t]*(?:[#>]+|[-*+]|\d+[.)])[ \t]+"), ""),
    (re.compile(r"[*_`~|]+"), " "),
    (re.compile(r"\s+"), " "),
)


def plain_text(markdown: str) -> str:
    text = markdown
    for pattern, repl in _MD_STEPS:
        text = pattern.sub(repl, text)
    return text.strip()


def _terms(query: str) -> list[str]:
    return [w for w in re.findall(r"\w+", fold(query)[0]) if len(w) >= 2]


def snippet(markdown: str, query: str, width: int = 180) -> dict:
    """Extrait en texte brut autour du premier mot trouvé + positions [début, fin[ des mots trouvés (l'interface les met en évidence).

    Le mot cherché est reconnu par son début (racine : « électricité » trouve « electriques »). Rien trouvé : début du texte.
    """
    text = plain_text(markdown)
    folded, index = fold(text)
    spans: list[tuple[int, int]] = []
    for term in _terms(query):
        stem = term if len(term) <= 4 else term[: max(4, len(term) - 2)]
        for m in re.finditer(r"(?<!\w)" + re.escape(stem) + r"\w*", folded):
            spans.append((index[m.start()], index[m.end() - 1] + 1))
    spans.sort()
    if not spans:
        cut = text[:width]
        return {"text": cut + ("…" if len(text) > width else ""), "marks": []}
    start = max(0, spans[0][0] - width // 3)
    if start > 0:
        space = text.find(" ", start)
        start = start if space < 0 or space > spans[0][0] else space + 1
    end = min(len(text), start + width)
    prefix, suffix = "…" if start > 0 else "", "…" if end < len(text) else ""
    marks = [[a - start + len(prefix), min(b, end) - start + len(prefix)] for a, b in spans if a >= start and a < end]
    return {"text": prefix + text[start:end] + suffix, "marks": marks}


_SEARCH_SQL = """
SELECT t.page_id, t.lang, t.title, t.body, p.source_lang, p.updated_at,
       (t.tsv @@ q.ts) AS fts,
       COALESCE(ts_rank_cd(t.tsv, q.ts, 32), 0) AS rank,
       (strpos(unaccent(lower(t.title)), q.plain) > 0) AS in_title,
       similarity(unaccent(lower(t.title)), q.plain) AS title_sim,
       word_similarity(q.plain, unaccent(lower(t.body))) AS body_sim
FROM wiki_translation t
JOIN wiki_page p ON p.id = t.page_id
CROSS JOIN LATERAL (SELECT unaccent(lower(%(q)s::text)) AS plain,
                           websearch_to_tsquery(wiki_cfg(t.lang), unaccent(%(q)s::text)) AS ts) q
WHERE t.tsv @@ q.ts
   OR strpos(unaccent(lower(t.title)), q.plain) > 0
   OR similarity(unaccent(lower(t.title)), q.plain) > %(title_threshold)s
   OR word_similarity(q.plain, unaccent(lower(t.body))) > %(typo_threshold)s
"""


def search(conn, query: str, lang: str, limit: int = 30) -> list[dict]:
    """Pages qui répondent à `query`, la meilleure d'abord. Une page apparaît UNE fois : dans la langue demandée si cette version
    répond, sinon dans la version qui répond le mieux."""
    _check_lang(lang)
    query = (query or "").strip()[:200]
    if not query:
        return []
    rows = conn.execute(_SEARCH_SQL, {"q": query, "title_threshold": _TITLE_THRESHOLD, "typo_threshold": _TYPO_THRESHOLD}).fetchall()

    def score(r: dict) -> float:
        return (2.0 if r["fts"] else 0.0) + float(r["rank"]) + (3.0 if r["in_title"] else 0.0) + float(r["title_sim"]) + 0.5 * float(r["body_sim"])

    best: dict[int, dict] = {}
    for r in rows:
        key = (r["lang"] == lang, score(r))
        if r["page_id"] not in best or key > best[r["page_id"]]["_key"]:
            best[r["page_id"]] = {**r, "_key": key}
    ordered = sorted(best.values(), key=lambda r: (-r["_key"][1], -r["page_id"]))[:limit]
    return [{"id": r["page_id"], "title": r["title"], "lang": r["lang"], "source_lang": r["source_lang"], "updated_at": r["updated_at"].isoformat(),
             "snippet": snippet(r["body"], query)} for r in ordered]


# ----------------------------------------------------------------------------- images
def sniff_image(data: bytes) -> str:
    """Type de l'image d'après ses premiers octets (et non d'après ce que le navigateur annonce)."""
    for magic, content_type in _IMAGE_TYPES:
        if data.startswith(magic):
            return content_type
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise WikiError(422, "wiki_invalid_image", "Only PNG, JPEG, GIF and WebP images are accepted")


def store_image(conn, user_id: int | None, name: str, data_base64: str) -> dict:
    """Enregistre une image (≤ 5 Mo). La même image envoyée deux fois garde la même adresse."""
    try:
        data = base64.b64decode(data_base64 or "", validate=True)
    except (binascii.Error, ValueError):
        raise WikiError(422, "wiki_invalid_image", "The image data is not valid base64") from None
    if not data:
        raise WikiError(422, "wiki_invalid_image", "The image is empty")
    if len(data) > MAX_IMAGE_BYTES:
        raise WikiError(413, "wiki_image_too_large", f"The image is too large (maximum {MAX_IMAGE_BYTES // 1024 // 1024} MB)")
    content_type = sniff_image(data)
    digest = hashlib.sha256(data).hexdigest()
    name = re.sub(r"[^\w .()-]", "_", (name or "image").strip())[:120] or "image"
    row = conn.execute("INSERT INTO public.wiki_image (name, content_type, data, sha256, created_by) VALUES (%s, %s, %s, %s, %s) "
                       "ON CONFLICT (sha256) DO UPDATE SET sha256 = EXCLUDED.sha256 RETURNING id, name", (name, content_type, data, digest, user_id)).fetchone()
    return {"id": row["id"], "name": row["name"], "url": image_url(row["id"])}


def image_url(image_id: int) -> str:
    return f"/api/v1/wiki/images/{image_id}"


def get_image(conn, image_id: int) -> dict:
    row = conn.execute("SELECT content_type, data, sha256 FROM public.wiki_image WHERE id = %s", (image_id,)).fetchone()
    if row is None:
        raise WikiError(404, "wiki_unknown_image", "Unknown image")
    return row
