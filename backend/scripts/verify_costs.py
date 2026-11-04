"""Vérification des vues de coûts, de scénarios et de stock sur une base réelle (27 contrôles).

À lancer APRÈS avoir chargé la configuration et simulé les périodes ci-dessous, sur une base de test
(jamais la base d'un vrai client) :

    flowmon load-config config/usine_demo.yaml
    flowmon simulate --config config/usine_demo.yaml --sim-config config/usine_demo.simulation.yaml --start 2026-09-01 --end 2026-10-28
    flowmon simulate --config config/usine_demo.yaml --sim-config config/usine_demo.simulation.yaml --start 2026-12-28 --end 2027-01-04
    python backend/scripts/verify_costs.py          # DATABASE_URL comme pour la CLI

Vérifie : heures pleines/creuses (dont les limites 7 h et 22 h), passage à l'heure d'hiver, changement
de tarif au 1er janvier 2027, revenu d'injection, scénario « contrat_dynamique » (spot + 0,13), prix
manquant, niveau du silo, rendements.
"""
import os, sys, psycopg, datetime as dt
from zoneinfo import ZoneInfo
conn = psycopg.connect(os.environ.get("DATABASE_URL", "postgresql://flowmon:flowmon@127.0.0.1:5432/flowmon"), autocommit=True)
cur = conn.cursor()
TZ = ZoneInfo("Europe/Brussels")
ok = fail = 0
def check(name, cond, detail=""):
    global ok, fail
    if cond: ok += 1; print("OK  ", name)
    else: fail += 1; print("FAIL", name, detail)
def loc(y,m,d,h): return dt.datetime(y,m,d,h,tzinfo=TZ)
def row(sql, *a):
    cur.execute(sql, a); return cur.fetchone()
RES = "reseau_elec>tableau_elec:elec"
def price(ts, code=RES, view="v_flow_cost"):
    r = row(f"SELECT unit_price, period_name, tariff_code, cost, quantity FROM {view} WHERE flow_code=%s AND ts=%s", code, ts)
    return r
# A. HP/HC
for label, ts, exp, per in [("mardi 10h HP", loc(2026,10,6,10), 0.28, "HP"), ("mardi 23h HC", loc(2026,10,6,23), 0.19, "HC"),
                            ("mardi 3h HC", loc(2026,10,6,3), 0.19, "HC"), ("dimanche 12h HC", loc(2026,10,4,12), 0.19, "HC"),
                            ("lundi 7h HP (limite)", loc(2026,10,5,7), 0.28, "HP"), ("lundi 6h HC (limite)", loc(2026,10,5,6), 0.19, "HC")]:
    r = price(ts); check(label, r and float(r[0]) == exp and r[1] == per, r)
# B. heure d'hiver : 26 oct 2026 lundi, UTC+1. 06:00 UTC = 07:00 local -> HP ; 05:00 UTC = 06:00 local -> HC
r1 = price(dt.datetime(2026,10,26,6,tzinfo=dt.timezone.utc)); r2 = price(dt.datetime(2026,10,26,5,tzinfo=dt.timezone.utc))
check("passage à l'heure d'hiver : 07h locale (UTC+1) en HP", r1 and r1[1]=="HP", r1)
check("passage à l'heure d'hiver : 06h locale (UTC+1) en HC", r2 and r2[1]=="HC", r2)
# C. changement de tarif
r1 = price(loc(2026,12,31,10)); r2 = price(loc(2027,1,1,10)); r3 = price(loc(2027,1,1,10)); r4=price(loc(2026,12,31,23)); r5=price(loc(2027,1,1,0))
check("31/12/2026 10h au tarif 2026 (0,28)", r1 and float(r1[0])==0.28 and r1[2]=="elec_2026", r1)
check("01/01/2027 10h (vendredi, HP) au tarif 2027 (0,29)", r3 and float(r3[0])==0.29 and r3[2]=="elec_2027", r3)
check("01/01/2027 0h (vendredi, HC) au tarif 2027 (0,20)", r5 and float(r5[0])==0.20 and r5[2]=="elec_2027", r5)
check("31/12/2026 23h au tarif 2026 HC (0,19)", r4 and float(r4[0])==0.19, r4)
# D. solaire à 0, injection en revenu
r = row("SELECT min(unit_price), max(unit_price), bool_and(cost=0) FROM v_flow_cost WHERE flow_code='panneau_solaire>tableau_elec:elec'")
check("autoconsommation solaire à 0 €", r[0]==0 and r[1]==0 and r[2], r)
r = row("SELECT count(*) FILTER (WHERE quantity>0), count(*) FILTER (WHERE quantity>0 AND cost<0), min(unit_price), max(unit_price) FROM v_flow_cost WHERE flow_code='injection_pv'")
check("injection = revenu négatif au prix 0,06", r[0]>0 and r[0]==r[1] and float(r[2])==0.06==float(r[3]), r)
# E. scénario contrat dynamique
cur.execute("""SELECT a.ts, a.quantity, a.cost, d.cost, d.unit_price, ph.price
               FROM v_flow_cost_by_scenario a
               JOIN v_flow_cost_by_scenario d ON d.flow_id=a.flow_id AND d.ts=a.ts AND d.scenario='contrat_dynamique'
               JOIN price_hourly ph ON ph.series_code='spot_be' AND ph.ts=a.ts
               WHERE a.scenario='actual' AND a.flow_code=%s AND a.quantity>0 ORDER BY a.ts""", (RES,))
rows = cur.fetchall()
bad = [r for r in rows if abs(float(r[3]) - float(r[1])*(float(r[5])+0.13)) > 1e-6 or abs(float(r[4])-(float(r[5])+0.13))>1e-6]
check(f"coût dynamique = quantité x (spot + 0,13) sur {len(rows)} heures", rows and not bad, bad[:2])
r = row("SELECT count(*) FROM v_flow_cost_by_scenario a JOIN v_flow_cost_by_scenario d ON d.flow_id=a.flow_id AND d.ts=a.ts AND d.scenario='contrat_dynamique' WHERE a.scenario='actual' AND a.flow_code IN ('citerne_mazout>chaudiere:mazout','fournisseur_pse>premousseur:polystyrene') AND a.cost IS DISTINCT FROM d.cost")
check("mazout et polystyrène : coûts identiques dans les deux scénarios", r[0]==0, r)
r = row("SELECT count(*) FROM v_flow_cost_by_scenario a JOIN v_flow_cost_by_scenario d ON d.flow_id=a.flow_id AND d.ts=a.ts AND d.scenario='contrat_dynamique' WHERE a.scenario='actual' AND a.flow_code IN ('panneau_solaire>tableau_elec:elec','injection_pv') AND a.cost IS DISTINCT FROM d.cost")
check("solaire et injection : inchangés dans le scénario dynamique", r[0]==0, r)
cur.execute("SELECT scenario, round(sum(cost)::numeric,2) FROM v_site_bill_by_scenario WHERE ts >= %s AND ts < %s GROUP BY 1 ORDER BY 1", (loc(2026,10,5,0), loc(2026,10,12,0)))
bills = dict(cur.fetchall()); print("     facture semaine 5-11 oct :", bills)
b = row("SELECT round(sum(cost)::numeric,2) FROM v_site_bill WHERE ts >= %s AND ts < %s", loc(2026,10,5,0), loc(2026,10,12,0))[0]
check("v_site_bill = scénario actual", set(bills)=={'actual','contrat_dynamique'} and bills['actual']==b, (bills,b))
# F. prix manquant -> coût NULL pour le scénario, pas pour actual
t = loc(2026,10,6,10)
cur.execute("BEGIN"); cur.execute("DELETE FROM price_hourly WHERE series_code='spot_be' AND ts=%s", (t,))
d = row("SELECT cost FROM v_flow_cost_by_scenario WHERE scenario='contrat_dynamique' AND flow_code=%s AND ts=%s", RES, t)
a = row("SELECT cost FROM v_flow_cost_by_scenario WHERE scenario='actual' AND flow_code=%s AND ts=%s", RES, t)
cur.execute("ROLLBACK")
check("prix spot manquant : coût NULL (scénario) mais pas pour actual", d[0] is None and a[0] is not None, (d,a))
# G. silo
cur.execute("SELECT ts, level, capacity FROM v_storage_level WHERE entity_code='silo_pse' ORDER BY ts")
lv = cur.fetchall()
check("silo : niveau toujours entre 0 et la capacité", min(float(x[1]) for x in lv) >= 0 and max(float(x[1]) for x in lv) <= float(lv[0][2]), (min(float(x[1]) for x in lv), max(float(x[1]) for x in lv)))
cur.execute("""SELECT round(sum(CASE WHEN f.to_entity='silo_pse' THEN m.quantity ELSE -m.quantity END)::numeric,2)+3000
               FROM measurement m JOIN flow f USING(flow_id) WHERE 'silo_pse' IN (f.to_entity,f.from_entity)""")
tot = float(cur.fetchone()[0])
check("silo : dernier niveau = 3000 + cumul entrées - sorties", abs(float(lv[-1][1]) - tot) < 0.05, (lv[-1], tot))
cur.execute("SELECT min(level), max(level) FROM v_storage_level WHERE entity_code='silo_pse' AND ts>=%s AND ts<%s", (loc(2026,10,5,0), loc(2026,10,10,0)))
mn, mx = cur.fetchone(); print("     niveau silo 5-9 oct : min %.0f, max %.0f" % (mn, mx))
# les jours consécutifs sans trou : niveau à minuit local = 3000 (hors continuité) 
cur.execute("SELECT level FROM v_storage_level WHERE entity_code='silo_pse' AND ts=%s", (loc(2026,10,10,0)-dt.timedelta(hours=1),))
v = cur.fetchone()[0]; check("silo : revient à 3000 après un jour complet", abs(float(v)-3000) < 0.05, v)
# H. rendements
cur.execute("""SELECT entity_code, output_resource, round(avg(actual_ratio)::numeric,3), round(avg(ratio_vs_nominal)::numeric,3)
               FROM v_conversion_efficiency_daily WHERE input_quantity>0 GROUP BY 1,2 ORDER BY 1""")
for r in cur.fetchall(): print("     rendement", r)
cur.execute("SELECT entity_code, avg(ratio_vs_nominal) FROM v_conversion_efficiency_daily WHERE input_quantity>0 AND entity_code IN ('premousseur','formeuse') GROUP BY 1")
rr = dict(cur.fetchall())
check("rendements prémousseur/formeuse proches du nominal (<1)", 0.97 < float(rr['premousseur']) < 1.0 and 0.97 < float(rr['formeuse']) < 1.0, rr)
# I. graphe et dernier instant, stats
n = row("SELECT count(*) FROM v_flow_graph")[0]; check("v_flow_graph : 33 flux", n==33, n)
n = row("SELECT count(*) FROM v_flow_latest")[0]; check("v_flow_latest : 33 flux", n==33, n)
n = row("SELECT count(*) FROM v_flow_period_stats WHERE period='month'")[0]; check("v_flow_period_stats mensuel non vide", n>0, n)
n = row("SELECT count(*) FROM v_entity_input_cost WHERE entity_code='premousseur'")[0]; check("v_entity_input_cost couvre le prémousseur", n>0, n)
print(f"\n{ok} OK, {fail} échec(s)")

sys.exit(1 if fail else 0)
