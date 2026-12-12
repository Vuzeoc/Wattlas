"""Fælles for tvillingtestene (omskrivningen): Python-sensorerne = 0.9.0's skabeloner (tests/tvilling/*.yaml) på tilfældige tilstande."""
import pathlib, re, sys, tempfile, types
if sys.platform == 'win32':
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
import yaml
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.exceptions import TemplateError
from homeassistant.helpers import template as T

REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO))
from custom_components.wattlas.hjaelpere import HJAELPERE  # noqa: E402
FEJL = (TypeError, ValueError, ZeroDivisionError, KeyError, OverflowError, AttributeError)  # = sensor.Beregnet._beregn


async def ny_hass():
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    from datetime import timedelta
    from logging import getLogger
    from homeassistant.helpers.entity_platform import EntityPlatform
    from custom_components.wattlas.emhass import PLATFORM  # (den lette hjernes plan-sensorer – i HA: sensor.py's platform)
    hass.data[PLATFORM] = EntityPlatform(hass=hass, logger=getLogger('test'), domain='sensor', platform_name='wattlas', platform=None,
                                         scan_interval=timedelta(seconds=30), entity_namespace=None)
    return hass


def skabeloner(*filer):
    """{unique_id: (domæne, skabelon)} fra 0.9.0, med de flyttede indstillingers nye navne (også de sammensatte: forbruger' ~ i ~)."""
    alle = {}
    for f in filer:
        tekst = (REPO / f'tests/tvilling/{f}.yaml').read_text(encoding='utf-8')
        for h in HJAELPERE:
            tekst = tekst.replace(h.gammel, h.entity_id)
        for gl, ny in (('input_number', 'number'), ('input_boolean', 'switch'), ('input_text', 'text')):
            tekst = tekst.replace(f"'{gl}.wattlas_forbruger' ~", f"'{ny}.wattlas_forbruger' ~")
        alle |= {s['unique_id']: (k, s) for b in yaml.safe_load(tekst)['template'] if 'triggers' not in b for k in ('sensor', 'binary_sensor')
                 for s in (b.get(k) or [])}
    return alle


def beskrivelser(sensorer, alle):
    sek = lambda d: (d or {}).get('seconds', 0) + 60 * (d or {}).get('minutes', 0)  # noqa: E731
    for b in sensorer:
        k, g = alle[b.noegle]
        assert (b.domaene, b.navn, b.ikon, b.enhed, b.device_class, b.state_class, b.til_s, b.fra_s) == (
            k, g['name'], g.get('icon'), g.get('unit_of_measurement'), g.get('device_class'), g.get('state_class'),
            sek(g.get('delay_on')), sek(g.get('delay_off'))), b.noegle
        assert b.minut == ('now()' in g['state']), b.noegle


def _render(skabelon, hass, v=None):
    try:
        return T.Template(skabelon, hass).async_render(v or {})
    except TemplateError:
        return None  # en egenskab, der fejler, bliver None (som HA's skabelon-entitet)


def sammenlign(hass, alle, sensorer, laeser, tilfaeldig, runder, variabler=lambda b: {}, uden=()):
    """Sammenligner tilstand, egenskaber, tilgængelighed og kilder; giver (antal, {nøgle: set af udfald})."""
    ens, udfald = 0, {}
    for runde in range(runder):
        tilfaeldig()
        L = laeser(hass)
        for b in sensorer:
            k, g = alle[b.noegle]
            try:  # (en tilgængelighed, der fejler, gør entiteten utilgængelig i HA)
                ok_gl = T.Template(g['availability'], hass).async_render() if 'availability' in g else True
            except TemplateError:
                ok_gl = False
            try:
                v, attr, ok = b.beregn(L)
            except FEJL:  # som sensor.Beregnet i drift: utilgængelig
                v, attr, ok = None, {}, False
            try:
                v_gl = T.Template(g['state'], hass).async_render(variabler(b)) if ok_gl else None
            except TemplateError:  # skabelonen fejler: HA gør entiteten utilgængelig
                ok_gl = False
            assert ok == ok_gl, (runde, b.noegle, 'tilgængelig', ok, ok_gl)
            if not ok:
                udfald.setdefault(b.noegle, set()).add('utilgængelig')
                continue
            if k == 'binary_sensor':
                assert bool(v) == T.result_as_boolean(v_gl), (runde, b.noegle, v, v_gl)
            else:
                assert str(v) == str(v_gl), (runde, b.noegle, v, v_gl)
            for a, s in (g.get('attributes') or {}).items():
                a_gl = _render(s, hass, variabler(b)) if '{' in s else s
                assert attr.get(a) == a_gl, (runde, b.noegle, a, attr.get(a), a_gl)
            kilder = set(b.kilder(L) if callable(b.kilder) else b.kilder)
            faste = {x for x in re.findall(r"(?:binary_sensor|sensor|number|text|switch|select|button|input_select|input_datetime|input_number|input_boolean)\.\w+"
                                           r"(?!\w|' ~)", g['state'] + g.get('availability', '')) if not x.endswith('_') and x not in uden}  # (uden: et navn, som skabelonen søger efter)
            assert faste <= kilder, (b.noegle, 'skabelonens kilder skal udløse genberegning', faste - kilder)
            ens += 1
            udfald.setdefault(b.noegle, set()).add(str(v))
    return ens, udfald
