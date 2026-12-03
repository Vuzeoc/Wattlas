# Fælles for testene: Wattlas' indstillinger (number/switch/text/time) oprettes som i en rigtig HA (integrationens async_setup).
# De står ikke længere i pakkernes YAML (omskrivningen fase 1). Brug: await opret(hass) efter async_load_base_functionality.
import pathlib, shutil, sys

REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO))


async def opret(hass):
    cc = pathlib.Path(hass.config.config_dir) / 'custom_components'
    if not (cc / 'wattlas').exists():
        shutil.copytree(REPO / 'custom_components', cc, dirs_exist_ok=True)
    hass.config.components.add('repairs')  # integrationens afhængighed (kræver http, som testene ikke har)
    from custom_components.wattlas import indstilling, kontrol, maalekilde, maalinger, noedstop, sensor, styrekanal, varmtvand
    # varmt vand reagerer straks på tilstandsskift (som automationen gjorde): testene kører varmtvand.trin selv – kun med
    # hass.data['varmtvand_live'] kører det af sig selv (test_varmtvand_py prøver tilkoblingen)
    # kernens udløsere (hovedafbryder, oprydning, skygge-skift – kontrol.py) ligeså: kun med hass.data['kontrol_live'] (test_skygge, test_kontrol_py);
    # ellers ville en test, der slår styringen til, også starte genoptagelsen
    if not hasattr(kontrol, '_opret'):
        kontrol._opret = kontrol.opret
        kontrol.opret = lambda h: kontrol._opret(h) if h.data.get('kontrol_live') else (lambda: None)
    if not hasattr(varmtvand, '_opret'):
        varmtvand._opret = varmtvand.opret
        varmtvand.opret = lambda h: varmtvand._opret(h) if h.data.get('varmtvand_live') else (lambda: None)
    # nødstop-kæden (friske målinger, data-/planfejl, grænser) sætter testene selv i hånden; selve kæden prøves i test_beskeder.py
    # … og kanalens målinger (sensor.emhass_m_*) ligeså; de prøves mod kanalernes skabeloner i test_maalinger.py
    # … og startspærren (binary_sensor.wattlas_konfigureret, kontrol.py) ligeså; den prøves mod skabelonen i test_kontrol_py.py
    sensor.SENSORER = tuple(b for b in sensor.SENSORER if b not in noedstop.SENSORER and b not in maalinger.SENSORER and b not in maalekilde.SENSORER
                            and b not in styrekanal.SENSORER and b not in kontrol.SENSORER)
    await indstilling.opret(hass, {})
    for n in kontrol.SCRIPTS:  # kernens kørsler (fase 8: før scripts) – deres on/off læses som scriptenes; hovedafbryderen m.m.: kontrol.opret
        kontrol.koersel(hass, n)
    await hass.async_block_till_done()


def omslut(hass, falsk):
    """En falsk udstyrstjeneste (number.set_value, switch.turn_on …), der lader Wattlas' egne indstillinger virke som rigtigt."""
    from custom_components.wattlas.hjaelpere import HJAELPERE
    egne = {h.entity_id for h in HJAELPERE}

    async def tj(call):
        e = call.data.get('entity_id'); e = e[0] if isinstance(e, list) else e
        if e not in egne:
            r = falsk(call)
            return await r if hasattr(r, '__await__') else r
        s = hass.states.get(e)
        v = {'turn_on': 'on', 'turn_off': 'off'}.get(call.service)
        if call.service == 'toggle':
            v = 'off' if s and s.state == 'on' else 'on'
        if v is None:
            v = call.data.get('value', call.data.get('option', call.data.get('time', call.data.get('datetime', call.data.get('date')))))
            v = v.isoformat() if hasattr(v, 'isoformat') else v
            v = float(v) if call.domain == 'number' else v
        hass.states.async_set(e, str(v), s.attributes if s else {})
    return tj
