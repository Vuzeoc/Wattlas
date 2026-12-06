# 1.1.0: "Må sælge fra batteriet" i hvad-hvis – kun beregningen. Hvad-hvis-bestillingen (begge hjerner: EMHASS og den lette) får
# set_nodischarge_to_grid: False; den rigtige plan kun med indstillingen (1.1.0, test_batterisalg_deye). Den lette hjerne sælger fra
# batteriet, når det betaler sig, og kun når det er tilladt. Kør: python tests/test_batterisalg.py
import importlib.util, pathlib, sys, types

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from custom_components.wattlas import bestilling as BE  # noqa: E402
from custom_components.wattlas.strompris import Laeser  # noqa: E402

_s = importlib.util.spec_from_file_location("lethjerne_bs", REPO / "custom_components/wattlas/lethjerne.py")
LH = importlib.util.module_from_spec(_s); _s.loader.exec_module(LH)


class Tilstande:
    def __init__(self, d):
        self.d = {e: types.SimpleNamespace(state=str(v), attributes={}) for e, v in d.items()}

    def get(self, e):
        return self.d.get(e)


L = Laeser(types.SimpleNamespace(states=Tilstande({"number.wattlas_batteri_kwh": 10, "number.wattlas_maks_netimport_w": 11000})))
HH = {"reserve": 15, "slut_soc": 30, "max_net_kw": 11, "slid": 0.25, "forbruger": False, "batteri_kwh": 10}

# hvad-hvis-bestillingen: feltet kun, når valget er slået til (som tjenesten sender det: bool eller tekst fra skabelonen)
for v in (True, "True", "true", "on"):
    assert BE.hh_ekstra(L, {**HH, "batterisalg": v}, 50, 100).get("set_nodischarge_to_grid") is False, v
for v in (False, "False", None, "off", "x"):
    assert "set_nodischarge_to_grid" not in BE.hh_ekstra(L, {**HH, "batterisalg": v}, 50, 100), v
assert "set_nodischarge_to_grid" not in BE.hh_ekstra(L, HH, 50, 100), "uden valget: som før"
assert BE.hh_ekstra(L, None, 50, 100) == {}, "den rigtige plan: ingen hvad-hvis-felter (basis beholder set_nodischarge_to_grid: True)"
src = (REPO / "custom_components/wattlas/bestilling.py").read_text(encoding="utf-8")
assert src.count('"set_nodischarge_to_grid": not tilladt(L)') == 1 and src.count('"set_nodischarge_to_grid"') == 2,     "den rigtige plan sælger kun fra batteriet med indstillingen og en kanal, der kan (1.1.0 – test_batterisalg_deye)"
print("Hvad-hvis: salg fra batteriet kun i beregningen, den rigtige plan uændret: OK")

# den lette hjerne: stort, fuldt batteri, lille forbrug og en høj salgspris om aftenen
N = 48


def bestil(**k):
    d = dict(prediction_horizon=N, optimization_time_step=30, load_forecast_method="list", pv_power_forecast=[0] * N, load_power_forecast=[500] * N,
             load_cost_forecast=[3.0] * N, prod_price_forecast=[0.5] * 34 + [6.0] * 6 + [0.5] * 8, soc_init=1.0, battery_minimum_state_of_charge=0.2,
             battery_maximum_state_of_charge=1.0, soc_final=0.3, battery_nominal_energy_capacity=60000, battery_charge_power_max=5000,
             battery_discharge_power_max=5000, maximum_power_from_grid=11000, maximum_power_to_grid=9000, set_use_battery=True,
             set_nodischarge_to_grid=True, battery_charge_efficiency=0.95, battery_discharge_efficiency=0.95, weight_battery_discharge=0.08,
             number_of_deferrable_loads=0)
    d.update(k)
    return d


laast, fri = LH.optimer(bestil(), 0), LH.optimer(bestil(set_nodischarge_to_grid=False), 0)
ud = lambda p: sum(max(0, -g) for g in p["p_grid"]) / 2000  # noqa: E731  (kWh solgt)
assert ud(laast) < 0.01, ("låst: intet salg fra batteriet", ud(laast))
assert ud(fri) > 5, ("tilladt og det betaler sig: batteriet sælger i de dyre timer", ud(fri))
assert all(-9000 - 1 <= g for g in fri["p_grid"]), "eksportloftet holdes"
assert all(g >= -1 or i in range(34, 40) for i, g in enumerate(fri["p_grid"])), ("kun bevidst salg i de dyre timer – ikke gitterets rest", fri["p_grid"])
assert fri["total"] > laast["total"] + 1, ("salget skal gøre planen billigere (total = værdien, der maksimeres)", fri["total"], laast["total"])
# betaler det sig ikke (salgsprisen under det, strømmen er værd i huset efter tab og slid), sælger den ikke, selv om det er tilladt
billig = LH.optimer(bestil(set_nodischarge_to_grid=False, prod_price_forecast=[0.5] * N, soc_init=0.5), 0)
assert ud(billig) < 0.01, ("lav salgspris: intet salg", ud(billig))
# strøm tilbage ved planens slut er værd mindst den billigste købspris efter tab (3,00 × 0,95 = 2,85): et fuldt batteri sælges ikke til 2,00 kr.
# (før: værdiløs → solgt ned til slut-niveauet til enhver positiv pris), men gerne til 6,00 kr.
fuld = LH.optimer(bestil(set_nodischarge_to_grid=False, prod_price_forecast=[2.0] * N), 0)
assert ud(fuld) < 0.01, ("salgspris under strømmens værdi i morgen: intet salg", ud(fuld))
# Fable-review 4/12:
# 1) rigtigt salg under ét gittertrin (stort batteri, lille inverter) må ikke klippes væk som "gitterets rest"
#    (1,3 kW: 387 Wh ud over huset pr. halvtime er under gittertrinnet på 750 Wh – og 735 W på nettet, over styringens mindste salg)
lille = LH.optimer(bestil(set_nodischarge_to_grid=False, battery_discharge_power_max=1300, battery_charge_power_max=1300), 0)
assert ud(lille) > 0.5, ("1,3 kW-inverter: salget i de dyre timer er stadig med", ud(lille))
# audit 5/12 B6: et salg under styringens mindste (batterisalg.MIN_W, 600 W) planlægges ikke – det sker aldrig (1 kW: ca. 450 W ud)
from custom_components.wattlas import batterisalg as BS  # noqa: E402
assert LH.SALG_MIN_W == BS.MIN_W, "den lette hjerne og styringen har samme mindste salg"
mini = LH.optimer(bestil(set_nodischarge_to_grid=False, battery_discharge_power_max=1000, battery_charge_power_max=1000), 0)
assert ud(mini) < 0.01, ("B6: salg under 600 W klippes som gitterets rest", ud(mini), mini["p_grid"])
# audit 6/12 fund 14: … også når det er batteriets mindste SOC, der klipper et større salg ned under de 600 W (500 Wh over minimum i den dyre
# time: 950 W ud af batteriet, 450 W til nettet – før stod det i planen). Er der nok til 600 W (650 Wh over minimum: 735 W), sælges der stadig
klip = lambda wh: LH.optimer(bestil(set_nodischarge_to_grid=False, soc_init=0.2 + wh / 60000, soc_final=0.2, battery_charge_power_max=0), 0)  # noqa: E731
for wh in (400, 500, 570):
    assert ud(klip(wh)) < 0.01, ("et salg, SOC-bunden klipper under 600 W, planlægges ikke", wh, [g for g in klip(wh)["p_grid"] if g < -1])
    assert min(klip(wh)["soc"]) >= 20 - 0.01 and klip(wh)["p_batt"][34] > 400, ("batteriet dækker stadig huset ned til minimum", wh)
assert ud(klip(650)) > 0.3 and min(klip(650)["p_grid"]) < -600, ("nok til 600 W: salget er med", ud(klip(650)), min(klip(650)["p_grid"]))
# 2) slutværdien er efter slid: planen hamstrer ikke batteriet (køber ikke mere end den låste plan, når salg ikke betaler sig)
ind = lambda p: sum(max(0, g) for g in p["p_grid"]) / 2000  # noqa: E731
kw = dict(prod_price_forecast=[0.5] * N, weight_battery_discharge=0.25)
h_l, h_f = LH.optimer(bestil(**kw), 0), LH.optimer(bestil(set_nodischarge_to_grid=False, **kw), 0)
assert ind(h_f) <= ind(h_l) + 0.6 and ud(h_f) < 0.01, ("ingen hamstring: køb som den låste plan", ind(h_f), ind(h_l))
# 3) eksportloftet og negative salgspriser gælder også batteriets salg (før: strømmen "forsvandt" i beregningen)
lo = LH.optimer(bestil(set_nodischarge_to_grid=False, maximum_power_to_grid=1000), 0)
assert all(g >= -1000 - 1 for g in lo["p_grid"]) and ud(lo) > 0.5, ("loftet holdes, salget sker stadig", lo["p_grid"])
neg = LH.optimer(bestil(set_nodischarge_to_grid=False, prod_price_forecast=[-0.2] * 34 + [6.0] * 6 + [-0.2] * 8), 0)
assert all(g >= -1 for i, g in enumerate(neg["p_grid"]) if neg["salg"][i] < 0), ("ingen salg til negativ pris", neg["p_grid"])
for p_ in (lo, neg, lille):  # energien stemmer: batteriets afladning = husets behov + salget (intet forsvinder)
    for i in range(N):
        assert abs(p_["p_load"][i] - p_["p_pv"][i] - p_["p_batt"][i] - p_["p_grid"][i]) < 2, (i, p_["p_load"][i], p_["p_batt"][i], p_["p_grid"][i])
# 3b) dyrt køb, billigt salg uden for spidsen: gitterets rest i et trin, der dækker huset, må ikke sælges til 0,50 (kun spidsen til 12 kr.)
rest_s = LH.optimer(bestil(set_nodischarge_to_grid=False, load_cost_forecast=[9.0] * N, prod_price_forecast=[0.5] * 34 + [12.0] * 6 + [0.5] * 8,
                           soc_init=0.5), 0)
assert all(g >= -1 or i in range(34, 40) for i, g in enumerate(rest_s["p_grid"])) and ud(rest_s) > 5, ("kun salg i spidsen", rest_s["p_grid"])
# 3c) negativ købspris (strømmens værdi ved slut = 0) og negativ salgspris: batteriet tømmes ikke ud i nettet for at gøre plads
neg2 = LH.optimer(bestil(set_nodischarge_to_grid=False, load_cost_forecast=[3.0] * 40 + [-0.1] * 8, prod_price_forecast=[-0.2] * N), 0)
assert ud(neg2) < 0.01 and all(abs(neg2["p_load"][i] - neg2["p_pv"][i] - neg2["p_batt"][i] - neg2["p_grid"][i]) < 2 for i in range(N)),     ("intet salg til negativ pris, ingen forsvundet strøm", neg2["p_batt"], neg2["p_grid"])
# 4) med salg tilladt er planen aldrig dårligere end den låste (med samme værdi af strømmen ved slut) – tilfældige bestillinger
import random  # noqa: E402
rnd = random.Random(4)
for _ in range(150):
    sol = rnd.random() < 0.5
    k = dict(load_cost_forecast=[round(rnd.uniform(1, 9), 2) for _ in range(N)], pv_power_forecast=[rnd.choice((0, 0, 1500, 4000)) if sol else 0 for _ in range(N)], prod_price_forecast=[round(rnd.uniform(-0.5, 7), 2) for _ in range(N)],
             load_power_forecast=[rnd.choice((300, 800, 2500)) for _ in range(N)], soc_init=rnd.choice((0.3, 0.6, 1.0)),
             battery_nominal_energy_capacity=rnd.choice((10000, 30000, 80000)), battery_discharge_power_max=rnd.choice((1000, 3000, 5000)),
             weight_battery_discharge=rnd.choice((0.0, 0.08, 0.25)))
    try:
        a_, b_ = LH.optimer(bestil(**k), 0), LH.optimer(bestil(set_nodischarge_to_grid=False, **k), 0)
    except LH.PlanFejl:
        continue
    rv = max(0.0, min(k["load_cost_forecast"]) - k["weight_battery_discharge"]) * 0.95 / 1000 * k["battery_nominal_energy_capacity"] / 100
    assert b_["total"] + b_["soc"][-1] * rv >= a_["total"] + a_["soc"][-1] * rv - 0.01, ("salg tilladt må aldrig gøre planen dårligere", k)
    # uden sol (ingen grund til at gøre plads): batteriet sælger kun, når salgsprisen efter slid er mindst strømmens værdi senere
    # (ellers er det gitterets rest – klipningen). Med sol må det sælge billigt for at gøre plads til sol, der ellers skæres fra
    gulv = max(0.0, min(k["load_cost_forecast"]) - k["weight_battery_discharge"])
    for i in range(N):
        if not sol and b_["p_batt"][i] > 1 and b_["p_grid"][i] < -1:
            assert k["prod_price_forecast"][i] - k["weight_battery_discharge"] >= gulv - 1e-6, ("salg med tab", i, k["prod_price_forecast"][i], gulv)
print("Fable-review 4/12: lille inverter, ingen hamstring, eksportloft, negative priser, energibalance, aldrig dårligere: OK")
print(f"Den lette hjerne: sælger fra batteriet kun når tilladt og det betaler sig ({ud(fri):.1f} kWh, {fri["total"] - laast["total"]:.0f} kr. bedre): OK")
