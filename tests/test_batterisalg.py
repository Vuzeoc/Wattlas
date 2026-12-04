# 1.1.0: "Må sælge fra batteriet" i hvad-hvis – kun beregningen. Hvad-hvis-bestillingen (begge hjerner: EMHASS og den lette) får
# set_nodischarge_to_grid: False; den rigtige plan beholder True, og styringen sælger ikke fra batteriet. Den lette hjerne sælger fra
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
assert src.count('"set_nodischarge_to_grid": True') == 1, "den rigtige plans bestilling sælger aldrig fra batteriet"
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
print(f"Den lette hjerne: sælger fra batteriet kun når tilladt og det betaler sig ({ud(fri):.1f} kWh, {fri["total"] - laast["total"]:.0f} kr. bedre): OK")
