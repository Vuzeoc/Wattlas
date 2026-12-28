"""1.1.5: batteriets egen ladekurve. BMS'en skruer ladestrømmen ned nær fuldt (målt hos udvikleren: ca. 120 A under 90 %, ca. 95 A ved 92–94 %,
45 A ved 94–96 %, 22 A ved 96–98 %); planen regnede med fuld ladeeffekt helt til 100 % og nåede ikke sit mål i den billige tid.
1.1.6: hele SOC-området (live 9/12: BMS'en tog kun 152 A ≈ 8,3 kW fra 33 %, og 1.1.5 lærte kun fra 85 % – planen regnede med 14 kW).

Wattlas lærer den største ladeeffekt pr. SOC-bånd af sine egne målinger under netladning – kun når der blev bedt om tydeligt mere, end batteriet
tog – og planen regner med den: EMHASS (0.20: `battery_charge_power_derating`) og den lette hjerne (samme felt). Ingen målinger = ingen kurve =
præcis som før. Reguleringens grænser er uændrede; kurven gør aldrig en grænse højere.
Rene funktioner (ingen HA-import ud over lageret) – tests/test_ladekurve.py."""
from __future__ import annotations

import math

from .mellemled_entitet import modsagt
from .strompris import Laeser, er_tal, tal

BAAND = (0, 10, 20, 30, 40, 50, 60, 70, 80, 85, 90, 95, 98)  # SOC-båndenes nedre kant (%): finere i toppen, hvor BMS'en skruer ned
N = 40                    # de nyeste målinger pr. bånd
# færre = båndet bruges ikke. 10: en forsinket aflæsning (Solarman læser indstillingerne hvert 300. s – HA kan vise en gammel ladestrøm så længe)
# giver højst 8 falske målinger i ét forløb efter STABIL_S (1.1.10; før 6). Flere forløb: Wattlas' egen ordre modsiger visningen (maaling)
MIN_N = 10
LADER_W = 150             # batteriet lader overhovedet (som reguleringen). Under: inverteren er (næsten altid) slet ikke i gang (1.1.10)
ALDER_S = 14 * 86400      # ældre målinger glemmes: planen beder så kun om kurven, og "bad om mere" sker ikke igen – uden glemsel kunne den aldrig stige
GULV_W = 500              # aldrig lavere: ellers kan planen ikke nå sit højeste niveau (stormen, slut-niveauet), og hver plan fejlede
STABIL_S = 90             # netladningen og ladestrømmen uændret så længe (Wattlas skruer op med 10 A pr. 30 s – ellers målinger midt i optrapningen)
NOEGLE = "wattlas_ladekurve"  # i Wattlas' eget lager (indstilling.LAGER): ryddes sammen med indstillingerne ved fjernelse
# EMHASS 0.20: [[SOC, brøk], …]. Målt i VM'en 8/12: et trin, der starter ved SOC ≥ rækkens, lader højst brøk × battery_charge_power_max ind i
# batteriet (planens effekt på nettets side er så brøk × ladeeffekt / virkningsgrad)
FELT = "battery_charge_power_derating"
EFF = 0.95


def maaling(L: Laeser) -> tuple[int, float] | None:
    """(bånd, målt ladeeffekt W) – når netladningen har stået stille i STABIL_S, og batteriet tog tydeligt mindre, end
    Wattlas bad om (under 85 % af det og mindst 15 A mindre: inverterens eget tab er ca. 5 %). Ellers None."""
    sw, a = L._s("switch.wattlas_netladning"), L._s("number.wattlas_netladestroem")
    if sw is None or a is None or sw.state != "on" or not er_tal(a.state):
        return None
    from . import ladestroem
    if ladestroem.husket(L.hass) is not None:  # 1.1.17: ladestrømmen er (eller var lige) sænket af Wattlas – det er ikke batteriets grænse
        return None
    # (1.1.10: HA viser en ældre læsning – inverteren fik en anden ordre. 1 A: to invertere i parallel får halvdelen hver, rundet ned)
    if modsagt(L.hass, sw.entity_id, "on") or all(modsagt(L.hass, a.entity_id, float(a.state) + x) for x in (0, 1)):
        return None
    nu = L.nu()
    if (nu - sw.last_changed).total_seconds() < STABIL_S or (nu - a.last_changed).total_seconds() < STABIL_S:
        return None
    soc, vb, b = (L.st(e) for e in ("sensor.emhass_m_battery_soc", "sensor.emhass_m_battery_voltage", "sensor.emhass_m_battery_output_w_power"))
    if not (er_tal(soc) and er_tal(vb) and er_tal(b) and 45 <= float(vb) <= 58 and BAAND[0] <= float(soc) <= 100):
        return None
    # (review: ved programmets mål (planens mål i hele 5 %, reguler._kap) stopper inverteren selv – netladningen står op til 30 s endnu, og
    # 0 W lignede en BMS-grænse. Kun under målet – 1 %, SOC-målingen er i hele procent)
    if not float(soc) < math.ceil(tal(L.st("number.emhass_plan_soc"), 0) / 5) * 5 - 1:
        return None
    bedt, taget = float(a.state) * float(vb), -float(b)  # (batteriet: + = afladning)
    # (1.1.10, live 13/12: HA viste netladningen "til" i 5 min, mens inverteren stod på "fra" – 0 W blev lært som batteriets grænse)
    if taget < LADER_W or bedt < 1500 or not taget < 0.85 * bedt or bedt - taget < 15 * float(vb):
        return None
    return max(x for x in BAAND if float(soc) >= x), taget


def _data(hass) -> dict:
    from .indstilling import LAGER
    lager = hass.data.get(LAGER)
    d = lager[1].get(NOEGLE) if lager is not None else None
    return d if isinstance(d, dict) else {}


def laer(hass, L: Laeser) -> None:
    """Fra reguleringen (hvert 30. s): en ny måling gemmes i lageret (højst N pr. bånd, ældre end ALDER_S glemmes)."""
    from .indstilling import LAGER, _skriv_snart
    if (lager := hass.data.get(LAGER)) is None or (m := maaling(L)) is None:
        return
    nu, d = L.nu().timestamp(), _data(hass)
    gl = [x for x in d.get(str(m[0])) or [] if isinstance(x, list) and len(x) == 2 and er_tal(x[0]) and er_tal(x[1]) and nu - float(x[0]) < ALDER_S]
    lager[1][NOEGLE] = {**d, str(m[0]): gl[-(N - 1):] + [[int(nu), round(m[1])]]}
    _skriv_snart(hass, lager)


def kurve(hass, nu: float) -> dict[int, float]:
    """{bånd: største ladeeffekt (W, batterisiden)} – 90-percentilen af båndets målinger, tvunget faldende opad, mindst GULV_W. Et bånd uden nok
    målinger arver båndet under sig (grænsen falder kun opad); under det laveste lærte bånd: ingen grænse. Tom = ingen kurve.
    1.1.10: et bånd regnes mindst så højt som det højeste bånd over det – et for lavt tal trak før alle båndene over sig ned og holdt sig selv i
    live (planen bad ikke om mere). Prisen: tager batteriet virkelig mindre lavt nede (fx koldt), regner planen dér som uden kurve."""
    d, maalt, hoejest, ud, forrige = _data(hass), {}, 0.0, {}, math.inf
    for b in reversed(BAAND):
        v = sorted(float(x[1]) for x in d.get(str(b)) or []
                   if isinstance(x, list) and len(x) == 2 and er_tal(x[0]) and er_tal(x[1]) and nu - float(x[0]) < ALDER_S
                   and float(x[1]) >= LADER_W)  # (også de gemte fra før 1.1.10)
        if len(v) >= MIN_N:
            maalt[b] = hoejest = max(hoejest, GULV_W, v[min(len(v) - 1, int(0.9 * len(v)))])
    for b in BAAND:
        forrige = maalt.get(b, forrige)
        if forrige < math.inf:
            ud[b] = forrige
    return ud


def _effekt(k: dict, soc: float) -> float:
    return min((w for b, w in k.items() if soc >= b), default=math.inf)


def tabel(k: dict, cl_w: float, kap_wh: float, h: float = 0.5) -> list[list[float]]:
    """EMHASS' tabel: [[SOC, brøk], …]. EMHASS (og den lette hjerne) bruger SOC ved trinnets START – med 17 kW på 30 kWh flytter én halv time
    27 %, så kurvens kanter springes over. Derfor er brøken den gennemsnitlige effekt ind i batteriet, det kan tage i et helt trin fra den SOC (til
    trinnet slutter eller batteriet er fuldt) – regnet langs kurven – delt med ladeeffekten (FELT). Hver 2. %: en start mellem to rækker bruger den
    nederste (lidt for hurtig = som før). Kun rækker, hvor kurven begrænser: under den er planen uændret."""
    if not k or not cl_w > 0 or not kap_wh > 0:
        return []
    # shortcut: regnet med fuld kraft under båndkanten; reguleringen beder om planens gennemsnit hele halvtimen, så et trin fra fx 82 % når lidt
    # mindre (skønnet 3,4 i stedet for 4,0 kWh). Næste plan (5 min) retter det – opgrader, hvis planen live stadig ikke når målet
    rader = []
    for s in range(2, 100, 2):  # (fra 2 %: en række ved SOC 0 gør tabellen ugyldig – lethjerne._brok)
        soc, t, e = float(s), h, 0.0
        while t > 1e-9 and soc < 100 - 1e-9:
            p = min(cl_w * EFF, _effekt(k, soc))  # W ind i batteriet
            kant = min([b for b in k if b > soc + 1e-9] + [100])
            dt = min(t, (kant - soc) / 100 * kap_wh / p)
            e, soc, t = e + p * dt, soc + p * dt / kap_wh * 100, t - dt
        f = e / (cl_w * (h - t)) if h - t > 0 else EFF  # (fuld kraft = EFF: ladeeffekten er på nettets side)
        if f < EFF * 0.995:
            rader.append([s / 100, round(max(0.01, f), 3)])
    return rader


def felt(L: Laeser, cl_w: float) -> dict:
    """Til bestillingen: {FELT: tabellen} – eller {} uden kurve (så er bestillingen byte for byte som før). cl_w: planens ladegrænse."""
    t = tabel(kurve(L.hass, L.nu().timestamp()), cl_w, tal(L.st("number.wattlas_batteri_kwh"), 0) * 1000)
    return {FELT: t} if t else {}


def minutter(k: dict, soc: float, kap_kwh: float, netlad_w: float) -> float:
    """"Fuld kl." og fuldladningens start: minutter fra soc til 100 % med netladeeffekten (AC), langs kurven i toppen."""
    ud, s = 0.0, max(0.0, soc)
    while s < 100 - 1e-9:
        kant = min([b for b in k if b > s + 1e-9] + [100])
        p_kw = min(max(netlad_w / 1000, 1), _effekt(k, s) / EFF / 1000)
        ud += (kant - s) * kap_kwh / 100 / EFF / p_kw * 60
        s = kant
    return ud
