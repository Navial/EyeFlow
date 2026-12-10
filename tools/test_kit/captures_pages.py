"""Captures des pages principales (Usine, Alertes, Règles, Flux, Prix, Administration).

Usage : python tools/test_kit/captures_pages.py [dossier_sortie] [url_front] [projet]
Prérequis : API et front lancés (voir DEPLOY.md), Playwright Python installé.
Par défaut : ./captures, http://127.0.0.1:5173, projet usine_pilote.
"""
import os, sys
from playwright.sync_api import sync_playwright

out = sys.argv[1] if len(sys.argv) > 1 else 'captures'
base = sys.argv[2] if len(sys.argv) > 2 else 'http://127.0.0.1:5173'
projet = sys.argv[3] if len(sys.argv) > 3 else 'usine_pilote'
os.makedirs(out, exist_ok=True)
pages = {'usine':'#/usine','alertes':'#/alerts','regles':'#/alerts?tab=rules','flux':'#/flux','prix':'#/prix?section=pleins','admin':'#/admin?section=accounts'}
with sync_playwright() as pw:
    b = pw.chromium.launch(); c = b.new_context(viewport={'width':1440,'height':900})
    c.add_init_script("localStorage.setItem('flowmon.project','%s');" % projet + "localStorage.setItem('flowmon.lang','fr')")
    p = c.new_page()
    for n,h in pages.items():
        p.goto(base+'/'+h); p.wait_for_timeout(3500)
        p.screenshot(path=f'{out}/{n}.png')
        print('##',n, p.inner_text('body')[:350].replace('\n',' | '))
    b.close()
