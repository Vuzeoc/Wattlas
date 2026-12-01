# Batteriets gulv følger brugerens reserve (ned til 5 %), ikke et fast 15 % (fund fra PR #4 "mindste niveau"): advarslen
# "under reserven", "kWh over reserven" og økonomiens batteripuljer. Ukendt reserve = 15 som før (tvillingerne mod 0.9.0 dækker det).
import pathlib, sys, types
from datetime import timedelta

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from homeassistant.util import dt as dt_util  # noqa: E402
from custom_components.wattlas import beskeder as BS, okonomi as OK, overblik as OV  # noqa: E402
from custom_components.wattlas.strompris import Laeser  # noqa: E402


class Tilstande:
    def __init__(self, d):
        self.d = {e: types.SimpleNamespace(state=str(v[0] if isinstance(v, tuple) else v), attributes=v[1] if isinstance(v, tuple) else {})
                  for e, v in d.items()}

    def get(self, e):
        return self.d.get(e)


def L(d, forrige=None):
    return Laeser(types.SimpleNamespace(states=Tilstande(d)), forrige)


R = "number.wattlas_reserve"
# advarslen: 1 % under reserven
for reserve, soc, forventet in ((5, 10, False), (5, 3.5, True), (15, 13, True), (15, 14.5, False), ("unknown", 13, True), ("unknown", 14, False),
                                (2, 3.9, True), (30, 28.5, True), (30, 29.5, False)):
    v, a, ok = BS.lav_soc(L({BS.STYRING: "on", BS.SOC: soc, R: reserve}))
    assert ok and v == forventet, (reserve, soc, v)
assert BS.lav_soc(L({BS.STYRING: "on", BS.SOC: 10, R: 5}))[1]["forklaring"].startswith("Batteriet er under 4 %, selv om styringens reserve er 5 %")
assert BS.lav_soc(L({BS.STYRING: "off", BS.SOC: 1, R: 5}))[0] is False
assert R in next(b for b in BS.SENSORER if b.noegle == "emhass_ui_lav_soc").kilder, "advarslen skal regne igen, når reserven ændres"

# kWh over reserven
for reserve, forventet in ((5, 4.5), (15, 3.5), ("unknown", 3.5), (2, 4.5), (40, 1.0)):
    assert OV.energi_over_reserve(L({"sensor.emhass_m_battery_soc": 50, "number.wattlas_batteri_kwh": 10, R: reserve}))[0] == forventet, reserve
assert R in next(b for b in OV.SENSORER if b.noegle == "emhass_ui_energi_til_raadighed").kilder

# økonomiens batteripuljer: gulvet = reserven; skifter den, kommer båndet med (sænket) eller tages forholdsmæssigt ud (hævet)
nu = dt_util.now()
GRUND = {**{e: 0 for e in OK._MAAL}, "sensor.emhass_m_battery_soc": 50, "binary_sensor.emhass_ui_netdata_ok": "on",
         "sensor.wattlas_spotpris": (1, {"raw_today": [{"hour": (nu - timedelta(minutes=5)).isoformat(), "price": 1.0}]}),
         **{e: 0 for e in OK._TARIF.values()}, "number.wattlas_batteri_kwh": 10}


def pulje(reserve, gammel=None):
    forrige = None if gammel is None else {"regnskab": {"t": nu.timestamp() - 30, "valid": True, "reserve_soc": gammel, "grid_kwh": 2.0, "grid_cost": 4.0,
                                                          "other_kwh": 1.5, "sample": {"l": 0, "g": 0, "pv": 0, "b": 0, "buy": 1, "sell": 1},
                                                          "day": nu.strftime("%Y-%m-%d"), "day_start": nu.timestamp() - 3600}}
    g = OK.regnskab(L({**GRUND, R: reserve}, forrige))[1]["regnskab"]
    return round(g["grid_kwh"], 4), round(g["grid_cost"], 4), round(g["other_kwh"], 4), g["reserve_soc"]


assert pulje(5) == (0.0, 0.0, 4.5, 5), pulje(5)                      # ny: batteriets indhold over reserven
assert pulje("unknown") == (0.0, 0.0, 3.5, 15), pulje("unknown")     # ukendt reserve = 15 som før
assert pulje(15, 15) == (2.0, 4.0, 1.5, 15)                          # uændret reserve: puljerne røres ikke (almindelig drift)
assert pulje(5, 15) == (2.0, 4.0, 2.5, 5), pulje(5, 15)              # sænket 15 → 5: båndet 5–15 % (1 kWh) kommer med som sol/ukendt
assert pulje(25, 15) == (1.4286, 2.8571, 1.0714, 25), pulje(25, 15)  # hævet 15 → 25: 1 kWh tages ud forholdsmæssigt (3,5 → 2,5)
assert pulje("unknown", 5) == (2.0, 4.0, 1.5, 5)                     # reserven kan ikke læses: det sidst brugte gulv gælder


def datahul(reserve):  # > 90 s siden sidst: puljerne følger batteriets indhold over gulvet
    forrige = {"regnskab": {"t": nu.timestamp() - 600, "valid": True, "reserve_soc": 15, "grid_kwh": 2.0, "grid_cost": 4.0, "other_kwh": 1.5}}
    g = OK.regnskab(L({**GRUND, R: reserve}, forrige))[1]["regnskab"]
    return round(g["grid_kwh"], 4), round(g["other_kwh"], 4)


assert datahul(5) == (2.0, 2.5), datahul(5)    # 4,5 kWh over 5 %: 1 kWh mere som sol/ukendt
assert datahul(15) == (2.0, 1.5), datahul(15)  # 3,5 kWh over 15 % = puljerne
# allerførste kørsel med dårlige målinger: puljen starter med indholdet over reserven
g = OK.regnskab(L({**GRUND, "binary_sensor.emhass_ui_netdata_ok": "off", R: 5}))[1]["regnskab"]
assert (g["valid"], round(g["other_kwh"], 4)) == (False, 4.5), g
print("Batteriets gulv følger reserven (advarsel, kWh over reserven, økonomiens puljer): OK")
