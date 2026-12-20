"""Finder elbil-ladere i Home Assistant og gætter deres roller, så brugeren kun skal vælge sin lader – og prøver dem af med målt effekt."""
from __future__ import annotations

import asyncio
import re

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from . import indstilling
from .lader import BIL_W, Styring, _tal, kun_strom

# platform → navn. Kun ladere, der kan mere end at blive læst
MAERKER = {"easee": "Easee", "zaptec": "Zaptec", "goecharger_api2": "go-e", "wallbox": "Wallbox", "ocpp": "OCPP", "garo_wallbox": "Garo", "chargeamps": "Charge Amps",
           "abb_terra_ac": "ABB", "nexblue": "NexBlue", "nexblue_hass": "NexBlue", "ohme": "Ohme", "openevse": "OpenEVSE", "peblar": "Peblar", "alfen_wallbox": "Alfen",
           "v2c": "V2C", "webasto_next_modbus": "Webasto", "mennekes_amtron": "Mennekes"}
SKY = {"easee", "zaptec", "wallbox", "chargeamps", "nexblue", "nexblue_hass", "ohme"}  # skrives sjældent op, men altid straks ned
# (til, fra) i en valgliste
VALG = [("2", "1"), ("max_charge", "paused"), ("active", "disabled"), ("ALWAYS_ON", "ALWAYS_OFF"), ("always_on", "always_off")]
ORD = {
    "effekt": (r"total_charge_power\b|charging_power|charge_power|power_total|total_power|active_power|power", r"phase|fase|_l[123]\b|(?<!active_)import|export|equali[sz]er|offered|reactive|factor|max|min|session"),
    "strom": (r"dynamic|charger_max_current|max_charging_current|charge_current_limit|charging_current|current_limit|hems_current|charge_rate|max_current|intensity|\bamp\b|_amp\b|current",
              r"min_current|phase|fase|fallback|fuse|sikring|default|solar|available_current|circuit|offline|installation|session|maximum_current"),
    "kontakt": (r"charger_operation_mode|charge_control|start_charging|pause_charging|paused|charging|charge|enable|lad", r"lock|light|led|schedul|access|smart|solar|guest|availab|authori|reboot|random|phase|dynamic"),
    "valg": (r"frc|charge_mode|override_state|mode|sensor|force", r"phase|led|language|logic"),
    "start": (r"start_charg|start_session|resume_charg|resume|start", r"restart|reboot|authori"),
    "stop": (r"stop_charg|stop_session|pause|stop", r"deauthori|final_reset"),
    "status": (r"charger_operation_mode|car_status|session_state|status_socket|status_description|status_connector|easee_status|charging_state|status|state|\bcar\b|_car\b", r"firmware|wifi|network|connect(ion|ivity)|cloud|update|error|led|heartbeat"),
}
BIL = re.compile(r"charg|lad|connect|tilslut|prepar|suspend|finish|(?<!un)avail|unplug|plug|idle|pause|not_connected|ready|wait|^[abc1-5]$", re.I)


def _noegle(e) -> str:
    return " ".join(str(x) for x in (e.entity_id, e.unique_id, e.translation_key, e.original_name) if x).lower().replace(" ", "_")


def _bedst(kandidater: list, rolle: str):
    ja, nej = (re.compile(x) for x in ORD[rolle])
    ord_ = ORD[rolle][0].split("|")
    rest = [(min(i for i, o in enumerate(ord_) if re.search(o, n)), e.entity_id) for e in kandidater if ja.search(n := _noegle(e)) and not nej.search(n)]
    return min(rest)[1] if rest else None


def gaet(hass: HomeAssistant, entiteter: list) -> dict:
    """Roller for én lader ud fra dens entiteter. Det, der ikke kan ses, gættes ikke."""
    st = {e.entity_id: s for e in entiteter if not e.disabled and (s := hass.states.get(e.entity_id)) is not None}
    levende = [e for e in entiteter if e.entity_id in st]
    enhed = lambda e: st[e.entity_id].attributes.get("unit_of_measurement")  # noqa: E731
    dom = lambda d: [e for e in levende if e.domain == d]  # noqa: E731
    platform = levende[0].platform if levende else ""
    d = {"slags": "entiteter", "maerke": MAERKER.get(platform, ""), "langsom": platform in SKY,
         "effekt": _bedst([e for e in dom("sensor") if enhed(e) in ("W", "kW")], "effekt"),
         "strom": _bedst([e for e in dom("number") if enhed(e) == "A"], "strom"),
         "status": _bedst([e for e in dom("sensor") if enhed(e) is None and BIL.search(st[e.entity_id].state)], "status"),
         "til_fra": _bedst(dom("switch"), "kontakt")}
    if d["status"] is None:
        stik = [e for e in dom("binary_sensor") if st[e.entity_id].attributes.get("device_class") == "plug" or re.search(r"(car|vehicle|cable|plug)\w*connected|connected$", _noegle(e))]
        d["status"] = stik[0].entity_id if stik else None
    if d["til_fra"]:
        d["omvendt"] = "pause" in _noegle(next(e for e in levende if e.entity_id == d["til_fra"])) and platform != "wallbox"  # Wallbox: til = lader
    else:
        for e in dom("select"):
            muligt = st[e.entity_id].attributes.get("options") or []
            par = next(((t, f) for t, f in VALG if t in muligt and f in muligt), None)
            if par and _bedst([e], "valg"):
                d.update(til_fra=e.entity_id, til_valg=par[0], fra_valg=par[1])
                break
        else:
            d.update(start=_bedst(dom("button"), "start"), stop=_bedst(dom("button"), "stop"))
    if platform == "easee":
        d.update(slags="easee", enhed=levende[0].device_id, strom=None, til_fra=None, start=None, stop=None)
    elif platform == "ocpp":
        tx = next((e.entity_id for e in dom("sensor") if "transaction_id" in _noegle(e)), None)
        dev = next((i[1] for i in getattr(dr.async_get(hass).async_get(levende[0].device_id), "identifiers", ()) if i[0] == "ocpp"), None)
        d.update(slags="ocpp" if tx and dev else "entiteter", transaktion=tx, devid=dev, strom=None)
    return {k: v for k, v in d.items() if v not in (None, "")}


def kan(hass: HomeAssistant, d: dict) -> tuple[bool, bool]:
    """(kan startes og stoppes, kan styres i strøm). Et strøm-tal alene kan kun stoppe laderen, hvis det kan sættes til 0 A."""
    til = bool(d.get("til_fra") or (d.get("start") and d.get("stop")) or d.get("slags") in ("easee", "ocpp"))
    s = hass.states.get(d.get("strom") or "")
    try:
        nul = s is not None and float(s.attributes.get("min", 1)) <= 0
    except (TypeError, ValueError):
        nul = False
    return til or nul, bool(d.get("strom") or d.get("slags") in ("easee", "ocpp"))


def fundne(hass: HomeAssistant) -> dict[str, tuple[str, dict]]:
    """enhed → (navn, roller) for de kendte ladere, der kan styres."""
    pr_enhed: dict[str, list] = {}
    for e in er.async_get(hass).entities.values():
        if e.platform in MAERKER and e.device_id:
            pr_enhed.setdefault(e.device_id, []).append(e)
    ud = {}
    for enhed, liste in pr_enhed.items():
        d = gaet(hass, liste)
        if d.get("effekt") and kan(hass, d)[0]:
            enh = dr.async_get(hass).async_get(enhed)
            ud[enhed] = (f"{d['maerke']} – {(enh and (enh.name_by_user or enh.name)) or enhed}", d)
    return ud


def fra_enhed(hass: HomeAssistant, enhed: str) -> dict:
    return gaet(hass, er.async_entries_for_device(er.async_get(hass), enhed))


def bil_fra(hass: HomeAssistant, soc: str) -> dict:
    """Ud fra bilens batteri-sensor findes stikket, rækkevidden og bilens placering på samme enhed."""
    reg = er.async_get(hass)
    e = reg.async_get(soc)
    andre = er.async_entries_for_device(reg, e.device_id) if e and e.device_id else []
    st = lambda x: hass.states.get(x.entity_id)  # noqa: E731
    stik = [x for x in andre if x.domain == "binary_sensor" and st(x) is not None and not re.search(r"lock|door|window|charging$", _noegle(x))
            and (st(x).attributes.get("device_class") == "plug" or re.search(r"plug|cable|charger_connected|stik", _noegle(x)))]
    km = [x for x in andre if x.domain == "sensor" and st(x) is not None and st(x).attributes.get("unit_of_measurement") in ("km", "mi")
          and re.search(r"range|r.kkevidde|remaining_distance", _noegle(x))]
    # en plug-in-hybrid har flere: helst den på strøm alene, og ikke et skøn under ladning eller strøm og benzin lagt sammen
    km.sort(key=lambda x: (not re.search(r"electric|elektrisk|(?<![a-z])ev(?![a-z])", _noegle(x)), bool(re.search(r"total|estimat|predict|fuel|tank|charging", _noegle(x)))))
    hjem = [x for x in andre if x.domain == "device_tracker" and st(x) is not None and not re.search(r"route|destination", _noegle(x))]
    hjem = hjem if len(hjem) == 1 else []  # (flere: så gættes der ikke – den vælges under Konfigurer → Bilen)
    return {k: v[0].entity_id for k, v in (("bil_stik", stik), ("bil_km", km), ("bil_hjem", hjem)) if v} | {"bil_soc": soc}


def bil_el(hass: HomeAssistant, soc: str) -> float | None:
    """Bilens eget forbrug på strøm (kWh/100 km), hvis den melder det – kun et forslag i opsætningen."""
    reg = er.async_get(hass)
    e = reg.async_get(soc)
    tal = [_tal(s) for x in (er.async_entries_for_device(reg, e.device_id) if e and e.device_id else []) if (s := hass.states.get(x.entity_id)) is not None
           and str(s.attributes.get("unit_of_measurement")).replace(" ", "").lower() == "kwh/100km"]
    return next((v for v in tal if v and 5 <= v <= 60), None)


# --- prøven ---
PROEV_A, PROEV_OP_A = 6, 8
VENT_S, STOP_S = 110, 110  # nogle ladere måler kun en gang i minuttet
HUS_S = 90  # så længe ventes der på, at husets forbrug følger laderen (inverterens måling kan være langsommere end laderens)
HUS = "sensor.emhass_m_load_w_totalpower"


def _foelger(hoej, lav, w) -> bool:
    """Husets forbrug er steget (faldet) med laderens effekt, ± det halve. Forbruget, ikke nettet: dækker husbatteriet bilen, står nettet stille."""
    return None not in (hoej, lav, w) and abs(hoej - lav - w) <= w / 2


async def proev(hass: HomeAssistant, d: dict, sov=asyncio.sleep) -> dict:
    """Starter på 6 A, prøver 8 A og stopper igen (Easee: først 8, så 6). Svarene er det, laderen måler – ikke det, den siger. Stopper altid til sidst.
    inde: husets forbrug fulgte laderen op ved start og ned ved stop – laderen sidder bag Wattlas' måler, og dens strøm må regnes med i pladsen."""
    s = Styring(hass, type("E", (), {"data": {"lader": d}})())
    s.tilsluttet_foer = False  # (her gælder laderens "Available" med det samme: ingen bil, ingen prøve)
    antal = 3 if int(d.get("faser") or 3) == 3 else 1
    volt = 230
    rum, over, _ = s._plads(0.0, antal)
    if rum is None:
        return {"fejl": "maalinger"}
    if s.melder_fejl():  # (først: under en fejl kan effekten mangle eller hænge)
        return {"fejl": "laderfejl"}
    if s._effekt() is None:
        return {"fejl": "effekt"}
    if s._effekt() > 300:
        return {"fejl": "lader_allerede"}
    if s._tilsluttet() is False:
        return {"fejl": "frakoblet"}
    # strømmen sættes før start; holder laderen den ikke, ses det på hovedsikringen nedenfor. Kan den ikke skrues ned, skal der være plads til det hele
    if over or rum < (PROEV_OP_A + 2 if kan(hass, d)[1] else int(d.get("maks_a") or 16)):
        return {"fejl": "plads"}

    async def vent(opfyldt, sek, over_s=0) -> bool:
        """over_s: så længe ventes der, selv om hovedsikringen er overskredet (kun efter et stop, hvor målingerne kan være bagud)."""
        for i in range(sek // 3):
            w = s._effekt()
            if w is not None and opfyldt(w):
                return True
            if 3 * i >= over_s and s._plads(0.0, antal)[1]:  # hovedsikringen er overskredet
                return False
            await sov(3)
        return False
    faser = {antal, 1}  # en enfaset bil på en trefaset lader trækker det hele på én fase (som antal_e i driften)
    passer = lambda w, lo, hi: any(lo <= w / (k * volt) <= hi for k in faser)  # noqa: E731
    r = {"start": False, "strom": False, "stop": False, "inde": False}
    hus0, hus1, w1 = s._v(HUS), None, None
    # Easee kan være ca. fem minutter om at starte på 6 A (evcc's erfaring): den starter på 8 A, som der er plads til, og sættes ned
    foerst, saa = (PROEV_OP_A, PROEV_A) if d["slags"] == "easee" else (PROEV_A, PROEV_OP_A)
    try:
        await s.lader.lad(foerst, True)
        r["start"] = await vent(lambda w: passer(w, 2, 1e9) and w > 2 * volt, VENT_S)
        if not r["start"] and s._effekt() is None:
            r["fejl"] = "effekt_ingen"
        if r["start"] and kan(hass, d)[1]:
            await sov(20)  # bilen når op i strøm
            if await vent(lambda w: passer(w, foerst - 2, foerst + 1.5), VENT_S):
                w0 = s._effekt()
                await s.lader.lad(saa, False)
                # 8 → 6 A: den skal også være faldet mindst 1 A. En bil, der selv holder sig på 7 A, passer ellers med begge dele
                fald = lambda w: foerst < saa or any(w0 - w >= k * volt and w / (k * volt) <= saa + 1.5 for k in faser)  # noqa: E731
                r["strom"] = await vent(lambda w: passer(w, saa - 1.5, saa + 1.5) and fald(w), VENT_S)
                if r["strom"] and antal == 3 and (w := s._effekt()):  # så ladetiden passer fra første ladning (lader._maal_bil)
                    await indstilling.saet(hass, BIL_W, round(w / saa))
        if r["start"] and await vent(lambda w: _foelger(s._v(HUS), hus0, w), HUS_S):
            hus1, w1 = s._v(HUS), s._effekt()
    except Exception as e:  # noqa: BLE001 – enhver fejl fra laderens integration er et svar, ikke et nedbrud (stoppet nedenfor skal altid nås)
        r["fejl"] = f"{type(e).__name__}: {str(e)[:120]}"
    finally:
        for n in range(3):
            taalmod = 30 if n < 2 else STOP_S  # stadig over hovedsikringen: send stop igen efter 30 s
            try:
                await asyncio.wait_for(s.lader.stop(), 30)
            except Exception:  # noqa: BLE001 – prøv igen med det samme (højst tre gange)
                taalmod = 0
            if await vent(lambda w: w < 300, STOP_S, taalmod):
                r["stop"] = r["start"]  # et stop tæller kun, hvis den først ladede
                # brugerens egen strøm tilbage – men en lader, der kun stoppes med 0 A (OCPP, Easee), bliver på 0 A: der er ingen styring
                # endnu, der kan stoppe den igen. Den står stoppet, til brugeren vælger en tilstand (så overtager styringen) eller sætter stikket i igen.
                # nul_a/egen: til teksten og til styringen, så "Slip laderen" kan give den brugerens strøm tilbage (audit B3)
                if kun_strom(d):
                    r["nul_a"] = True
                    if s.lader.egen is not None:
                        r["egen"] = s.lader.egen
                else:
                    try:
                        await asyncio.wait_for(s.lader.slip(), 30)
                    except Exception:  # noqa: BLE001
                        pass
                break
        else:  # stoppet blev aldrig bekræftet – laderen kan stå på 0 A alligevel (1.1.11: før sagde teksten "Intet er ændret")
            r["uvis"] = True
            if s.lader.egen is not None:
                r["egen"] = s.lader.egen
    # … og faldt igen ved stop: to kanter, så en anden last, der tændte samtidig, ikke ligner laderen
    r["inde"] = r["stop"] and hus1 is not None and await vent(lambda _w: _foelger(hus1, s._v(HUS), w1), HUS_S, HUS_S)
    return r

