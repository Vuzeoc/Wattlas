"""De fleksible forbrugeres fasevagter som egne sensorer (før: skabeloner i wattlas_forbruger.yaml og de byggede wattlas_forbruger2/3.yaml,
omskrivningen fase 3). Forbrugerens automation (YAML) slukker på dem: "overbelaster" efter 1 minut over hovedsikringen (eller importloftet
skaleret op til den), "over reguleringsgrænsen" efter 10 minutter over fasegrænsen/importloftet, når hovedsikringen er sat højere.
Rene beregninger som 0.9.0's skabeloner – tests/test_fasevagt.py. Mangler en måling, regnes faserne med 230 V og tallene med 0 som i 0.9.0."""
from __future__ import annotations

from .strompris import Beskrivelse, Laeser, Resultat, er_tal, tal

FASE, SIKRING, IMPORT = "number.wattlas_fase_graense_a", "number.wattlas_sikring_a", "number.wattlas_import_graense_w"
NET, FRISK = "sensor.emhass_m_grid_out_total_power", "binary_sensor.emhass_ui_data_frisk"
CT = tuple(f"sensor.emhass_m_external_ct_w_l{i}" for i in (1, 2, 3))
V = tuple(f"sensor.emhass_m_grid_current_v_l{i}" for i in (1, 2, 3))


def _kører(L: Laeser, n: int) -> bool:
    return (L.st(f"switch.wattlas_forbruger{n}_aktiv") == "on" and L.st(FRISK) == "on"
            and L.st(L.st(f"text.wattlas_forbruger{n}_entitet")) == "on")


def _over(L: Laeser, graense_a: float, import_faktor: float) -> bool:
    # vendt ("ikke under grænsen"): et tal, der ikke kan sammenlignes (nan), tæller som over – vagten slår til (ens for alle almindelige tal)
    return not tal(L.st(NET), 0) <= tal(L.st(IMPORT), 0) * import_faktor or any(
        not tal(L.st(CT[i]), 0) <= graense_a * tal(L.st(V[i]), 230) for i in range(3))


def overbelaster(n: int):
    def beregn(L: Laeser) -> Resultat:
        g = tal(L.st(FASE), 0)
        sik = max(tal(L.st(SIKRING), 0), g)
        return _kører(L, n) and _over(L, sik, sik / g if g > 0 else 1), {}, True
    return beregn


def over_regulering(n: int):
    def beregn(L: Laeser) -> Resultat:
        g = tal(L.st(FASE), 0)
        return tal(L.st(SIKRING), 0) > g and _kører(L, n) and _over(L, g, 1), {}, True
    return beregn


def _kilder(n: int):
    return lambda L: (FASE, SIKRING, IMPORT, NET, FRISK, *CT, *V, f"switch.wattlas_forbruger{n}_aktiv", f"text.wattlas_forbruger{n}_entitet",
                      L.st(f"text.wattlas_forbruger{n}_entitet"))


_B = {"domaene": "binary_sensor", "enhed": None, "device_class": "problem"}
SENSORER = tuple(x for n in (1, 2, 3) for x in (
    Beskrivelse(f"wattlas_forbruger{n}_overbelaster", f"Wattlas forbruger{'' if n == 1 else f' {n}'} overbelaster", None, overbelaster(n),
                _kilder(n), **_B, til_s=60),
    Beskrivelse(f"wattlas_forbruger{n}_over_regulering", f"Wattlas forbruger{'' if n == 1 else f' {n}'} over reguleringsgrænsen", None,
                over_regulering(n), _kilder(n), **_B, til_s=600),
))


# ---- Faseværnet fra en ekstern elmåler (valgfrit; idé: hornbech, PR #3) ----
# Elmåleren ved hovedtavlen måler det, der faktisk løber gennem sikringen. Den kan kun gøre Wattlas mere forsigtig (aldrig give mere plads):
# advarsel efter 30 s over fasegrænsen; netladningen stoppes efter 1 min over hovedsikringen (0 = fasegrænsen) eller 10 min over fasegrænsen,
# når hovedsikringen er sat højere – samme regler som forbrugernes fasevagt ovenfor. Start igen først efter 10 min med plads (som
# reguleringens eget hold – ellers tænder og slukker netladningen ved grænsen hele natten). Under fasegrænsen advares der ikke: Wattlas
# fylder bevidst op til den under netladning.
MAALER = tuple(f"text.wattlas_elmaaler_l{i}" for i in (1, 2, 3))
MAALER_ALDER_S = 180  # en fase, der ikke har meldt i 3 min, giver en advarsel; dens sidste tal bruges stadig (det kan kun stoppe, aldrig give mere)
STOP = ("binary_sensor.wattlas_elmaaler_overbelaster", "binary_sensor.wattlas_elmaaler_over_regulering")  # reguleringen: ingen netladning
NET_IMPORT, NET_EKSPORT = "text.wattlas_elmaaler_import", "text.wattlas_elmaaler_eksport"  # elmåleren som netmåling (maalekilde.netmaaler)
MK = "sensor.emhass_maalekilde"


def valgt(L: Laeser, t: str) -> str | None:
    return e if (e := L.st(t)) not in ("", "unknown", "unavailable") else None


def _valgt(L: Laeser):
    for i, t in enumerate(MAALER, 1):
        if (e := L.st(t)) not in ("", "unknown", "unavailable"):
            yield i, e


def maaler_a(L: Laeser) -> dict[int, float] | None:
    """Strøm pr. valgt fase i A uden fortegn (sikringen belastes i begge retninger – et forkert fortegn kan ikke give mere plads).
    W/kW ÷ fasens spænding (230 V, hvis den mangler). {} = ingen måler valgt; None = valgt, men ingen fase er brugbar (mangler, ikke et tal,
    ukendt enhed). En enkelt ubrugelig fase springes over (audit 6/12): de andre vogtes stadig – før slog én manglende fase hele værnet
    fra – og maaler_fejl melder den. Færre faser kan kun give mindre plads, aldrig mere."""
    ud: dict[int, float] = {}
    valgt = 0
    for i, e in _valgt(L):
        valgt += 1
        s = L.hass.states.get(e)
        if s is None or not er_tal(s.state):
            continue
        enhed, x = s.attributes.get("unit_of_measurement"), abs(float(s.state))
        v = tal(L.st(V[i - 1]), 0)
        v = v if 180 <= v <= 260 else 230
        if enhed == "A":
            ud[i] = x
        elif enhed in ("W", "kW"):
            ud[i] = x * (1000 if enhed == "kW" else 1) / v
    return ud if ud or not valgt else None


_FASE_TEKST = ("Elmåleren til faseværnet melder ikke (eller med en enhed, Wattlas ikke kender). Wattlas bruger så sin egen beregning af "
               "faserne. Kontrollér måleren under Konfigurer → Elnet og sikringer.")
_NET_TEKST = ("Elmåleren som netmåling melder ikke (eller med en enhed, Wattlas ikke kender), eller den viser tydeligt mindre køb end "
              "inverteren (er køb og salg byttet om?). Wattlas bruger så inverterens egen måling af nettet. Kontrollér måleren under "
              "Konfigurer → Elnet og sikringer.")


def maaler_fejl(L: Laeser) -> Resultat:
    gammel = any((s := L.hass.states.get(e)) is not None and (L.nu() - s.last_reported).total_seconds() > MAALER_ALDER_S for _, e in _valgt(L))
    gammel = gammel or stille(L, [e for _, e in _valgt(L)])  # 1.1.5: melder, men står stille (kun en advarsel: værnet kan kun stoppe)
    m = maaler_a(L)
    faser = m is None or len(m) < sum(1 for _ in _valgt(L)) or gammel
    net = valgt(L, NET_IMPORT) is not None and L.attr(MK, "netmaaler") == "fejl"  # (maalekilde.netmaaler – "ukendt" er normalt)
    return faser or net, {"forklaring": " ".join(x for b, x in ((faser, _FASE_TEKST), (net, _NET_TEKST)) if b) or _FASE_TEKST}, True


def _over_maaler(L: Laeser, graense_a: float) -> bool:
    m = maaler_a(L)
    return bool(m) and graense_a > 0 and any(not a <= graense_a for a in m.values())  # (vendt: nan tæller som over)


def maaler_advarsel(L: Laeser) -> Resultat:
    g = tal(L.st(FASE), 0)
    if not _over_maaler(L, g):
        return False, {}, True  # (ingen tal i egenskaberne, når den er slukket: ellers en skrivning ved hver måling)
    i, a = max((maaler_a(L) or {0: 0.0}).items(), key=lambda x: x[1])
    return True, {"forklaring": f"Elmåleren viser {a:.1f} A på fase {i}, over din fasegrænse på {g:g} A. Wattlas stopper netladningen, "
                                f"hvis det fortsætter."}, True


def maaler_overbelaster(L: Laeser) -> Resultat:
    g = tal(L.st(FASE), 0)
    return _over_maaler(L, max(tal(L.st(SIKRING), 0), g)), {}, True


def maaler_over_regulering(L: Laeser) -> Resultat:
    g = tal(L.st(FASE), 0)
    return tal(L.st(SIKRING), 0) > g and _over_maaler(L, g), {}, True


def _maaler_kilder(L: Laeser) -> tuple[str, ...]:
    return (FASE, SIKRING, *MAALER, *V, *(e for _, e in _valgt(L)))


SENSORER += (
    Beskrivelse("emhass_ui_elmaaler_fejl", "Wattlas elmåler svarer ikke", None, maaler_fejl, lambda L: (*_maaler_kilder(L), NET_IMPORT, MK), **_B,
                minut=True, til_s=120),
    Beskrivelse("emhass_ui_fase_advarsel", "Wattlas fase over grænsen (elmåler)", None, maaler_advarsel, _maaler_kilder, **_B, til_s=30, fra_s=120),
    Beskrivelse("wattlas_elmaaler_overbelaster", "Wattlas elmåler over hovedsikringen", None, maaler_overbelaster, _maaler_kilder, **_B,
                til_s=60, fra_s=600),
    Beskrivelse("wattlas_elmaaler_over_regulering", "Wattlas elmåler over fasegrænsen", None, maaler_over_regulering, _maaler_kilder, **_B,
                til_s=600, fra_s=600),
)


# ---- 1.1.5: fasemålingen står stille (skill wattlas-sikkerhed: "Måling fryser, men melder stadig") ----
# En måler, der fryser og bliver ved med at melde det samme tal, er frisk efter alderen – så regnede fasevagten på et gammelt tal. Friskhed
# på *ændring*: står alle tre faser helt stille i STILLE_S, mens Wattlas flytter strøm (netladning, salg, en forbruger eller elbilen), er
# fasemålingen ukendt (fejl lukket) – som en manglende måling: ingen netladning, intet salg, forbrugere, lader og varmtvand stopper/starter
# ikke. Fundet én gang, holder den, til et tal ændrer sig (ellers: stop → ingen aktivitet → start igen på det samme tal, hver runde). Den
# huskes i hass.data af den, der først finder den (reguleringen, en forbruger, laderen, sensoren) – ikke i sensorens tilstand, som først
# regnes ved næste minut: så nåede netladningen at stoppe, før den var meldt, og startede igen.
# Uden aktivitet meldes intet: en stille nat med en grov måling må ikke låse. Prisen: er måleren frosset før en start, kører netladningen én
# runde (30 s, højst +10 A), salget og en forbruger én runde på fuld effekt, og laderen til VENT_DATA_S (ca. 2 min) – så stoppes de.
FROSSEN = "binary_sensor.emhass_ui_fase_frossen"
_HUSKET = "wattlas_fase_frossen"  # hass.data: fasernes last_changed, da de blev fundet frosne
STILLE_S = 900  # målt på en Deye (10,5 døgn, 30-s målinger): de tre faser stod højst 2,4 min helt stille på én gang, også ved 1–5 W om natten
_FROSSEN_TEKST = ("Husets fasemåling har vist nøjagtig de samme tal på alle tre faser i mindst 15 minutter, mens Wattlas styrer strøm "
                  "(netladning, salg, en forbruger eller elbilen). Så kan Wattlas ikke se, hvor meget strøm der løber på faserne: netladning, salg "
                  "fra batteriet, forbrugerne, laderen og varmtvandet er stoppet, til tallene ændrer sig igen. Kontrollér forbindelsen til "
                  "inverteren (eller måleren) og strømtængerne.")


def _styrer(L: Laeser) -> bool:
    from .batterisalg import saelger
    from .varmtvand import FOER, GEMT
    return (L.st("switch.wattlas_netladning") == "on" or saelger(L.hass) or tal(L.attr("sensor.wattlas_lader", "ordre_a"), 0) > 0
            or L.st(FOER) not in ("", "unknown", "unavailable") or tal(L.st(GEMT), 0) > 0  # 1.1.5 review 3: varmtvandets boost/hævede mål
            or any(L.st(f"switch.wattlas_forbruger{n}_aktiv") == "on" and L.st(L.st(f"text.wattlas_forbruger{n}_entitet")) == "on" for n in (1, 2, 3)))


def stille(L: Laeser, entiteter, meldt: bool = False) -> bool:
    """Alle er tal, ikke alle 0, ingen har ændret sig i STILLE_S – og Wattlas flytter strøm (eller det er allerede meldt). Mangler et tal, er
    det ikke "stille": det stoppes allerede som en manglende måling. 0 på alle = ingen strømtænger (kan ikke skelnes fra en frossen 0)."""
    s = [L.hass.states.get(e) for e in entiteter]
    if not s or any(x is None or not er_tal(x.state) for x in s) or all(float(x.state) == 0 for x in s):
        return False
    return min((L.nu() - x.last_changed).total_seconds() for x in s) >= STILLE_S and (meldt or _styrer(L))


def frossen(L: Laeser) -> bool:
    """Husets fasemåling står stille = ukendt (reguleringen, batterisalget, forbrugerne, laderen og varmtvandet)."""
    spor = tuple(s.last_changed for e in CT if (s := L.hass.states.get(e)) is not None)
    if stille(L, CT, L.hass.data.get(_HUSKET) == spor):
        L.hass.data[_HUSKET] = spor
        return True
    return False


SENSORER += (
    Beskrivelse("emhass_ui_fase_frossen", "Wattlas fasemåling står stille", None, lambda L: (frossen(L), {"forklaring": _FROSSEN_TEKST}, True),
                lambda L: (*CT, "switch.wattlas_netladning", "sensor.wattlas_lader", "text.wattlas_varmtvand_foer", "number.wattlas_varmtvand_brugerens", *(f"switch.wattlas_forbruger{n}_aktiv" for n in (1, 2, 3)),
                           *(L.st(f"text.wattlas_forbruger{n}_entitet") for n in (1, 2, 3))), **_B, minut=True),
)
