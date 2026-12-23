"""Documentation (mini-wiki) : logique pure (extraits, traduction Markdown) puis API sur une VRAIE base de test (voir test_api.py)."""
import json
import os
import re

import psycopg
import psycopg.conninfo
import pytest

from flowmon import wiki, wiki_translate
from flowmon.projects import schema_statements, split_sql
from helpers import ROOT, URL, check_test_db, login, needs_db  # noqa: E402


# --------------------------------------------------------------------- logique pure (sans base)
def test_snippet_ignores_accents_and_marks_the_words_found():
    body = "# Maintenance\n\nVérifier **l'électricité** du tableau avant de redémarrer la ligne. Les électriciens signent le registre."
    s = wiki.snippet(body, "electricite")
    assert "électricité" in s["text"] and s["marks"]
    first = s["marks"][0]
    assert s["text"][first[0]:first[1]] == "électricité"
    assert not s["text"].startswith("#") and "**" not in s["text"]          # texte brut


def test_snippet_without_match_is_the_beginning_of_the_text():
    s = wiki.snippet("Premier paragraphe. " * 30, "zzz", width=50)
    assert s["marks"] == [] and s["text"].startswith("Premier paragraphe.") and s["text"].endswith("…")


def test_snippet_marks_stay_inside_the_text():
    body = "x " * 200 + "pompe à chaleur " + "y " * 200
    s = wiki.snippet(body, "pompe")
    assert s["text"].startswith("…") and all(0 <= a < b <= len(s["text"]) for a, b in s["marks"])
    assert s["text"][s["marks"][0][0]:s["marks"][0][1]] == "pompe"


def _fake(texts):
    """Traducteur de substitution : met en majuscules tout sauf ce qui est entre <keep>...</keep> (comme DeepL avec ignore_tags)."""
    return ["".join(p if p.startswith("<keep>") else p.upper() for p in re.split(r"(<keep>.*?</keep>)", t)) for t in texts]


def test_markdown_translation_keeps_the_formatting():
    md = ("# Titre\n\nUn texte **gras** et `du code` avec un [lien](https://x.test/a_b) & plus.\n\n- point un\n- [ ] à faire\n1. un\n\n"
          "> citation\n\n```\ncode & <tag>\n```\n\n| A | B |\n|---|---|\n| un | deux |\n\n---\nfin")
    out = wiki_translate.translate_markdown(md, _fake)
    assert out == ("# TITRE\n\nUN TEXTE **GRAS** ET `du code` AVEC UN [LIEN](https://x.test/a_b) & PLUS.\n\n- POINT UN\n- [ ] À FAIRE\n1. UN\n\n"
                   "> CITATION\n\n```\ncode & <tag>\n```\n\n| A | B |\n|---|---|\n| UN | DEUX |\n\n---\nFIN")


def test_markdown_translation_sends_nothing_for_an_empty_page_and_protects_xml_characters():
    sent = []

    def spy(texts):
        sent.extend(texts)
        return list(texts)

    assert wiki_translate.translate_markdown("", spy) == "" and sent == []
    assert wiki_translate.translate_markdown("a < b & c", spy) == "a < b & c" and sent == ["a &lt; b &amp; c"]


def test_split_sql_keeps_dollar_quoted_function_bodies_whole():
    parts = split_sql("CREATE FUNCTION f() RETURNS int LANGUAGE sql AS $$ SELECT 1; SELECT 2 $$; SELECT 'a;b'; CREATE T $t$ x;y $t$;")
    assert len(parts) == 3 and parts[0].endswith("SELECT 2 $$") and parts[1] == "SELECT 'a;b'"


def test_a_new_project_gets_the_wiki_tables_and_its_trigger():
    statements = schema_statements("Europe/Brussels", False)
    text = "\n".join(statements)
    assert "CREATE TABLE IF NOT EXISTS wiki_translation" in text and "CREATE TRIGGER wiki_translation_tsv_trg" in text
    assert any(s.startswith("CREATE OR REPLACE FUNCTION wiki_translation_tsv") and "RETURN NEW;" in s for s in statements)
    assert "CREATE EXTENSION IF NOT EXISTS unaccent" not in text          # les extensions sont communes : déjà là, jamais rejouées par projet


# --------------------------------------------------------------------- API (base de test)
pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402
from flowmon.loader import apply_migrations  # noqa: E402

ADMIN = ("wiki-admin@example.test", "wiki-admin-password")
VIEWER = ("wiki-viewer@example.test", "wiki-viewer-password")


@pytest.fixture(scope="module")
def setup():
    if not URL:
        pytest.skip("TEST_DATABASE_URL non défini")
    check_test_db()
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        conn.execute("TRUNCATE app_session, app_user, wiki_page RESTART IDENTITY CASCADE")
        create_user(conn, email=ADMIN[0], password=ADMIN[1], display_name="Admin", role="admin", status="active")
        create_user(conn, email=VIEWER[0], password=VIEWER[1], display_name="Viewer", role="viewer", status="active")
    app = create_app(URL, auth=AuthSettings(enabled=True))
    app.state.wiki_translator = lambda source, target: _fake                  # pas d'appel réseau
    with TestClient(app) as admin, TestClient(app) as viewer:
        login(admin, ADMIN)
        login(viewer, VIEWER)
        yield admin, viewer, app


def call(client, method, url, body=None, status=200):
    r = client.request(method, "/api/v1" + url, json={} if body is None and method != "GET" else body)    # le serveur exige Content-Type: application/json
    assert r.status_code == status, f"{method} {url} -> {r.status_code} {r.text[:400]}"
    return r.json() if r.content else None


@needs_db
def test_only_writers_write_and_everybody_reads(setup):
    admin, viewer, _ = setup
    page = call(admin, "POST", "/wiki/pages", {"source_lang": "fr", "title": "Démarrage de la ligne", "body": "# Étapes\n\nVérifier l'électricité."}, 201)
    pid = page["id"]
    assert page["source_lang"] == "fr" and page["versions"][0]["lang"] == "fr" and page["shown"]["body"].startswith("# Étapes")
    call(viewer, "POST", "/wiki/pages", {"source_lang": "fr", "title": "x", "body": ""}, 403)
    call(viewer, "PUT", f"/wiki/pages/{pid}/versions/fr", {"title": "x", "body": "", "base_rev": 1}, 403)
    call(viewer, "DELETE", f"/wiki/pages/{pid}", None, 403)
    assert call(viewer, "GET", f"/wiki/pages/{pid}")["shown"]["title"] == "Démarrage de la ligne"
    assert call(viewer, "GET", "/wiki/config") == {"auto_translation": True}


@needs_db
def test_a_missing_language_falls_back_to_the_source_then_a_translation_goes_stale(setup):
    admin, _, _ = setup
    pid = call(admin, "POST", "/wiki/pages", {"source_lang": "fr", "title": "Consignes", "body": "Version 1"}, 201)["id"]
    en = call(admin, "GET", f"/wiki/pages/{pid}?lang=en")
    assert en["shown"]["lang"] == "fr" and en["shown"]["fallback"] is True
    page = call(admin, "PUT", f"/wiki/pages/{pid}/versions/en", {"title": "Instructions", "body": "Version 1"}, 200)
    assert page["shown"]["lang"] == "en" and page["shown"]["fallback"] is False and page["shown"]["origin"] == "manual" and not page["shown"]["stale"]
    fr = call(admin, "GET", f"/wiki/pages/{pid}?lang=fr")["shown"]
    call(admin, "PUT", f"/wiki/pages/{pid}/versions/fr", {"title": "Consignes", "body": "Version 2", "base_rev": fr["rev"]})
    after = call(admin, "GET", f"/wiki/pages/{pid}?lang=en")
    assert after["shown"]["stale"] is True and [v["stale"] for v in after["versions"]] == [False, True]        # source d'abord
    en_rev = after["shown"]["rev"]
    done = call(admin, "PUT", f"/wiki/pages/{pid}/versions/en", {"title": "Instructions", "body": "Version 2", "base_rev": en_rev})
    assert done["shown"]["stale"] is False
    # enregistrer la source sans rien changer ne périme pas les traductions
    src = call(admin, "GET", f"/wiki/pages/{pid}?lang=fr")["shown"]
    call(admin, "PUT", f"/wiki/pages/{pid}/versions/fr", {"title": "Consignes", "body": "Version 2", "base_rev": src["rev"]})
    assert call(admin, "GET", f"/wiki/pages/{pid}?lang=en")["shown"]["stale"] is False


@needs_db
def test_a_version_changed_by_someone_else_is_refused(setup):
    admin, _, _ = setup
    pid = call(admin, "POST", "/wiki/pages", {"source_lang": "en", "title": "Safety", "body": "a"}, 201)["id"]
    first = call(admin, "GET", f"/wiki/pages/{pid}")["shown"]["rev"]
    call(admin, "PUT", f"/wiki/pages/{pid}/versions/en", {"title": "Safety", "body": "b", "base_rev": first})
    r = admin.put(f"/api/v1/wiki/pages/{pid}/versions/en", json={"title": "Safety", "body": "c", "base_rev": first})
    assert r.status_code == 409 and r.json()["code"] == "wiki_conflict"
    r = admin.put(f"/api/v1/wiki/pages/{pid}/versions/en", json={"title": "Safety", "body": "c"})                   # sans base_rev : « créer » une version qui existe
    assert r.status_code == 409


@needs_db
def test_validation_and_deletions(setup):
    admin, _, _ = setup
    call(admin, "POST", "/wiki/pages", {"source_lang": "de", "title": "x", "body": ""}, 422)
    call(admin, "POST", "/wiki/pages", {"source_lang": "fr", "title": "   ", "body": ""}, 422)
    call(admin, "GET", "/wiki/pages/999999", None, 404)
    pid = call(admin, "POST", "/wiki/pages", {"source_lang": "fr", "title": "À supprimer", "body": ""}, 201)["id"]
    call(admin, "PUT", f"/wiki/pages/{pid}/versions/it", {"title": "Da eliminare", "body": ""})
    r = admin.request("DELETE", f"/api/v1/wiki/pages/{pid}/versions/fr", json={})
    assert r.status_code == 409 and r.json()["code"] == "wiki_source_version"
    assert [v["lang"] for v in call(admin, "DELETE", f"/wiki/pages/{pid}/versions/it")["versions"]] == ["fr"]
    call(admin, "DELETE", f"/wiki/pages/{pid}/versions/it", None, 404)
    call(admin, "DELETE", f"/wiki/pages/{pid}", None, 204)
    call(admin, "GET", f"/wiki/pages/{pid}", None, 404)


@needs_db
def test_search_ignores_accents_understands_word_forms_and_forgives_typos(setup):
    admin, viewer, _ = setup
    a = call(admin, "POST", "/wiki/pages", {"source_lang": "fr", "title": "Compteurs d'électricité",
                                            "body": "Relever les compteurs chaque lundi matin avant la réunion."}, 201)["id"]
    b = call(admin, "POST", "/wiki/pages", {"source_lang": "en", "title": "Boiler start-up",
                                            "body": "Open the fuel valve slowly, then check the pressure gauge."}, 201)["id"]
    c = call(admin, "POST", "/wiki/pages", {"source_lang": "fr", "title": "Nettoyage", "body": "Rincer les cuves à l'eau chaude."}, 201)["id"]

    def ids(q, lang="fr"):
        return [r["id"] for r in call(viewer, "GET", f"/wiki/pages?lang={lang}&q={q}")["rows"]]

    assert ids("electricite")[0] == a                   # sans accents (une autre page parle aussi d'électricité, mais pas dans son titre)
    assert a in ids("compteur") and ids("compteur")[0] == a            # singulier / pluriel
    assert ids("gauge", "en") == [b]
    assert ids("pressure", "fr") == [b]                 # une page d'une autre langue répond aussi
    assert a in ids("elctricité")                       # faute de frappe (titre)
    assert c in ids("cuve")
    assert ids("introuvable") == [] and call(viewer, "GET", "/wiki/pages?lang=fr&q=%20")["meta"]["q"] is None
    hit = next(r for r in call(viewer, "GET", "/wiki/pages?lang=fr&q=lundi")["rows"] if r["id"] == a)
    assert "lundi" in hit["snippet"]["text"] and hit["snippet"]["marks"]


@needs_db
def test_search_shows_the_page_in_the_requested_language_when_that_version_matches(setup):
    admin, viewer, _ = setup
    pid = call(admin, "POST", "/wiki/pages", {"source_lang": "fr", "title": "Vanne de sécurité", "body": "Contrôler la vanne chaque semaine."}, 201)["id"]
    call(admin, "PUT", f"/wiki/pages/{pid}/versions/en", {"title": "Safety valve", "body": "Check the valve every week."})
    en = next(r for r in call(viewer, "GET", "/wiki/pages?lang=en&q=valve")["rows"] if r["id"] == pid)
    assert en["lang"] == "en" and en["title"] == "Safety valve"
    fr = next(r for r in call(viewer, "GET", "/wiki/pages?lang=fr&q=vanne")["rows"] if r["id"] == pid)
    assert fr["lang"] == "fr"


@needs_db
def test_list_shows_the_title_in_the_interface_language_and_the_languages_available(setup):
    admin, viewer, _ = setup
    pid = call(admin, "POST", "/wiki/pages", {"source_lang": "fr", "title": "Titre FR", "body": ""}, 201)["id"]
    call(admin, "PUT", f"/wiki/pages/{pid}/versions/it", {"title": "Titolo IT", "body": ""})
    row = next(r for r in call(viewer, "GET", "/wiki/pages?lang=it")["rows"] if r["id"] == pid)
    assert row["title"] == "Titolo IT" and row["langs"] == ["fr", "it"] and row["source_lang"] == "fr"
    row = next(r for r in call(viewer, "GET", "/wiki/pages?lang=en")["rows"] if r["id"] == pid)
    assert row["title"] == "Titre FR" and row["lang"] == "fr"
    call(viewer, "GET", "/wiki/pages?lang=xx", None, 422)


@needs_db
def test_automatic_translation_is_marked_and_never_overwrites_a_person_without_confirmation(setup):
    admin, _, app = setup
    pid = call(admin, "POST", "/wiki/pages", {"source_lang": "fr", "title": "Mise en route", "body": "# Étape\n\nAppuyer sur **start**."}, 201)["id"]
    page = call(admin, "POST", f"/wiki/pages/{pid}/versions/en/auto", {})
    assert page["shown"]["origin"] == "auto" and page["shown"]["title"] == "MISE EN ROUTE" and page["shown"]["body"] == "# ÉTAPE\n\nAPPUYER SUR **START**."
    again = call(admin, "POST", f"/wiki/pages/{pid}/versions/en/auto")            # une traduction automatique se remplace sans confirmation
    assert again["shown"]["rev"] == page["shown"]["rev"] + 1
    edited = call(admin, "PUT", f"/wiki/pages/{pid}/versions/en", {"title": "Start-up", "body": "Press start.", "base_rev": again["shown"]["rev"]})
    assert edited["shown"]["origin"] == "manual"                                    # relue / corrigée par une personne
    r = admin.post(f"/api/v1/wiki/pages/{pid}/versions/en/auto", json={})
    assert r.status_code == 409 and r.json()["code"] == "wiki_overwrite"
    assert call(admin, "POST", f"/wiki/pages/{pid}/versions/en/auto", {"overwrite": True})["shown"]["origin"] == "auto"
    r = admin.post(f"/api/v1/wiki/pages/{pid}/versions/fr/auto", json={})
    assert r.status_code == 409 and r.json()["code"] == "wiki_source_version"
    call(admin, "POST", f"/wiki/pages/{pid}/versions/de/auto", {}, 422)


@needs_db
def test_automatic_translation_unavailable_or_failing(setup, monkeypatch):
    admin, _, app = setup
    pid = call(admin, "POST", "/wiki/pages", {"source_lang": "fr", "title": "Titre", "body": "Texte"}, 201)["id"]
    saved = app.state.wiki_translator
    try:
        app.state.wiki_translator = None
        monkeypatch.delenv("FLOWMON_DEEPL_KEY", raising=False)
        assert call(admin, "GET", "/wiki/config") == {"auto_translation": False}
        r = admin.post(f"/api/v1/wiki/pages/{pid}/versions/en/auto", json={})
        assert r.status_code == 503 and r.json()["code"] == "translation_unavailable"

        def failing(source, target):
            def translate(texts):
                raise wiki_translate.TranslationError("DeepL answered 456 (quota exceeded)")
            return translate

        app.state.wiki_translator = failing
        r = admin.post(f"/api/v1/wiki/pages/{pid}/versions/en/auto", json={})
        assert r.status_code == 502 and r.json()["code"] == "translation_failed" and "quota" in r.json()["detail"]
        assert [v["lang"] for v in call(admin, "GET", f"/wiki/pages/{pid}")["versions"]] == ["fr"]          # rien n'a été écrit
    finally:
        app.state.wiki_translator = saved


@needs_db
def test_migration_009_can_be_replayed(setup):
    with psycopg.connect(URL, autocommit=True) as conn:
        names = apply_migrations(conn)
        assert "008_wiki_extensions.sql" in names and "009_wiki.sql" in names
        assert apply_migrations(conn)


# ----------------------------------------------------------------------------- DeepL : appels HTTP simulés
class _Resp:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


def test_deepl_batches_respect_the_count_and_size_limits():
    from flowmon import wiki_translate as wt
    assert [len(b) for b in wt.batches(["a"] * 95)] == [40, 40, 15]
    big = ["x" * 50_000] * 5
    assert [len(b) for b in wt.batches(big)] == [1, 1, 1, 1, 1]
    assert wt.batches([]) == []


def test_deepl_translator_uses_the_right_server_headers_and_options(monkeypatch):
    from flowmon import wiki_translate as wt
    seen = []

    def fake(req, timeout=0):
        seen.append(req)
        texts = json.loads(req.data)["text"]
        return _Resp({"translations": [{"text": t.upper()} for t in texts]})

    monkeypatch.setattr(wt.urllib.request, "urlopen", fake)
    assert wt.deepl_translator("fr", "en", "abc:fx")(["un", "deux"]) == ["UN", "DEUX"]
    req = seen[0]
    assert req.full_url == "https://api-free.deepl.com/v2/translate"
    assert req.get_header("Authorization") == "DeepL-Auth-Key abc:fx"
    sent = json.loads(req.data)
    assert (sent["source_lang"], sent["target_lang"], sent["tag_handling"], sent["ignore_tags"]) == ("FR", "EN-GB", "xml", ["keep"])
    wt.deepl_translator("fr", "it", "paid-key")(["x"])
    assert seen[1].full_url == "https://api.deepl.com/v2/translate"


def test_deepl_errors_are_explained(monkeypatch):
    import io
    import urllib.error
    from flowmon import wiki_translate as wt

    def refuse(code):
        def fake(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(b""))
        return fake

    for code, word in ((403, "refused"), (456, "quota"), (429, "too many")):
        monkeypatch.setattr(wt.urllib.request, "urlopen", refuse(code))
        with pytest.raises(wt.TranslationError, match=word):
            wt.deepl_translator("fr", "en", "k:fx")(["a"])


def test_deepl_check_reports_usage_and_a_sample(monkeypatch):
    from flowmon import wiki_translate as wt

    def fake(req, timeout=0):
        if req.full_url.endswith("/v2/usage"):
            return _Resp({"character_count": 120, "character_limit": 500000})
        return _Resp({"translations": [{"text": "Hello <keep>**</keep>world<keep>**</keep>"}]})

    monkeypatch.setattr(wt.urllib.request, "urlopen", fake)
    assert wt.check("k:fx") == {"used": 120, "limit": 500000, "sample": "Hello <keep>**</keep>world<keep>**</keep>"}


def test_markdown_images_keep_their_address_and_translate_the_description():
    from flowmon import wiki_translate as wt
    seen = []

    def fake(texts):
        seen.extend(texts)
        return [t.replace("Capture", "Screenshot") for t in texts]

    out = wt.translate_markdown("![Capture de l'écran](img:usine)", fake)
    assert out == "![Screenshot de l'écran](img:usine)"
    assert seen == ["<keep>![</keep>Capture de l'écran<keep>](img:usine)</keep>"]


def test_dotenv_provides_the_deepl_key_without_overriding_the_environment(tmp_path, monkeypatch):
    from flowmon import cli
    (tmp_path / ".env").write_text("# secret\nPOSTGRES_PASSWORD=x\nDEEPL_KEY='abc:fx'\n", encoding="utf-8")
    sub = tmp_path / "backend"
    sub.mkdir()
    monkeypatch.delenv("FLOWMON_DEEPL_KEY", raising=False)
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    assert cli.load_dotenv(sub) == tmp_path / ".env"
    assert os.environ["FLOWMON_DEEPL_KEY"] == "abc:fx"
    assert "POSTGRES_PASSWORD" not in os.environ
    monkeypatch.setenv("FLOWMON_DEEPL_KEY", "from-terminal")
    cli.load_dotenv(sub)
    assert os.environ["FLOWMON_DEEPL_KEY"] == "from-terminal"


# ----------------------------------------------------------------------------- arborescence
def _new(admin, title, parent=None):
    return call(admin, "POST", "/wiki/pages", {"source_lang": "fr", "title": title, "body": "", **({"parent_id": parent} if parent else {})}, 201)["id"]


def _tree(admin):
    rows = call(admin, "GET", "/wiki/pages?lang=fr")["rows"]
    out: dict = {}
    for r in rows:                                       # la liste est à plat, triée par position : on regroupe par parent
        if r["title"].startswith("T-"):
            out.setdefault(r["parent_id"], []).append(r["title"])
    return out


@needs_db
def test_pages_form_a_tree_that_can_be_reordered_and_moved(setup):
    admin, viewer, _ = setup
    a, b = _new(admin, "T-A"), _new(admin, "T-B")
    a1, a2 = _new(admin, "T-A1", a), _new(admin, "T-A2", a)
    tree = _tree(admin)
    assert [t for t in tree[None] if t in ("T-A", "T-B")] == ["T-A", "T-B"] and tree[a] == ["T-A1", "T-A2"]
    page = call(admin, "GET", f"/wiki/pages/{a2}?lang=fr")
    assert [x["title"] for x in page["breadcrumb"]] == ["T-A"] and page["parent_id"] == a
    assert [x["title"] for x in call(admin, "GET", f"/wiki/pages/{a}")["children"]] == ["T-A1", "T-A2"]
    call(admin, "PUT", f"/wiki/pages/{a2}/move", {"parent_id": a, "before_id": a1})                       # réordonner
    assert [x["title"] for x in call(admin, "GET", f"/wiki/pages/{a}")["children"]] == ["T-A2", "T-A1"]
    call(admin, "PUT", f"/wiki/pages/{a1}/move", {"parent_id": b})                                         # changer de parent, à la fin
    assert [x["title"] for x in call(admin, "GET", f"/wiki/pages/{b}")["children"]] == ["T-A1"]
    call(admin, "PUT", f"/wiki/pages/{a1}/move", {})                                                       # retour à la racine
    assert call(admin, "GET", f"/wiki/pages/{a1}")["parent_id"] is None
    call(viewer, "PUT", f"/wiki/pages/{a1}/move", {"parent_id": a}, 403)


@needs_db
def test_a_page_cannot_be_moved_into_itself_or_with_a_wrong_neighbour(setup):
    admin, _, _ = setup
    a = _new(admin, "T-C")
    c = _new(admin, "T-C1", a)
    d = _new(admin, "T-C11", c)
    for parent in (a, c, d):
        call(admin, "PUT", f"/wiki/pages/{a}/move", {"parent_id": parent}, 422)
    call(admin, "PUT", f"/wiki/pages/{d}/move", {"parent_id": a, "before_id": d}, 422)
    call(admin, "PUT", f"/wiki/pages/{d}/move", {"parent_id": a, "before_id": 999999}, 422)
    call(admin, "PUT", f"/wiki/pages/{d}/move", {"parent_id": 999999}, 422)
    call(admin, "POST", "/wiki/pages", {"source_lang": "fr", "title": "x", "parent_id": 999999}, 422)
    call(admin, "PUT", "/wiki/pages/999999/move", {}, 404)


@needs_db
def test_deleting_a_page_lifts_its_sub_pages(setup):
    admin, _, _ = setup
    a = _new(admin, "T-D")
    b = _new(admin, "T-D1", a)
    c = _new(admin, "T-D11", b)
    e = _new(admin, "T-D12", b)
    call(admin, "DELETE", f"/wiki/pages/{b}", None, 204)
    assert [x["title"] for x in call(admin, "GET", f"/wiki/pages/{a}")["children"]] == ["T-D11", "T-D12"]
    assert call(admin, "GET", f"/wiki/pages/{c}")["parent_id"] == a and call(admin, "GET", f"/wiki/pages/{e}")["parent_id"] == a


# ----------------------------------------------------------------------------- images
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")


def _b64(data: bytes) -> str:
    import base64
    return base64.b64encode(data).decode()


@needs_db
def test_images_are_checked_by_content_stored_once_and_served_with_caching(setup):
    admin, viewer, _ = setup
    up = call(admin, "POST", "/wiki/images", {"name": "écran: coûts.png", "data": _b64(PNG)}, 201)
    assert up["url"] == f"/api/v1/wiki/images/{up['id']}" and "/" not in up["name"] and ":" not in up["name"]
    assert call(admin, "POST", "/wiki/images", {"name": "again.png", "data": _b64(PNG)}, 201)["id"] == up["id"]          # même image : même adresse
    r = viewer.get(up["url"])                                                                                               # tout lecteur la voit
    assert r.status_code == 200 and r.content == PNG and r.headers["content-type"] == "image/png"
    assert r.headers["x-content-type-options"] == "nosniff" and "max-age" in r.headers["cache-control"]
    assert viewer.get(up["url"], headers={"If-None-Match": r.headers["etag"]}).status_code == 304
    call(viewer, "POST", "/wiki/images", {"name": "x.png", "data": _b64(PNG)}, 403)
    call(admin, "POST", "/wiki/images", {"name": "x.svg", "data": _b64(b"<svg onload='alert(1)'/>")}, 422)             # SVG et HTML refusés
    call(admin, "POST", "/wiki/images", {"name": "x.png", "data": _b64(b"GIF89a" + b"x" * (5 * 1024 * 1024 + 10))}, 413)
    call(admin, "POST", "/wiki/images", {"name": "x.png", "data": "pas du base64 !"}, 422)
    call(admin, "POST", "/wiki/images", {"name": "x.png", "data": ""}, 422)
    assert viewer.get("/api/v1/wiki/images/999999").status_code == 404
    assert wiki.sniff_image(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"


# ----------------------------------------------------------------------------- pages livrées (flowmon load-docs)
from flowmon import wiki_seed  # noqa: E402


def _write(folder, name, title, body, parent=None, order=100):
    head = f"---\ntitle: {title}\n" + (f"parent: {parent}\n" if parent else "") + f"order: {order}\n---\n"
    (folder / name).write_text(head + body, encoding="utf-8")


def test_seed_files_are_validated(tmp_path):
    (tmp_path / "Bad Name.fr.md").write_text("x")
    with pytest.raises(wiki_seed.SeedError, match="nom attendu"):
        wiki_seed.scan(tmp_path)
    (tmp_path / "Bad Name.fr.md").unlink()
    (tmp_path / "a.fr.md").write_text("pas d'en-tête")
    with pytest.raises(wiki_seed.SeedError, match="en-tête"):
        wiki_seed.scan(tmp_path)
    _write(tmp_path, "a.fr.md", "A", "x", parent="ghost")
    with pytest.raises(wiki_seed.SeedError, match="ghost"):
        wiki_seed.scan(tmp_path)


def test_seed_rewrites_images_and_page_links():
    warnings = []
    out = wiki_seed.rewrite("![a](img:x.png) [b](wiki:couts) [c](wiki:nope) ![d](img:no.png)", {"couts": 7}, {"x.png": "/api/v1/wiki/images/3"}, warnings.append)
    assert out == "![a](/api/v1/wiki/images/3) [b](#/docs?page=7) [c](wiki:nope) ![d](img:no.png)"
    assert len(warnings) == 2


@needs_db
def test_shipped_pages_have_no_broken_link_parent_or_image():
    versions = wiki_seed.scan(wiki_seed.FOLDER)
    slugs = {v.slug for v in versions}
    images = {p.name for p in (wiki_seed.FOLDER / "img").iterdir()}
    used = {m[2] for v in versions for m in wiki_seed._IMG.finditer(v.body)}
    assert {m[2] for v in versions for m in wiki_seed._LINK.finditer(v.body)} <= slugs
    assert {v.parent for v in versions if v.parent} <= slugs
    assert used == images                                    # ni image manquante, ni image inutilisée
    assert {"projet", "equipements"} <= slugs                # adresses connues de l'application


def test_load_docs_creates_pages_in_order_and_never_overwrites_edits(setup, tmp_path):
    admin, _, _ = setup
    (tmp_path / "img").mkdir()
    (tmp_path / "img" / "a.png").write_bytes(PNG)
    _write(tmp_path, "s-guide.fr.md", "S-Guide", "Voir [Coûts](wiki:s-couts)\n\n![x](img:a.png)", order=10)
    _write(tmp_path, "s-couts.fr.md", "S-Coûts", "v1", parent="s-guide", order=20)
    _write(tmp_path, "s-usine.fr.md", "S-Usine", "v1", parent="s-guide", order=10)
    _write(tmp_path, "s-usine.en.md", "S-Plant", "v1 en", parent="s-guide")
    with psycopg.connect(URL, autocommit=True, row_factory=psycopg.rows.dict_row) as conn:
        first = wiki_seed.load(conn, tmp_path)
        assert sorted(first.created) == ["s-couts", "s-guide", "s-usine", "s-usine/en"] and first.images == 1 and not first.warnings
        guide = conn.execute("SELECT id FROM wiki_page WHERE slug = 's-guide'").fetchone()["id"]
        kids = [r["slug"] for r in conn.execute("SELECT slug FROM wiki_page WHERE parent_id = %s ORDER BY position", (guide,)).fetchall()]
        assert kids == ["s-usine", "s-couts"]                                       # selon `order`, pas l'ordre alphabétique
        body = conn.execute("SELECT body FROM wiki_translation WHERE page_id = %s AND lang = 'fr'", (guide,)).fetchone()["body"]
        couts = conn.execute("SELECT id FROM wiki_page WHERE slug = 's-couts'").fetchone()["id"]
        assert f"(#/docs?page={couts})" in body and "(/api/v1/wiki/images/" in body and "img:" not in body
        # relance identique : rien ne change
        again = wiki_seed.load(conn, tmp_path)
        assert not again.created and not again.updated and not again.kept and again.unchanged == 4
        # texte livré modifié, page non touchée : mise à jour
        _write(tmp_path, "s-couts.fr.md", "S-Coûts", "v2", parent="s-guide", order=20)
        assert wiki_seed.load(conn, tmp_path).updated == ["s-couts/fr"]
        # quelqu'un modifie la page dans l'application : la version livrée suivante ne l'écrase pas
        rev = conn.execute("SELECT rev FROM wiki_translation WHERE page_id = %s AND lang = 'fr'", (couts,)).fetchone()["rev"]
        wiki.save_version(conn, couts, "fr", "S-Coûts", "texte retouché à la main", rev, None)
        _write(tmp_path, "s-couts.fr.md", "S-Coûts", "v3", parent="s-guide", order=20)
        kept = wiki_seed.load(conn, tmp_path)
        assert kept.kept == ["s-couts/fr"] and not kept.updated
        assert conn.execute("SELECT body FROM wiki_translation WHERE page_id = %s AND lang = 'fr'", (couts,)).fetchone()["body"] == "texte retouché à la main"
        assert wiki_seed.load(conn, tmp_path, force=True).updated == ["s-couts/fr"]
        # la page déplacée par quelqu'un reste où elle est
        usine = conn.execute("SELECT id FROM wiki_page WHERE slug = 's-usine'").fetchone()["id"]
        wiki.move_page(conn, usine, None)
        wiki_seed.load(conn, tmp_path)
        assert conn.execute("SELECT parent_id FROM wiki_page WHERE id = %s", (usine,)).fetchone()["parent_id"] is None
        wiki_seed.load(conn, tmp_path, force=True)                                   # `force` : retour au rangement livré
        assert conn.execute("SELECT parent_id FROM wiki_page WHERE id = %s", (usine,)).fetchone()["parent_id"] == guide
        # traduction automatique : seulement les versions manquantes (substitut sans réseau)
        done = wiki_seed.load(conn, tmp_path, translate=("it",), translator_factory=lambda s, t: _fake)
        assert sorted(done.translated) == ["s-couts/it", "s-guide/it", "s-usine/it"]
        assert not wiki_seed.load(conn, tmp_path, translate=("it",), translator_factory=lambda s, t: _fake).translated
        conn.execute("DELETE FROM wiki_page WHERE slug LIKE 's-%%'")


# --------------------------------------------------------------------- fiche d'un équipement
@pytest.fixture
def equipment(setup):
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("DELETE FROM entity WHERE code LIKE 'wk\\_%'")
        conn.execute("INSERT INTO entity (code, name, name_i18n) VALUES ('wk_pompe', 'Pump', '{\"en\": \"Pump\", \"fr\": \"Pompe\"}'), ('wk_cuve', 'Tank', NULL)")
    yield
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("DELETE FROM wiki_page WHERE entity_code IS NOT NULL")                # y compris les fiches adoptées pour les équipements de démonstration
        conn.execute("DELETE FROM entity WHERE code LIKE 'wk\\_%'")


@needs_db
def test_the_first_description_of_an_equipment_creates_its_page_under_the_equipment_page(setup, equipment):
    admin, viewer, _ = setup
    assert call(viewer, "GET", "/wiki/equipment/wk_pompe?lang=fr") == {"code": "wk_pompe", "page": None}
    call(admin, "GET", "/wiki/equipment/inconnu?lang=fr", None, 404)
    assert call(admin, "PUT", "/wiki/equipment/wk_pompe", {"lang": "fr", "body": "   "}) == {"code": "wk_pompe", "page": None}       # rien à créer
    doc = call(admin, "PUT", "/wiki/equipment/wk_pompe", {"lang": "fr", "body": "Pompe principale : **7,5 kW**."})
    page = doc["page"]
    assert page["title"] == "Pompe" and page["lang"] == "fr" and page["source_lang"] == "fr" and page["body"].startswith("Pompe principale") and not page["fallback"]
    full = call(viewer, "GET", f"/wiki/pages/{page['id']}?lang=fr")
    assert full["entity_code"] == "wk_pompe" and [b["title"] for b in full["breadcrumb"]] == ["Équipements"]
    root = full["parent_id"]
    assert call(viewer, "GET", f"/wiki/pages/{root}")["slug"] == "equipements"
    # la page est une page comme les autres : la recherche la trouve, la liste dit de quel équipement il s'agit
    assert any(r["id"] == page["id"] for r in call(viewer, "GET", "/wiki/pages?lang=fr&q=7,5 kW")["rows"])
    assert next(r for r in call(viewer, "GET", "/wiki/pages?lang=fr")["rows"] if r["id"] == page["id"])["entity_code"] == "wk_pompe"
    # un deuxième équipement : même page parente, pas de doublon
    other = call(admin, "PUT", "/wiki/equipment/wk_cuve", {"lang": "en", "body": "Main tank."})["page"]
    assert other["title"] == "Tank" and call(viewer, "GET", f"/wiki/pages/{other['id']}")["parent_id"] == root


@needs_db
def test_equipment_description_is_edited_in_place_and_refuses_a_stale_revision(setup, equipment):
    admin, viewer, _ = setup
    first = call(admin, "PUT", "/wiki/equipment/wk_pompe", {"lang": "fr", "body": "v1"})["page"]
    call(viewer, "PUT", "/wiki/equipment/wk_pompe", {"lang": "fr", "body": "pirate", "base_rev": first["rev"]}, 403)
    second = call(admin, "PUT", "/wiki/equipment/wk_pompe", {"lang": "fr", "body": "v2", "base_rev": first["rev"]})["page"]
    assert second["id"] == first["id"] and second["body"] == "v2" and second["rev"] == first["rev"] + 1 and second["title"] == "Pompe"
    call(admin, "PUT", "/wiki/equipment/wk_pompe", {"lang": "fr", "body": "v3", "base_rev": first["rev"]}, 409)       # lue avant la v2
    call(admin, "PUT", "/wiki/equipment/wk_pompe", {"lang": "fr", "body": "v3"}, 409)                                  # version existante : base_rev obligatoire
    # une autre langue : version créée dans cette langue, titre = nom de l'équipement dans cette langue
    en = call(admin, "PUT", "/wiki/equipment/wk_pompe", {"lang": "en", "body": "Main pump"})["page"]
    assert en["lang"] == "en" and en["title"] == "Pump" and en["id"] == first["id"]
    # lue dans une langue sans version : on montre la source
    it = call(viewer, "GET", "/wiki/equipment/wk_pompe?lang=it")["page"]
    assert it["lang"] == "fr" and it["fallback"] and it["body"] == "v2"
    # vider la description garde la page (elle reste dans la documentation)
    assert call(admin, "PUT", "/wiki/equipment/wk_pompe", {"lang": "fr", "body": "", "base_rev": second["rev"]})["page"]["body"] == ""


@needs_db
def test_descriptions_from_the_factory_file_become_pages_once(setup, equipment):
    with psycopg.connect(URL, autocommit=True, row_factory=psycopg.rows.dict_row) as conn:
        conn.execute("UPDATE entity SET description = 'Puissance : 7,5 kW' WHERE code = 'wk_pompe'")
        adopted = wiki.adopt_entity_descriptions(conn)
        assert "wk_pompe" in adopted and "wk_cuve" not in adopted                          # wk_cuve n'a pas de description : rien
        page = wiki.equipment_doc(conn, "wk_pompe", "fr")["page"]
        assert page["body"] == "Puissance : 7,5 kW" and page["title"] == "Pompe"
        assert wiki.adopt_entity_descriptions(conn) == []                                 # la page fait foi : jamais deux fois
        conn.execute("UPDATE entity SET description = 'changée dans le fichier' WHERE code = 'wk_pompe'")
        assert wiki.adopt_entity_descriptions(conn) == [] and wiki.equipment_doc(conn, "wk_pompe", "fr")["page"]["body"] == "Puissance : 7,5 kW"


@needs_db
def test_migration_012_can_be_replayed(setup):
    sql = (ROOT / "db" / "migrations" / "012_wiki_equipment.sql").read_text(encoding="utf-8")
    with psycopg.connect(URL, autocommit=True) as conn:
        for _ in range(2):
            for statement in split_sql(sql):
                conn.execute(statement)
