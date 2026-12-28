"""Planen som egne sensorer (før: skabeloner i emhass_reserveplan.yaml, omskrivningen fase 3): den gemte plan (seneste godkendte EMHASS-
plan – en ny gemmes kun, hvis den er gyldig i hele sin længde, ellers beholdes den gamle), planvalget (rækken for den aktuelle halvtime, hvert
10. sekund), en brugbar tidsplan og "reserveplanen kører". Reguleringen, nødstop-kæden og driften læser dem. Som 0.9.0 – tests/test_plan.py."""
from __future__ import annotations

from collections.abc import Mapping

from homeassistant.util import dt as dt_util

from .kilder import as_timestamp, rund
from .strompris import Beskrivelse, Laeser, Resultat, er_tal, tal

PLANVALG, BRUGBAR, GEMT = "sensor.emhass_planvalg", "binary_sensor.emhass_plan_brugbar", "sensor.emhass_gemt_plan"
LADE, AFLAD, EKSPORT, IMPORT = "number.wattlas_maks_ladeeffekt_w", "number.wattlas_maks_afladeeffekt_w", "number.wattlas_maks_eksport_w", "number.wattlas_maks_netimport_w"


def _eksportloft(L: Laeser, std: float) -> float:
    from .batterisalg import eksportloft  # (1.1.3: aldrig over inverterens salgsloft)
    return eksportloft(L, std)


def _inden_for(L: Laeser, b, g, s) -> bool:
    """Batteri, net og SOC inden for de hårde grænser (en ukendt grænse = 0 W: kun en plan uden effekt er gyldig)."""
    return (-tal(L.st(LADE), 0) <= float(b) <= tal(L.st(AFLAD), 0) and -_eksportloft(L, 0) <= float(g) <= tal(L.st(IMPORT), 0)
            and 5 <= float(s) <= 100)


def kandidat(d: Mapping, L: Laeser) -> tuple[bool, list]:
    """Er en plan (hændelsens data: time, input.start_ts, output) gyldig i hele sin længde? 4–48 halve timer i træk fra start, med tal
    inden for de hårde grænser, højst 60 s gammel. Samme regel for bestillingen (`candidate`) og den gemte plan."""
    out = d.get("output", {})
    b, g, s = out.get("p_batt_forecast", []), out.get("p_grid_forecast", []), out.get("soc_batt_forecast", [])
    ct, start = as_timestamp(d.get("time"), 0), tal(d.get("input", {}).get("start_ts", 0), 0)
    ok = 4 <= len(b) <= 48 and len(b) == len(g) and len(b) == len(s) and 0 <= L.nu().timestamp() - ct <= 60
    rows = []
    for i in range(len(b)):
        if not (i < len(g) and i < len(s) and len(b[i]) == 2 and len(g[i]) == 2 and len(s[i]) == 2):
            ok = False
            continue
        ts = tal(b[i][0], 0)
        if (ts == start + i * 1800 and ts == tal(g[i][0], -1) and ts == tal(s[i][0], -1) and er_tal(b[i][1]) and er_tal(g[i][1]) and er_tal(s[i][1])
                and _inden_for(L, b[i][1], g[i][1], s[i][1])):
            rows.append([int(ts), float(b[i][1]), float(g[i][1]), float(s[i][1])])
        else:
            ok = False
    return ok, rows


def gemt_plan(d: Mapping, L: Laeser, tilstand) -> Resultat:
    """Hændelsen emhass_plan_record: gemmes kun, når hele planen er gyldig (kandidat). Ellers beholdes den sidste godkendte (også den
    gendannede efter en genstart), og afvisningen noteres."""
    ok, rows = kandidat(d, L)
    gl = L.forrige or {}
    if ok:
        return str(d["time"]), {"schema": 1, "rows": rows, "seneste_afvisning": gl.get("seneste_afvisning", ""), "maks_alder_timer": 2,
                                **({"tidligt_solsalg": d["tidligt_solsalg"]} if "tidligt_solsalg" in d else {}),  # (1.1.17: kun slået til)
                                **({"skaansom": str(d["skaansom"])} if "skaansom" in d else {}),  # (1.1.5: kun med skånsom ladning sat)
                                **({"ladekurve": d["ladekurve"]} if "ladekurve" in d else {})}, True  # (1.1.5: kun med en lært ladekurve)
    return tilstand, {"schema": gl.get("schema", 0), "rows": gl.get("rows", []), "seneste_afvisning": dt_util.now().isoformat(), "maks_alder_timer": 2,
                      **({"tidligt_solsalg": gl["tidligt_solsalg"]} if "tidligt_solsalg" in gl else {}),
                      **({"skaansom": gl["skaansom"]} if "skaansom" in gl else {}), **({"ladekurve": gl["ladekurve"]} if "ladekurve" in gl else {})}, True


def planvalg(L: Laeser) -> Resultat:
    """Den gemte plans række for den aktuelle halvtime (præcis én, inden for grænserne, planen under to timer gammel): Frisk (lavet i denne
    halvtime, under 12 min), Reserve eller Ingen."""
    t = L.nu().timestamp()
    ct = as_timestamp(L.st(GEMT), 0)
    age, slot = t - ct, (t // 1800) * 1800
    valgt = [r for r in (L.attr(GEMT, "rows") or []) if len(r) == 4 and tal(r[0], -1) == slot and er_tal(r[1]) and er_tal(r[2]) and er_tal(r[3])
             and _inden_for(L, r[1], r[2], r[3])] if L.attr(GEMT, "schema") == 1 and 0 <= age < 7200 else []
    gyldig = len(valgt) == 1
    mode = ("Frisk" if age < 720 and ct // 1800 == t // 1800 else "Reserve") if gyldig else "Ingen"
    return mode, {"row": valgt[0] if gyldig else [], "generated": ct, "age_minutes": rund(age / 60, 1)}, True
STYRING, KLAR, FRISK, KANAL = "switch.emhass_styring_aktiv", "switch.emhass_opstart_klar", "binary_sensor.emhass_ui_data_frisk", "binary_sensor.emhass_styrekanal_ok"


def plan_brugbar(L: Laeser) -> Resultat:
    r = L.attr(PLANVALG, "row") or []
    t = L.nu().timestamp()
    # (en række, der ikke er en liste, fejler som i skabelonen: sensoren bliver utilgængelig, og planen er ikke brugbar)
    return (L.st(PLANVALG) in ("Frisk", "Reserve") and len(r) == 4 and tal(r[0], -1) == (t // 1800) * 1800
            and 0 <= t - tal(L.attr(PLANVALG, "generated"), 0) < 7200), {}, True


def reserveplan_aktiv(L: Laeser) -> Resultat:
    return (L.st(PLANVALG) == "Reserve" and all(L.st(e) == "on" for e in (BRUGBAR, STYRING, KLAR, FRISK, KANAL))), {}, True


_BIN = {"domaene": "binary_sensor", "enhed": None}
SENSORER = (
    Beskrivelse("emhass_gemt_plan", "EMHASS seneste brugbare tidsplan", None, gemt_plan, (), enhed=None, haendelse="emhass_plan_record"),
    Beskrivelse("emhass_planvalg", "EMHASS planvalg", None, planvalg, (GEMT, LADE, AFLAD, EKSPORT, IMPORT), enhed=None, minut=True, hvert="/10"),
    Beskrivelse("emhass_plan_brugbar", "EMHASS brugbar tidsplan", None, plan_brugbar, (PLANVALG,), **_BIN, minut=True),
    Beskrivelse("emhass_reserveplan_aktiv", "EMHASS reserveplan aktiv", None, reserveplan_aktiv, (PLANVALG, BRUGBAR, STYRING, KLAR, FRISK, KANAL), **_BIN),
)
