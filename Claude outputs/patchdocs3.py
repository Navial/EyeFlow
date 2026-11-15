import sys, pathlib
root = pathlib.Path(sys.argv[1]); add = pathlib.Path(sys.argv[2]).read_text(encoding='utf-8')
p = root/'NOTES_G.md'; s = p.read_text(encoding='utf-8')
def rep(a,b):
    global s
    if s.count(a)!=1: print('CIBLE',s.count(a),a[:50]); return
    s=s.replace(a,b)
rep("3. **Lot 3** : édition — #1, #2","3. **Lot 3** (fait, 11 nov. 2026, voir « Réalisé au lot 3 ») : édition — #1, #2")
rep("- **Limites connues (lot 3)** : on ne peut pas encore effacer un maximum déjà saisi sur une ligne existante (on peut le changer) ; pas de crayon par ligne, pas de description riche.\n","- **Limites connues (levées au lot 3)** : effacer un maximum, crayon par ligne, description riche.\n")
if 'Réalisé au lot 3' not in s.split('Réalisé au lot 3 — édition')[0] or True:
    if '## Réalisé au lot 3' not in s: s=s.rstrip('\n')+'\n\n'+add
p.write_text(s,encoding='utf-8',newline='\n')
c=root/'CLAUDE.md'; t=c.read_text(encoding='utf-8')
if t.count("vitest, 205 tests")==1: t=t.replace("vitest, 205 tests","vitest, 213 tests"); c.write_text(t,encoding='utf-8',newline='\n')
else: print('CLAUDE cible',t.count("vitest, 205 tests"))
