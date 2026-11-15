"""Traduction automatique d'une page (optionnelle) : DeepL, texte Markdown conservé.

Le Markdown est traduit ligne par ligne : les marques de début de ligne (`#`, `-`, `1.`, `>`, `- [ ]`) et les blocs de code restent
tels quels ; dans le texte, tout ce qui est syntaxe (`**`, `*`, `_`, `~~`, `` `code` ``, `[`, `](adresse)`) est enveloppé dans
`<keep>...</keep>` : DeepL (`tag_handling=xml`, `ignore_tags=keep`) le laisse intact et ne traduit que les mots.

Activation : variable d'environnement FLOWMON_DEEPL_KEY (une clé gratuite se termine par `:fx` et utilise api-free.deepl.com).
Sans clé, la fonction est absente (l'interface n'affiche pas le bouton). Le texte de la page est envoyé à DeepL : voir DEPLOY.md.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from html import escape, unescape

DEEPL_TARGET = {"en": "EN-GB", "fr": "FR", "it": "IT"}
DEEPL_SOURCE = {"en": "EN", "fr": "FR", "it": "IT"}
BATCH = 40                          # DeepL accepte 50 textes par requête
BATCH_BYTES = 90_000                # et 128 Kio par requête : on reste en dessous

Translator = Callable[[Sequence[str]], list[str]]     # textes (avec balises <keep>) -> textes traduits, même ordre


class TranslationError(Exception):
    """Le fournisseur a refusé ou n'a pas répondu (quota dépassé, clé invalide, réseau...)."""


def deepl_key() -> str | None:
    return os.environ.get("FLOWMON_DEEPL_KEY", "").strip() or None


def available() -> bool:
    return deepl_key() is not None


def deepl_base(key: str) -> str:
    return "https://api-free.deepl.com" if key.endswith(":fx") else "https://api.deepl.com"


def _explain(code: int) -> str:
    return {400: "request refused (bad parameters)", 403: "the API key is refused (invalid or revoked)",
            429: "too many requests, retry in a moment", 456: "monthly quota exceeded",
            500: "DeepL is having trouble, retry later", 503: "DeepL is temporarily unavailable"}.get(code, "unexpected answer")


def deepl_call(key: str, path: str, payload: dict | None = None) -> dict:
    """Appel brut de l'API DeepL (GET sans charge, sinon POST JSON). TranslationError avec un message clair en cas d'échec."""
    req = urllib.request.Request(deepl_base(key) + path, method="POST" if payload is not None else "GET",
                                 data=None if payload is None else json.dumps(payload).encode(),
                                 headers={"Authorization": f"DeepL-Auth-Key {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raise TranslationError(f"DeepL answered {exc.code}: {_explain(exc.code)}") from None
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
        raise TranslationError(f"DeepL is unreachable: {exc}") from None


def batches(texts: Sequence[str]) -> list[list[str]]:
    """Découpe en lots de 40 textes et ~90 Ko au plus (limites de DeepL)."""
    out: list[list[str]] = []
    cur: list[str] = []
    size = 0
    for t in texts:
        n = len(t.encode())
        if cur and (len(cur) >= BATCH or size + n > BATCH_BYTES):
            out.append(cur)
            cur, size = [], 0
        cur.append(t)
        size += n
    if cur:
        out.append(cur)
    return out


def deepl_translator(source: str, target: str, key: str | None = None) -> Translator:
    key = key or deepl_key()
    if not key:
        raise TranslationError("No translation key is configured")

    def translate(texts: Sequence[str]) -> list[str]:
        out: list[str] = []
        for chunk in batches(texts):
            data = deepl_call(key, "/v2/translate", {"text": chunk, "source_lang": DEEPL_SOURCE[source], "target_lang": DEEPL_TARGET[target],
                                                     "tag_handling": "xml", "ignore_tags": ["keep"], "preserve_formatting": True})
            got = [t.get("text", "") for t in data.get("translations", [])]
            if len(got) != len(chunk):
                raise TranslationError("DeepL returned an unexpected answer")
            out.extend(got)
        return out

    return translate


def check(key: str | None = None) -> dict:
    """Vérifie la clé : consommation (/v2/usage) puis une traduction minuscule. Retourne {used, limit, sample}."""
    key = key or deepl_key()
    if not key:
        raise TranslationError("FLOWMON_DEEPL_KEY is not set")
    usage = deepl_call(key, "/v2/usage")
    sample = deepl_translator("fr", "en", key)(["Bonjour <keep>**</keep>le monde<keep>**</keep>"])[0]
    return {"used": usage.get("character_count"), "limit": usage.get("character_limit"), "sample": sample}


# ----------------------------------------------------------------------------- Markdown <-> texte à traduire
_PREFIX = re.compile(r"^(\s*(?:#{1,6}[ \t]+|>+[ \t]*|[-*+][ \t]+(?:\[[ xX]\][ \t]+)?|\d+[.)][ \t]+)*)(.*)$")
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
_TABLE_SEPARATOR = re.compile(r"^\s*\|?(\s*:?-{2,}:?\s*\|?)+\s*$")
_INLINE = re.compile(r"""
    (?P<code>`[^`\n]+`)                       # code en ligne : intact
  | (?P<link>\]\([^)\n]*\))                   # ](adresse) : intact ; le texte du lien reste traduit
  | (?P<mark>!\[|\*\*|~~|[*\[]|(?<![A-Za-z0-9])_|_(?![A-Za-z0-9]))
""", re.X)


def _wrap(text: str) -> str:
    """Texte brut d'une ligne -> texte avec balises <keep> autour de la syntaxe Markdown, caractères XML protégés."""
    out, pos = [], 0
    for m in _INLINE.finditer(text):
        out.append(escape(text[pos:m.start()], quote=False))
        out.append(f"<keep>{escape(m.group(0), quote=False)}</keep>")
        pos = m.end()
    out.append(escape(text[pos:], quote=False))
    return "".join(out)


def _unwrap(text: str) -> str:
    return unescape(re.sub(r"</?keep>", "", text))


def translate_markdown(markdown: str, translate: Translator) -> str:
    """Traduit un texte Markdown avec `translate`, en gardant sa mise en forme. Les lignes vides, blocs de code et séparateurs restent."""
    lines = markdown.split("\n")
    plan: list[tuple[str, ...]] = []     # ('fixed', ligne) | ('line', préfixe, contenu) | ('cells', ligne)
    in_code = False
    for line in lines:
        if line.lstrip().startswith("```"):
            in_code = not in_code
            plan.append(("fixed", line))
        elif in_code or not line.strip() or _RULE.match(line):
            plan.append(("fixed", line))
        elif line.lstrip().startswith("|"):
            plan.append(("fixed", line) if _TABLE_SEPARATOR.match(line) else ("cells", line))
        else:
            prefix, content = _PREFIX.match(line).groups()
            plan.append(("line", prefix, content) if content.strip() else ("fixed", line))
    jobs: list[str] = []
    for item in plan:
        if item[0] == "line":
            jobs.append(_wrap(item[2]))
        elif item[0] == "cells":
            jobs.extend(_wrap(cell.strip()) if cell.strip() else "" for cell in item[1].strip().strip("|").split("|"))
    # les textes vides ne partent pas chez le fournisseur
    sendable = [j for j in jobs if j.strip()]
    answers = iter(translate(sendable) if sendable else [])
    done = [next(answers) if j.strip() else "" for j in jobs]
    results = iter(done)
    out: list[str] = []
    for item in plan:
        if item[0] == "fixed":
            out.append(item[1])
        elif item[0] == "line":
            out.append(item[1] + _unwrap(next(results)))
        else:
            n = len(item[1].strip().strip("|").split("|"))
            cells = [_unwrap(next(results)) for _ in range(n)]
            out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def translate_page(title: str, body: str, translate: Translator) -> tuple[str, str]:
    """(titre, texte) traduits. Le titre est du texte simple (sans balises)."""
    new_title = translate([escape(title, quote=False)])[0]
    return unescape(new_title).strip() or title, translate_markdown(body, translate)
