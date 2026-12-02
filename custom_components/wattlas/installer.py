"""Filhåndtering for Wattlas: kopierer pakker, kort og dashboards ind i /config.

Alt her er almindelig, blokerende Python og køres i HA's executor. Samme trin som install.sh.
"""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

PAYLOAD = Path(__file__).parent / "payload"
KANALER = {"deye": ("deye_solarman", "min_inverter"), "sunmate": ("sunmate", "min_sunmate"), "huawei": ("huawei", "min_huawei"),
           "huawei_emma": ("huawei_emma", "min_huawei"), "growatt": ("growatt", "min_growatt"), "solax": ("solax", "min_solax"), "sofar": ("sofar", "min_sofar"), "solis": ("solis", "min_solis"),
           "deye_esphome": ("deye_esphome", "min_inverter"),
           "deye_parallel": ("deye_parallel", "min_inverter"), "sonnen": ("sonnen", "min_sonnen"), "spf": ("growatt_spf", "min_spf")}
# Kanaler med flere enheder: pladsholdere ud over hoved-prefixet, som opsætningen skal udfylde (ekstra = {pladsholder: prefix}).
# "prefix|_2" betyder prefix + endelse efter navnet (EMMA's eksterne måler har samme navne som den indbyggede + "_2").
EKSTRA = {"huawei": ("min_luna", "min_hmaaler"), "huawei_emma": ("min_luna", "min_hmaaler", "min_emma"), "deye_parallel": ("min_slave",)}
EKSTRA_RE = re.compile(r"[a-z0-9_]+(\|_\d+)?")
# Sonnen: batteriets adresse og token skrives ind i kanalfilerne (YAML) – kun sikre tegn
SONNEN_HOST_RE = re.compile(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?")
SONNEN_TOKEN_RE = re.compile(r"[A-Za-z0-9._~+/=-]{8,200}")


def _erstat(tekst: str, plads: str, ny: str) -> str:
    """pladsholder_navn → prefix_navn (eller prefix_navn_2, når ny er "prefix|_2")."""
    prefix, _, endelse = ny.partition("|")
    if not endelse:
        return tekst.replace(f"{plads}_", f"{prefix}_")
    return re.sub(rf"\b{plads}_([a-z0-9_]*)", lambda m: f"{prefix}_{m.group(1)}{endelse if m.group(1) else ''}", tekst)
PKG_RE = re.compile(r"^[ \t]*packages:[ \t]*!include_dir_(?:merge_)?named[ \t]+[\"']?([^\"'#\s]+)", re.M)
PACKAGES_LINJE = "packages: !include_dir_named packages"


class InstallFejl(Exception):
    """Installationen kunne ikke gennemføres; teksten vises for brugeren."""


def packages_mappe(config_dir: str) -> str | None:
    """Relativ sti til packages-mappen, hvis configuration.yaml allerede bruger packages."""
    tekst = (Path(config_dir) / "configuration.yaml").read_text(encoding="utf-8")
    m = PKG_RE.search(tekst)
    if not m:
        return None
    sti, cfg = m.group(1).strip(), str(config_dir).replace("\\", "/").rstrip("/")
    return sti[len(cfg) + 1:].strip("/") if sti.startswith(cfg + "/") else sti.strip("/")  # også "!include_dir_named /config/packages"


def installeret_tekst(config_dir: str) -> str:
    """Teksten i de installerede Wattlas-pakker (tom, hvis de ikke findes)."""
    pkg = packages_mappe(config_dir)
    mapper = [Path(config_dir) / pkg / d for d in ("wattlas", "wattlas_kanal")] if pkg else []
    return "".join(f.read_text(encoding="utf-8") for m in mapper for f in sorted(m.glob("*.yaml")))


def kendt_tekst(python: bool = False) -> str:
    """Teksten i alle Wattlas' egne pakker og styrekanaler – alt, hvad Wattlas selv kan have oprettet. Med python=True også integrationens
    Python-filer (diagnostikken: efterhånden som omskrivningen flytter YAML ind, står navnene kun i Python – fx tarifferne, som kun planens
    bestilling læser). Vagten og oprydningen læser kun YAML (de genkender navne og id'er i YAML-form)."""
    yaml_ = "".join(f.read_text(encoding="utf-8") for d in ("packages", "styrekanaler") for f in sorted((PAYLOAD / d).rglob("*.yaml")))
    return yaml_ + ("".join(f.read_text(encoding="utf-8") for f in sorted(PAYLOAD.parent.glob("*.py"))) if python else "")


def tilfoej_packages(tekst: str) -> str | None:
    """Ny configuration.yaml med packages-linjen, eller None hvis filens form er usikker at rette i."""
    tekst = tekst.removeprefix("\ufeff")  # en BOM foran "homeassistant:" ville give en blok mere nederst
    nl ="\r\n" if "\r\n" in tekst else "\n"
    linjer = tekst.split(nl)
    top = [i for i, l in enumerate(linjer) if re.match(r"homeassistant:", l)]
    if not top:  # ingen homeassistant:-nøgle – tilføj en ny blok nederst
        return tekst.rstrip(nl) + nl + nl + "homeassistant:" + nl + "  " + PACKAGES_LINJE + nl
    if len(top) > 1 or linjer[top[0]].split("#")[0].strip() != "homeassistant:":
        return None  # flere nøgler eller fx "homeassistant: !include ..." – lad brugeren gøre det
    i = top[0]
    indryk = None
    for l in linjer[i + 1:]:
        if not l.strip() or l.lstrip().startswith("#"):
            continue
        m = re.match(r"([ \t]+)\S", l)
        if not m:
            break  # næste top-nøgle: blokkens slutning
        indryk = indryk or m.group(1)
        if m.group(1) == indryk and l.strip().startswith("packages:"):
            return None  # packages i en anden form end !include_dir_named (også længere nede i blokken)
    indryk = indryk or "  "
    linjer.insert(i + 1, indryk + PACKAGES_LINJE)
    return nl.join(linjer)


def anden_styring(config_dir: str, pkg_rel: str | None) -> str | None:
    """Sti til en anden EMHASS/Wattlas-styring, som ikke er Wattlas' egen – to styringer på én inverter er farligt."""
    if not pkg_rel:
        return None  # ingen packages = ingen aktiv styring; løse kopier andre steder i /config indlæser HA ikke
    cfg = Path(config_dir)
    egen = (cfg / pkg_rel / "wattlas").resolve()
    for p in (cfg / pkg_rel).rglob("emhass_forbindelse.yaml"):
        if p.resolve().parent != egen:
            return str(p.relative_to(cfg))
    return None


def _data_modul(navn: str):
    """Et rent datamodul fra samme mappe – også når installeren er læst fra disken uden pakken (opdateringen: kerne._ny_installer)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"wattlas_{navn}_data", Path(__file__).with_name(f"{navn}.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def entiteter_i_kanal(kanal: str, prefix: str, ekstra: dict | None = None) -> list[str]:
    """Alle inverter-entiteter, som styrekanalen (efter prefix og evt. ekstra prefixer) læser eller skriver."""
    mappe, std = KANALER[kanal]
    erstat = {std: prefix, **(ekstra or {})}
    ids: set[str] = set()
    try:  # (fase 7: styrekanalens mellemled er integrationens for nogle kanaler – deres navne står i mellemled.py, ikke i kanalfilen)
        from . import mellemled
    except ImportError:
        import mellemled
    try:  # (… og kanalens egne sensorer: kanal_sensorer.py)
        from . import kanal_sensorer
    except ImportError:
        import kanal_sensorer
    for tekst in [f.read_text(encoding="utf-8") for f in (PAYLOAD / "styrekanaler" / mappe).glob("*.yaml")] + [str(mellemled.skabeloner(mappe) or ""),
                                                                                                          str(kanal_sensorer.navne(mappe))]:
        for plads in erstat:
            for m in re.finditer(rf"\b(sensor|binary_sensor|switch|number|select|button)\.{plads}_([a-z0-9_]+)", tekst):
                if not m.group(2).endswith("_"):  # "program_' ~ p ~ '_power" er et navn, der bygges i skabelonen
                    e = m.group(0)
                    for p, ny in erstat.items():  # samme erstatninger i samme rækkefølge som installer() i filerne
                        e = _erstat(e, p, ny)
                    ids.add(e)
    try:  # … og dem, kanalens målekilde læser i Python (fase 7) – kun data, uden Home Assistant
        from . import kanaldata
    except ImportError:
        import kanaldata
    for e in kanaldata.LAESER.get(mappe, ()):
        for p, ny in erstat.items():
            e = _erstat(e, p, ny)
        ids.add(e)
    return sorted(ids)


def _ny_backup(cfg: Path) -> Path:
    """En ny, tom backup-mappe. Navnet har sekund-opløsning; to installationer i samme sekund (fx en opdatering, der rulles
    tilbage, og et nyt forsøg) må ikke dele mappe – så ville tilbagerulningen lægge de forkerte filer tilbage."""
    navn = f"wattlas_backup_{time.strftime('%Y%m%d-%H%M%S')}"
    backup, i = cfg / navn, 1
    while backup.exists():
        backup, i = cfg / f"{navn}-{i}", i + 1
    return backup


def _flyt(src: Path, backup: Path, navn: str, flyttet: list) -> None:
    if src.exists():
        backup.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(backup / navn))
        flyttet.append((backup / navn, src))


def installer(config_dir: str, kanal: str, prefix: str, inv2: dict | None, version: str, ekstra: dict | None = None,
              sonnen: dict | None = None) -> dict:
    """Kopierer alt på plads. Returnerer en kvittering, som rul_tilbage() kan bruge."""
    ekstra = ekstra or {}
    if kanal == "sonnen" and not (SONNEN_HOST_RE.fullmatch((sonnen or {}).get("host") or "")
                                  and SONNEN_TOKEN_RE.fullmatch((sonnen or {}).get("token") or "")):
        raise InstallFejl("Sonnen-batteriets adresse eller token mangler – fjern Wattlas og sæt det op igen")
    if set(ekstra) != set(EKSTRA.get(kanal, ())) or not all(EKSTRA_RE.fullmatch(v or "") for v in ekstra.values()):
        raise InstallFejl("styrekanalens enheder (batteri og elmåler) mangler – fjern Wattlas og sæt det op igen")
    cfg = Path(config_dir)
    conf = cfg / "configuration.yaml"
    gammel_conf = conf.read_text(encoding="utf-8")
    pkg_rel = packages_mappe(config_dir)
    ny_conf = None
    if not pkg_rel:
        ny_conf = tilfoej_packages(gammel_conf)
        if ny_conf is None:
            raise InstallFejl("configuration.yaml kunne ikke rettes automatisk")
        pkg_rel = "packages"
    anden = anden_styring(config_dir, pkg_rel)
    if anden:
        raise InstallFejl(f"der findes allerede en styring i {anden}")

    mappe, std = KANALER[kanal]
    pkg = cfg / pkg_rel
    backup = _ny_backup(cfg)
    flyttet: list = []
    nye = [pkg / "wattlas", pkg / "wattlas_kanal", cfg / "wattlas"]  # www/wattlas (kort fra før 0.9.0) flyttes først efter genstarten: ryd_www
    # gammel_conf kun, når configuration.yaml rettes: ellers ville en tilbagerulning skrive en ældre udgave oven i brugerens egne ændringer
    kvit = {"conf": str(conf), "gammel_conf": gammel_conf if ny_conf is not None else None, "nye": [str(p) for p in nye], "flyttet": flyttet, "backup": str(backup)}
    try:
        for p, navn in zip(nye, ["packages_wattlas", "packages_wattlas_kanal", "wattlas"]):
            _flyt(p, backup, navn, flyttet)
        shutil.copytree(PAYLOAD / "packages" / "wattlas", pkg / "wattlas")
        shutil.copytree(PAYLOAD / "styrekanaler" / mappe, pkg / "wattlas_kanal")

        erstat = {std: prefix, **ekstra}
        if any(plads != ny for plads, ny in erstat.items()):
            for f in (pkg / "wattlas_kanal").glob("*.yaml"):
                t = f.read_text(encoding="utf-8")
                for plads, ny in erstat.items():
                    t = _erstat(t, plads, ny)
                f.write_text(t, encoding="utf-8")
        if kanal == "sonnen":
            for f in (pkg / "wattlas_kanal").glob("*.yaml"):
                t = f.read_text(encoding="utf-8").replace("__SONNEN_HOST__", sonnen["host"]).replace("__SONNEN_TOKEN__", sonnen["token"])
                f.write_text(t, encoding="utf-8")
        kanal_sensorer = _data_modul("kanal_sensorer")  # (fase 7: Deye-familiens og SunMates solproduktion er integrationens – den lægger inverter 2 til)
        if inv2 and inv2.get("ac") and inv2.get("effekt") and mappe in kanal_sensorer.SPEC:
            if mappe not in kanal_sensorer.INV2:
                raise InstallFejl("fandt ikke solproduktionen i styrekanalen")
        elif inv2 and inv2.get("ac") and inv2.get("effekt"):  # inverter 2 AC-koblet: dens effekt lægges til solproduktionen i styrekanalen
            f = pkg / "wattlas_kanal" / "wattlas_kanal_deye.yaml"
            t = f.read_text(encoding="utf-8")
            gl = f"states('sensor.{prefix}_microinverter_power') | float(0)] | max) | round(0)"
            if gl not in t:
                raise InstallFejl("fandt ikke solproduktionen i styrekanalen")
            f.write_text(t.replace(gl, gl[:-len(") | round(0)")] + f" + [0, states('{inv2['effekt']}') | float(0)] | max) | round(0)"), encoding="utf-8")
        # kortene leveres af integrationen selv (kerne._kort). En kopi fra en ældre version i www/wattlas flyttes efter genstarten (ryd_www)
        if ny_conf is not None:
            shutil.copy2(conf, cfg / f"configuration.yaml.wattlas_{time.strftime('%Y%m%d-%H%M%S')}")
            conf.write_text(ny_conf, encoding="utf-8", newline="")
    except Exception:
        rul_tilbage(kvit)
        raise
    # behold de 3 nyeste backups (inkl. den netop lavede); kun mapper med Wattlas' eget navnemønster røres
    gamle = sorted(p for p in cfg.glob("wattlas_backup_*") if p.is_dir() and re.fullmatch(r"wattlas_backup_\d{8}-\d{6}(-\d+)?", p.name))
    for p in gamle[:-3]:
        shutil.rmtree(p, ignore_errors=True)
    return kvit


FOERSTE_MED_TJENESTER = (0, 10, 0)  # fra 0.10.0 kalder YAML'en integrationens tjenester (fx script.emhass_reguler → wattlas.reguler)


def _version(v) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", str(v or ""))[:3]) or (0,)


def opdater(config_dir: str, data: dict, version: str) -> dict:
    """Fast indgang til opdateringer. Tager hele opsætningen (config entry-data), så en ældre, kørende version kan kalde en
    nyere versions installer fra disken uden at kende dens parametre. Skift ikke navn eller parametre på denne funktion.
    Den gamle version kalder også ny.rul_tilbage(kvit) og ny.skjul_token(kvit["backup"]) (0.4.2–): de navne og nøglen "backup" er
    lige så faste (tests/test_installer.py kalder dem præcis sådan).
    Kaldt af en kørende version fra før 0.10.0 (den læser denne fil som "wattlas_installer_paa_disk") lægges intet på plads før genstarten:
    genindlæser brugeren YAML'en i mellemtiden (fx ved at gemme en automation), ville den nye regulering kalde tjenester, den gamle kode
    ikke har – og intet regulerede. Den gamle version lægger så filerne på plads efter genstarten (to genstarter denne ene gang)."""
    if __name__ == "wattlas_installer_paa_disk" and _version(data.get("version")) < FOERSTE_MED_TJENESTER:
        raise InstallFejl(f"Wattlas {version} lægges på plads efter genstarten: den kørende version kender ikke de nye tjenester")
    return installer(config_dir, data["kanal"], data["prefix"], data.get("inverter2"), version, data.get("ekstra"), data.get("sonnen"))


def rul_tilbage(kvit: dict) -> None:
    """Fjerner det nye og lægger det gamle tilbage, som det var før installationen."""
    for p in kvit["nye"]:
        shutil.rmtree(p, ignore_errors=True)
    for fra, til in reversed(kvit["flyttet"]):
        Path(til).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(fra), str(til))
    if kvit.get("gammel_conf") is not None:
        Path(kvit["conf"]).write_text(kvit["gammel_conf"], encoding="utf-8", newline="")
    b = Path(kvit["backup"])
    if b.exists() and not any(b.iterdir()):
        b.rmdir()


def skjul_token(backup: str) -> None:
    """Sonnen: tokenet (skriveadgang til batteriet) må ikke blive liggende i backup-mappen. Kaldes først, når det gamle ikke skal
    lægges tilbage igen (efter et bestået konfigurationstjek eller en fjernelse) – rul_tilbage() skal bruge filerne, som de var."""
    for f in (Path(backup) / "packages_wattlas_kanal").glob("*.yaml"):
        t = f.read_text(encoding="utf-8")
        ny = re.sub(r'(Auth-Token: )"[^"\n]*"', r'\1"__SONNEN_TOKEN__"', t)
        if ny != t:
            f.write_text(ny, encoding="utf-8")


def kort_config(d: dict) -> dict[str, dict]:
    """App-kortets opsætning i de to paneler, ud fra opsætningen (før: skrevet ind i YAML-dashboards af installeren)."""
    kanal, prefix = d.get("kanal"), d.get("prefix") or ""
    energi = {"tabs": ["live", "okonomi", "historik", "elpris", "sol"], "link": {"navn": "Styring", "url": "/wattlas-styring#styring"}}
    styr = {"undertitel": "Styring", "tabs": ["styring", "regler", "plan", "overvaagning", "teknik"], "link": {"navn": "Energi", "url": "/wattlas-energi#live"}}
    std = KANALER[kanal][1] if kanal in KANALER else None
    if kanal in ("deye", "deye_parallel") and prefix and prefix != std:
        styr["inverter_prefix"] = f"{prefix}_"
    if inv2 := d.get("inverter2"):
        navn = inv2.get("navn") or "Inverter 2"
        if inv2.get("prefix") and not inv2["prefix"].startswith(f"{prefix}_"):  # en af hovedinverterens sensorer (0.7.2 og ældre): Teknik fandt intet
            styr["inverter2_prefix"] = f"{inv2['prefix']}_"
        styr["inverter2_navn"] = navn
        if inv2.get("relae"):
            styr["inverter2_relae"] = inv2["relae"]
        energi["pv_anlaeg"] = [{"navn": "Hybrid", "entitet": f"sensor.{prefix}_pv_power"},
                               {"navn": navn, "entitet": inv2.get("effekt") or f"sensor.{prefix}_microinverter_power"}]
    return {"wattlas-energi": energi, "wattlas-styring": styr}


def ryd_www(config_dir: str) -> str | None:
    """Kortene fra før 0.9.0 lå i www/wattlas. Efter genstarten (den nye version leverer dem selv) flyttes kopien til en backup-mappe."""
    cfg = Path(config_dir)
    if not (cfg / "www" / "wattlas").exists():
        return None
    backup, flyttet = _ny_backup(cfg), []
    _flyt(cfg / "www" / "wattlas", backup, "www_wattlas", flyttet)
    return str(backup)


def afinstaller(config_dir: str) -> str | None:
    """Flytter Wattlas' filer til en backup-mappe (sletter intet). packages-linjen bliver stående."""
    cfg = Path(config_dir)
    pkg_rel = packages_mappe(config_dir) or "packages"
    backup = _ny_backup(cfg)
    flyttet: list = []
    for p, navn in [(cfg / pkg_rel / "wattlas", "packages_wattlas"), (cfg / pkg_rel / "wattlas_kanal", "packages_wattlas_kanal"),
                    (cfg / "www" / "wattlas", "www_wattlas"), (cfg / "wattlas", "wattlas")]:
        _flyt(p, backup, navn, flyttet)
    skjul_token(str(backup))
    return str(backup) if flyttet else None
