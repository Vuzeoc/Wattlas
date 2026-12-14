# SolaX-, Sofar-, Solis- og SPF-styringen kørt i en rigtig (minimal) Home Assistant: hvilke kald går til inverteren, i hvilken rækkefølge.
# Fase 7: styringen er Python (kanalstyring.py) – samme facit; kanalens hukommelse er integrationens entiteter (switch/number/text/date).
# Sonnen: batteriets API (kanalstyring.Sonnen.http) optages i rest_command-form, så facit er det samme.
# Kør: python tests/test_kanalstyring.py   (kræver: pip install homeassistant)
import asyncio, pathlib, sys, tempfile, time, types
if sys.platform == 'win32':  # Home Assistant importerer to moduler, der kun findes på Linux
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
from datetime import datetime, timedelta
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml

KANALER = pathlib.Path(__file__).parent.parent / 'styrekanaler'


async def ny_hass(kanal, svartid=0):
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    kald = []
    return await ny_python(hass, kanal, kald, svartid)
    k = load_yaml(str(KANALER / {'spf': 'growatt_spf'}.get(kanal, kanal) / f'wattlas_kanal_{kanal}.yaml'))
    styring = next(a for a in k['automation'] if a['id'] == f'wattlas_{kanal}_styring')
    styring['triggers'] = [t for t in styring['triggers'] if t['trigger'] != 'time_pattern']  # testen starter selv minut-kørslerne
    for dom, conf in {'input_boolean': k['input_boolean'], 'input_number': k['input_number'],
                      'input_text': k.get('input_text') or {}, 'input_datetime': k.get('input_datetime') or {},
                      'automation': [styring] + [a for a in k['automation'] if a['id'].endswith('_nulstil')]}.items():
        assert await async_setup_component(hass, dom, {dom: conf}), dom
    await hass.async_block_till_done()

    async def inverter(call):  # solax_modbus' lokale tal og valg: skrivningen ses straks i tilstanden
        await asyncio.sleep(svartid)
        e = call.data['entity_id'][0] if isinstance(call.data['entity_id'], list) else call.data['entity_id']
        v = call.data.get('value', call.data.get('option'))
        kald.append((time.monotonic(), call.service, e.split('.', 1)[1].replace(f'min_{kanal}_', ''), v))
        # tal og valg ses straks i tilstanden; en knaps tilstand er tidspunktet for sidste tryk (som i HA)
        hass.states.async_set(e, dt_util.utcnow().isoformat() if call.service == 'press' else str(float(v)) if call.service == 'set_value' else v)
    for dom, tj in (('number', 'set_value'), ('select', 'select_option'), ('button', 'press')):
        hass.services.async_register(dom, tj, inverter)
    return hass, kald


async def ny_python(hass, kanal, kald, svartid):
    """Kanalens styring i Python med løberen (udløsere, mode restart/queued); minut-kørslerne starter testen selv."""
    sys.path.insert(0, str(KANALER.parent))
    from custom_components.wattlas import indstilling, kanalstyring as KS
    mappe = {'spf': 'growatt_spf'}.get(kanal, kanal)
    indstilling.kanal_mappe = lambda h: mappe
    KS.async_track_time_change = lambda *a, **k: (lambda: None)

    async def tjeneste(call):  # hukommelsen (integrationens entiteter) sættes; inverterens tal og valg ses straks i tilstanden
        e = call.data['entity_id'][0] if isinstance(call.data['entity_id'], list) else call.data['entity_id']
        if e.split('.', 1)[1].startswith('wattlas_'):
            v = {'turn_on': 'on', 'turn_off': 'off'}.get(call.service)
            hass.states.async_set(e, v or (str(float(call.data['value'])) if call.domain == 'number' else str(call.data.get('value', call.data.get('date')))))
            return
        await asyncio.sleep(svartid)
        v = call.data.get('value', call.data.get('option'))
        kald.append((time.monotonic(), call.service, e.split('.', 1)[1].replace(f'min_{kanal}_', ''), v))
        hass.states.async_set(e, dt_util.utcnow().isoformat() if call.service == 'press' else str(float(v)) if call.service == 'set_value' else v)
    for dom, tj in (('number', 'set_value'), ('select', 'select_option'), ('button', 'press'), ('switch', 'turn_on'), ('switch', 'turn_off'),
                    ('text', 'set_value'), ('date', 'set_value')):
        hass.services.async_register(dom, tj, tjeneste)
    from custom_components.wattlas.hjaelpere import KANAL_HJAELPERE
    for h in KANAL_HJAELPERE[mappe]:  # (hukommelsen findes fra start, som integrationens entiteter – med input_*-hjælpernes standard)
        hass.states.async_set(h.entity_id, {'switch': 'off', 'number': str(float(h.min)), 'text': ''}.get(h.domaene, '2020-01-01'))
    KS.opret(hass)
    await hass.async_block_till_done()
    return hass, kald


def koer_python(hass, aid):
    """En kørsel som automationens "Kør" (gennem løberen: en ny afbryder en igangværende)."""
    hass.data['wattlas_kanalstyring'][aid]()


def fælles(hass, kanal, soc, *, netlad='on', styrer='on', a=40):
    sæt = hass.states.async_set
    for e, v in {'switch.emhass_styring_aktiv': styrer, 'input_boolean.emhass_har_overtaget': styrer,
                 'number.wattlas_maks_ladeeffekt_w': 10000, 'number.wattlas_maks_afladeeffekt_w': 9000}.items():
        sæt(e, str(v))
    for p in range(1, 7):  # alle perioder ens, så testen ikke afhænger af klokken
        sæt(f'number.wattlas_{kanal}_p{p}_soc', '80'); sæt(f'number.wattlas_{kanal}_p{p}_power', '0')
        sæt(f'switch.wattlas_{kanal}_p{p}', 'on')
    sæt(f'number.wattlas_{kanal}_netladestroem', str(a))
    sæt(f'switch.wattlas_{kanal}_netladning', netlad)
    return sæt


async def kør(hass, kanal, kald, ryd=True):  # ryd=False: tæl også kørsler, som et tilstandsskift lige har startet
    if ryd:
        await hass.async_block_till_done(); kald.clear()
    koer_python(hass, f'wattlas_{kanal}_styring')
    await hass.async_block_till_done()  # (venter også på Solis' 2 s mellem Prepare og Apply)
    return [(s, e, v) for _, s, e, v in kald]
    await hass.services.async_call('automation', 'trigger', {'entity_id': f'automation.wattlas_{kanal}_styring', 'skip_condition': False}, blocking=True)
    for _ in range(100):
        await hass.async_block_till_done()
        if (hass.states.get(f'automation.wattlas_{kanal}_styring').attributes.get('current') or 0) == 0:
            break
        await asyncio.sleep(0.05)
    return [(s, e, v) for _, s, e, v in kald]


async def sofar():
    hass, kald = await ny_hass('sofar')
    sæt = fælles(hass, 'sofar', 50)
    UPD, TID = ('press', 'passive_update_battery_charge_discharge', None), ('press', 'passive_update_timeout', None)
    sæt('sensor.min_sofar_battery_capacity_total', '50'); sæt('select.min_sofar_energy_storage_mode', 'Self Use')
    sæt('button.min_sofar_passive_update_battery_charge_discharge', 'unknown')
    for e in ('desired_grid_power', 'minimum_battery_power', 'maximum_battery_power'):  # ny solax_modbus: tallene er tomme
        sæt(f'number.min_sofar_passive_{e}', 'unknown')
    sæt('button.min_sofar_passive_update_timeout', 'unknown')
    sæt('select.min_sofar_passive_timeout', '6 Hours'); sæt('select.min_sofar_passive_timeout_action', 'unknown')  # brugerens egne
    TAL = lambda mindste: [('set_value', 'passive_maximum_battery_power', 10000), ('set_value', 'passive_minimum_battery_power', mindste),
                           ('set_value', 'passive_desired_grid_power', 0)]
    OVERTAG = [('select_option', 'passive_timeout', '10 Minutes'), ('select_option', 'passive_timeout_action', 'Return to Previous Mode'), TID, UPD,
               ('select_option', 'energy_storage_mode', 'Passive Mode')]
    # Wattlas overtager med netladning 40 A: tallene (største først), Wattlas' egen timeout, kommandoen – og først så Passive Mode
    k = await kør(hass, 'sofar', kald)
    assert k == TAL(2000.0) + OVERTAG, k
    assert hass.states.get('switch.wattlas_sofar_fjern_styret').state == 'on'
    # uændret: fornyes – også tallene, for solax_modbus kan have erstattet dem med inverterens egne uden at vise det
    assert await kør(hass, 'sofar', kald) == TAL(2000.0) + [UPD]
    # fri, mens Wattlas styrer: også fornyet hvert minut – ellers forlader Sofar Passive Mode ved timeout
    for p in range(1, 7):
        sæt(f'number.wattlas_sofar_p{p}_soc', '20'); sæt(f'number.wattlas_sofar_p{p}_power', '5000')
    assert await kør(hass, 'sofar', kald) == TAL(-9000) + [UPD]
    # inverteren er faldet ud af Passive Mode (fx HA var nede): Wattlas vælger den selv igen
    sæt('select.min_sofar_energy_storage_mode', 'Self Use')
    assert await kør(hass, 'sofar', kald) == TAL(-9000) + OVERTAG
    # styringen slippes midt i netladning: "fri" sendes én gang, og så skriver Wattlas intet mere (heller ikke i Passive Mode)
    fælles(hass, 'sofar', 50); await kør(hass, 'sofar', kald)
    kald.clear(); fælles(hass, 'sofar', 50, styrer='off')
    k = await kør(hass, 'sofar', kald, ryd=False)
    assert ('set_value', 'passive_minimum_battery_power', -9000) in k and k[-1] == UPD, k
    assert hass.states.get('switch.wattlas_sofar_fjern_styret').state == 'off'
    assert await kør(hass, 'sofar', kald) == []
    # inverteren står allerede i Passive Mode uden timeout (din egen eller en afbrudt kørsel), når Wattlas overtager: timeouten sendes
    sæt('select.min_sofar_energy_storage_mode', 'Passive Mode')
    kald.clear(); fælles(hass, 'sofar', 50, netlad='on')
    k = await kør(hass, 'sofar', kald, ryd=False)
    assert TID in k and k.index(TID) < k.index(UPD) and k.index(OVERTAG[0]) < k.index(TID), k
    assert await kør(hass, 'sofar', kald) == TAL(2000.0) + [UPD]              # og ikke hvert minut
    fælles(hass, 'sofar', 50, styrer='off'); await kør(hass, 'sofar', kald)
    # skygge (styring til, men ikke overtaget) med en netladning husket fra før: intet
    sæt('switch.emhass_styring_aktiv', 'on')
    await kør(hass, 'sofar', kald)
    assert await kør(hass, 'sofar', kald) == [] and hass.states.get('switch.wattlas_sofar_netladning').state == 'on'
    # integrationen død midt i netladningen (dens grænser og styring utilgængelige, "har overtaget" står): Sofar gives alligevel tilbage
    fælles(hass, 'sofar', 50); await kør(hass, 'sofar', kald)
    kald.clear()
    for e in ('switch.emhass_styring_aktiv', 'number.wattlas_maks_ladeeffekt_w', 'number.wattlas_maks_afladeeffekt_w'):
        sæt(e, 'unavailable')
    k = await kør(hass, 'sofar', kald, ryd=False)
    assert ('set_value', 'passive_minimum_battery_power', -20000) in k and k[-1] == UPD, k
    assert hass.states.get('switch.wattlas_sofar_fjern_styret').state == 'off'
    # men mens Wattlas styrer, sendes intet uden grænserne
    sæt('switch.emhass_styring_aktiv', 'on'); sæt('input_boolean.emhass_har_overtaget', 'on')
    assert await kør(hass, 'sofar', kald) == []
    sæt('number.wattlas_maks_afladeeffekt_w', '9000')  # (også når kun ladegrænsen mangler)
    assert await kør(hass, 'sofar', kald) == []
    await hass.async_stop(force=True)
    print('Sofar: overtagelse, fornyelse (også i fri), tilbagelevering, død integration og skygge: OK')


async def solis():
    hass, kald = await ny_hass('solis')
    sæt = fælles(hass, 'solis', 50)
    for e, v in {'sensor.min_solis_battery_soc': 50, 'sensor.min_solis_remote_dispatch_function_version': 1,
                 'sensor.min_solis_pv_total_power': 0, 'sensor.wattlas_solis_husforbrug': 600,
                 'select.min_solis_dispatch_control_mode': 'Battery Hold', 'select.min_solis_dispatch_grid_charging': 'No instruction'}.items():
        sæt(e, str(v))
    for e in ('prepare', 'apply', 'disable'):
        sæt(f'button.min_solis_{e}_remote_dispatch', 'unknown')
    for e in ('dispatch_power', 'dispatch_failsafe_interval', 'dispatch_soc_minimum', 'dispatch_soc_maximum'):
        sæt(f'number.min_solis_{e}', 'unknown')
    # netladning 40 A = 2000 W: tallene sættes, Prepare, mindst 2 s, Apply
    k = await kør(hass, 'solis', kald)
    assert k == [('set_value', 'dispatch_failsafe_interval', 5), ('select_option', 'dispatch_control_mode', 'Battery Charge'),
                 ('set_value', 'dispatch_power', 2000.0), ('select_option', 'dispatch_grid_charging', 'Allow'),
                 ('set_value', 'dispatch_soc_minimum', 0), ('set_value', 'dispatch_soc_maximum', 100),
                 ('press', 'prepare_remote_dispatch', None), ('press', 'apply_remote_dispatch', None)], k
    assert kald[-1][0] - kald[-2][0] >= 1.9, 'Solis skal have 2 s mellem Prepare og Apply'
    assert hass.states.get('switch.wattlas_solis_fjern_styret').state == 'on'
    # uændret: kun Apply (fornyelsen) – Prepare kun hvert 10. minut
    foer, k = datetime.now().minute, await kør(hass, 'solis', kald)  # (klokken også før: kørslen venter 2 s, et minutskift må ikke vildlede – audit 4/12 E13)
    if foer % 10 and datetime.now().minute % 10:
        assert k == [('press', 'apply_remote_dispatch', None)], k
    # inverteren er genstartet og har glemt ordren (målingerne modsiger den): Prepare igen med det samme
    sæt('sensor.emhass_maalekilde', 'Solis', {'balance_ok': False})
    k = await kør(hass, 'solis', kald)
    assert k == [('press', 'prepare_remote_dispatch', None), ('press', 'apply_remote_dispatch', None)], k
    sæt('sensor.emhass_maalekilde', 'Solis', {'balance_ok': True})
    # netladning fra, intet soloverskud, under målet: batteriet holdes (Battery Hold, 0 W)
    kald.clear(); fælles(hass, 'solis', 50, netlad='off')
    k = await kør(hass, 'solis', kald, ryd=False)
    assert ('select_option', 'dispatch_control_mode', 'Battery Hold') in k and ('set_value', 'dispatch_power', 0) in k, k
    assert k[-1] == ('press', 'apply_remote_dispatch', None), k
    # med soloverskud: egen drift (Remote Dispatch slås fra), så solen kan lade
    sæt('sensor.min_solis_pv_total_power', '3000')
    k = await kør(hass, 'solis', kald)
    assert k == [('press', 'disable_remote_dispatch', None)], k
    assert hass.states.get('switch.wattlas_solis_fjern_styret').state == 'off'
    # styringen slået fra: intet sendes (Wattlas' egen Remote Dispatch er allerede slået fra)
    kald.clear(); fælles(hass, 'solis', 50, styrer='off')
    assert await kør(hass, 'solis', kald, ryd=False) == []
    # inverteren kan ikke Remote Dispatch (version 0): Wattlas rører den ikke
    sæt('sensor.min_solis_remote_dispatch_function_version', '0')
    kald.clear(); fælles(hass, 'solis', 50)
    assert await kør(hass, 'solis', kald, ryd=False) == []
    # kernen starter, justerer strømmen flere gange og stopper igen inden for 1 s: en forældet ladeordre må aldrig komme bagefter
    sæt('sensor.min_solis_remote_dispatch_function_version', '1'); sæt('sensor.min_solis_pv_total_power', '0')
    fælles(hass, 'solis', 50, netlad='off', styrer='off')
    await kør(hass, 'solis', kald); kald.clear()
    fælles(hass, 'solis', 50, netlad='on')
    for a in (41, 42, 43):
        await asyncio.sleep(0.2); sæt('number.wattlas_solis_netladestroem', str(a))
    await asyncio.sleep(0.2); sæt('switch.wattlas_solis_netladning', 'off')
    await asyncio.sleep(0.1); fra = len(kald)
    await asyncio.sleep(8)
    efter = [(e, v) for _, _, e, v in kald[fra:]]
    assert ('dispatch_control_mode', 'Battery Charge') not in efter, efter
    assert hass.states.get('select.min_solis_dispatch_control_mode').state == 'Battery Hold' and efter[-1][0] == 'apply_remote_dispatch', efter
    # afbrudt mellem Prepare og Apply: den nye kørsel gør Prepare igen, så Apply aldrig kommer uden 2 s efter en Prepare
    sidst = [(t, e) for t, _, e, _ in kald if e in ('prepare_remote_dispatch', 'apply_remote_dispatch')]
    assert sidst[-2][1] == 'prepare_remote_dispatch' and sidst[-1][0] - sidst[-2][0] >= 1.9, sidst
    # skygge (styring til, men ikke overtaget) med en netladning husket fra før: intet
    fælles(hass, 'solis', 50, styrer='off'); sæt('switch.emhass_styring_aktiv', 'on')
    await kør(hass, 'solis', kald)
    assert await kør(hass, 'solis', kald) == [], kald
    await hass.async_stop(force=True)
    print('Solis: rækkefølge, 2 s-pause, fornyelse, hold og fri: OK')


async def solax():
    hass, kald = await ny_hass('solax')
    sæt = fælles(hass, 'solax', 50)
    for e, v in {'sensor.min_solax_battery_capacity': 50, 'sensor.min_solax_pv_power_total': 0, 'sensor.min_solax_house_load': 600,
                 'select.min_solax_remotecontrol_power_control_mode_1': 'Disabled', 'button.min_solax_remotecontrol_trigger_mode_1_7': 'unknown',
                 'number.min_solax_remotecontrol_active_power_mode_1': 'unknown',  # ny solax_modbus: tallene er tomme
                 'number.min_solax_remotecontrol_autorepeat_duration_mode_1_9': 'unknown'}.items():
        sæt(e, str(v))
    k = await kør(hass, 'solax', kald)
    trigger = ('press', 'remotecontrol_trigger_mode_1_7', None)
    assert k == [('set_value', 'remotecontrol_active_power_mode_1', 2000.0), ('select_option', 'remotecontrol_power_control_mode_1', 'Enabled Power Control'),
                 ('set_value', 'remotecontrol_autorepeat_duration_mode_1_9', 600), trigger], k
    assert await kør(hass, 'solax', kald) == [trigger]                           # uændret: kun fornyelsen
    kald.clear(); fælles(hass, 'solax', 50, netlad='off')
    k = await kør(hass, 'solax', kald, ryd=False)                                # netladning fra, intet soloverskud: gem
    assert ('select_option', 'remotecontrol_power_control_mode_1', 'Enabled No Discharge') in k and k[-1] == trigger, k
    kald.clear(); fælles(hass, 'solax', 50, styrer='off')
    k = await kør(hass, 'solax', kald, ryd=False)                                # styringen fra: Wattlas' egen fjernstyring slås fra én gang
    assert ('select_option', 'remotecontrol_power_control_mode_1', 'Disabled') in k and k[-1] == trigger, k
    assert await kør(hass, 'solax', kald) == [] and hass.states.get('switch.wattlas_solax_fjern_styret').state == 'off'
    # skygge (styring til, men ikke overtaget) med en netladning husket fra før: intet
    fælles(hass, 'solax', 50, styrer='off'); sæt('switch.emhass_styring_aktiv', 'on')
    await kør(hass, 'solax', kald)
    assert await kør(hass, 'solax', kald) == [], kald
    await hass.async_stop(force=True)
    print('SolaX: rækkefølge, fornyelse, gem og fri: OK')


async def langsom():
    """Starter, justerer og stopper kernen hurtigt efter hinanden, mens inverteren er langsom, må en forældet ladeordre aldrig komme sidst."""
    for kanal, tilstande, lader in (
            ('growatt', {'sensor.min_growatt_battery_soc': 50, 'sensor.min_growatt_pv_power_total': 0, 'sensor.min_growatt_total_load_power': 600,
                         'select.min_growatt_vpp_remote_control': 'Disabled', 'select.min_growatt_vpp_allow_ac_charging': 'Enabled', 'number.min_growatt_vpp_power': 0},
             lambda s: float(s('number.min_growatt_vpp_power')) > 0),
            ('solax', {'sensor.min_solax_battery_capacity': 50, 'sensor.min_solax_pv_power_total': 0, 'sensor.min_solax_house_load': 600,
                       'select.min_solax_remotecontrol_power_control_mode_1': 'Disabled', 'button.min_solax_remotecontrol_trigger_mode_1_7': 'unknown',
                       'number.min_solax_remotecontrol_active_power_mode_1': 'unknown', 'number.min_solax_remotecontrol_autorepeat_duration_mode_1_9': 'unknown'},
             lambda s: s('select.min_solax_remotecontrol_power_control_mode_1') == 'Enabled Power Control'),
            ('sofar', {'sensor.min_sofar_battery_capacity_total': 50, 'select.min_sofar_energy_storage_mode': 'Self Use', 'button.min_sofar_passive_update_timeout': 'unknown',
                       'button.min_sofar_passive_update_battery_charge_discharge': 'unknown',
                       **{f'number.min_sofar_passive_{e}': 'unknown' for e in ('desired_grid_power', 'minimum_battery_power', 'maximum_battery_power')}},
             lambda s: float(s('number.min_sofar_passive_minimum_battery_power')) > 0)):
        hass, kald = await ny_hass(kanal, svartid=0.4)
        sæt = hass.states.async_set
        for e, v in tilstande.items():
            sæt(e, str(v))
        fælles(hass, kanal, 50, netlad='off', styrer='off'); await asyncio.sleep(0.5)
        fælles(hass, kanal, 50, netlad='on')
        for a in (44, 48, 52):
            await asyncio.sleep(0.3); sæt(f'number.wattlas_{kanal}_netladestroem', str(a))
        sæt(f'switch.wattlas_{kanal}_netladning', 'off')
        await asyncio.sleep(5)  # langt før det næste hele minut gør det om
        assert not lader(lambda e: hass.states.get(e).state), (kanal, kald)
        await hass.async_stop(force=True)
    print('Langsom inverter: ingen forældet ladeordre (Growatt, SolaX, Sofar): OK')


async def spf():
    hass, kald = await ny_hass('spf')
    sæt = fælles(hass, 'spf', 50, netlad='off', styrer='off')
    GEM, FRI, LAD = 'Solar only', 'Solar/Battery/Utility', 'Solar and utility simultaneously'
    EMNE = {'output_source_priority': 'output', 'charger_source_priority': 'lader', 'max_grid_charge_current': 'netstroem'}
    ordrer, afvis = [], []

    async def solar_assistant(call):  # som Solar Assistant: tager imod, og inverteren melder den nye værdi (medmindre den afviser)
        emne = call.data['topic'].split('/')[2]
        assert call.data['topic'] == f'solar_assistant/inverter_1/{emne}/set' and not call.data.get('retain'), call.data
        ordrer.append((emne, str(call.data['payload']))); ordretid.append(time.monotonic())  # mqtt.publish gør selv tal til tekst
        if not afvis:
            hass.states.async_set(f'sensor.min_spf_{EMNE[emne]}', str(call.data['payload']))
    ordretid = []
    hass.services.async_register('mqtt', 'publish', solar_assistant)
    for e, v in {'output': 'Solar first', 'lader': 'Solar first', 'netstroem': 30, 'soc': 50, 'sol': 0, 'forbrug': 600, 'net': 600}.items():
        sæt(f'sensor.min_spf_{e}', str(v))
    sæt('number.wattlas_netladestroem', '40', {'max': 60})

    async def skub(ny=()):
        ordrer.clear(); ordretid.clear()
        for e, v in dict(ny).items():
            sæt(e, str(v))
        koer_python(hass, 'wattlas_spf_styring')
        await hass.async_block_till_done()
        return list(ordrer)
    # Wattlas styrer ikke: intet
    assert await skub() == [] and hass.states.get('switch.wattlas_spf_styret').state == 'off'
    # overtager (gem): dine egne værdier huskes; laderen før output, 5 s imellem
    fælles(hass, 'spf', 50, netlad='off'); await hass.async_block_till_done()
    assert ordrer == [('charger_source_priority', GEM), ('output_source_priority', 'Utility first')] and ordretid[1] - ordretid[0] >= 4.9, ordrer
    assert [hass.states.get(f'text.wattlas_spf_egen_{x}').state for x in ('output', 'lader')] == ['Solar first', 'Solar first']
    assert float(hass.states.get('number.wattlas_spf_egen_stroem').state) == 30
    assert await skub() == []                                                          # uændret: intet skrives (inverteren slides)
    # netladning: strømmen først (hele 10 A, aldrig over net-indgangens plads), så laderen
    ordrer.clear(); sæt('number.wattlas_spf_netladestroem', '75'); sæt('switch.wattlas_spf_netladning', 'on')
    await hass.async_block_till_done()
    assert ordrer == [('max_grid_charge_current', '60'), ('charger_source_priority', LAD)], ordrer
    # op igen inden for 3 minutter: venter. Ned: med det samme
    assert await skub({'number.wattlas_spf_netladestroem': 45}) == [('max_grid_charge_current', '40')], ordrer
    assert hass.states.get('sensor.min_spf_netstroem').state == '40'
    assert await skub({'number.wattlas_spf_netladestroem': 60}) == [] and hass.states.get('sensor.min_spf_netstroem').state == '40'
    # efter 3 minutter: op – men ikke, når døgnloftet er brugt
    def gammel():
        n = hass.states.get('number.wattlas_spf_sat_stroem')
        hass.states._states[n.entity_id] = type(n)(n.entity_id, n.state, n.attributes, last_changed=n.last_changed, last_updated=n.last_updated, last_reported=n.last_reported - timedelta(seconds=200))
    skriv = lambda v: hass.services.async_call('number', 'set_value', {'entity_id': 'number.wattlas_spf_skrivninger', 'value': v}, blocking=True)
    await skriv(40); gammel()
    assert await skub() == [], ordrer
    await skriv(5); gammel()
    assert await skub() == [('max_grid_charge_current', '60')], ordrer
    # stop: laderen først, med det samme; og ingen gem/fri-skift inden for 10 minutter, selv om solen kommer
    ordrer.clear(); sæt('switch.wattlas_spf_netladning', 'off'); await hass.async_block_till_done()
    assert ordrer == [('charger_source_priority', GEM)], ordrer
    assert await skub({'sensor.min_spf_sol': 3000}) == [], ordrer
    # døgnloftet: ingen ny netladning efter 40 skrivninger – men stop og tilbagelevering er altid tilladt
    await hass.services.async_call('number', 'set_value', {'entity_id': 'number.wattlas_spf_skrivninger', 'value': 40}, blocking=True)
    ordrer.clear(); sæt('switch.wattlas_spf_netladning', 'on'); await hass.async_block_till_done()
    assert ordrer == [], ordrer
    sæt('switch.wattlas_spf_netladning', 'off'); await hass.async_block_till_done()
    ordrer.clear(); fælles(hass, 'spf', 50, netlad='off', styrer='off'); await hass.async_block_till_done()
    await skub()
    assert hass.states.get('sensor.min_spf_output').state == 'Solar first' and hass.states.get('sensor.min_spf_lader').state == 'Solar first' \
        and hass.states.get('sensor.min_spf_netstroem').state == '30', 'dine egne indstillinger skal tilbage'
    await skub()
    assert hass.states.get('switch.wattlas_spf_styret').state == 'off' and await skub() == []
    # skygge (styring til, men ikke overtaget): intet
    sæt('switch.emhass_styring_aktiv', 'on'); await hass.async_block_till_done()
    assert await skub() == [], ordrer
    # flere udløsere på én gang giver én skrivning; en afvist ordre gentages ikke for evigt
    await hass.services.async_call('number', 'set_value', {'entity_id': 'number.wattlas_spf_skrivninger', 'value': 0}, blocking=True)
    ordrer.clear(); fælles(hass, 'spf', 50, netlad='off'); await hass.async_block_till_done()
    assert len(ordrer) == 2, ordrer
    afvis.append(1); ordrer.clear(); sæt('switch.wattlas_spf_netladning', 'on'); await hass.async_block_till_done()
    assert ('charger_source_priority', LAD) in ordrer, ordrer
    o = hass.states.get('text.wattlas_spf_oensket')
    hass.states._states['text.wattlas_spf_oensket'] = type(o)(o.entity_id, o.state, o.attributes, last_changed=o.last_changed - timedelta(seconds=400))
    foer, k = datetime.now().minute, await skub()  # klokken læses også før: et minutskift undervejs må ikke vildlede testen
    if foer % 10 and datetime.now().minute % 10:
        assert k == [], k
    # døgntælleren nulstilles én gang pr. dato – også når HA var slukket ved midnat
    n, D = 'number.wattlas_spf_skrivninger', 'date.wattlas_spf_skrivninger_dato'
    for dato, venter in (('2020-01-01', 0), (None, 40)):
        if dato:
            await hass.services.async_call('date', 'set_value', {'entity_id': D, 'date': dato}, blocking=True)
        await hass.services.async_call('number', 'set_value', {'entity_id': n, 'value': 40}, blocking=True)
        koer_python(hass, 'wattlas_spf_skrivninger_nulstil')
        await hass.async_block_till_done()
        assert float(hass.states.get(n).state) == venter, (dato, hass.states.get(n).state, hass.states.get(D).state)
    await hass.async_stop(force=True)
    print('SPF: overtagelse, sjældne skrivninger, døgnloft, stop og tilbagelevering: OK')


async def spf_tabt():
    """Audit 6/12 fund 1 og 8: Solar Assistant taber strøm-ordren stille – laderen må ikke tændes på inverterens egen, højere strøm.
    Og en nedlukning af Home Assistant under netladning slår laderen fra (styringen kører ikke under nedlukningen)."""
    hass, kald = await ny_hass('spf')
    sæt = fælles(hass, 'spf', 50, netlad='off', styrer='off')
    GEM, LAD = 'Solar only', 'Solar and utility simultaneously'
    EMNE = {'output_source_priority': 'output', 'charger_source_priority': 'lader', 'max_grid_charge_current': 'netstroem'}
    ordrer, tabt = [], ['max_grid_charge_current']

    async def solar_assistant(call):
        emne = call.data['topic'].split('/')[2]
        ordrer.append((emne, str(call.data['payload'])))
        if emne not in tabt:
            hass.states.async_set(f'sensor.min_spf_{EMNE[emne]}', str(call.data['payload']))
    hass.services.async_register('mqtt', 'publish', solar_assistant)
    for e, v in {'output': 'Solar first', 'lader': 'Solar first', 'netstroem': 80, 'soc': 50, 'sol': 0, 'forbrug': 600, 'net': 600}.items():
        sæt(f'sensor.min_spf_{e}', str(v))  # (din egen net-ladestrøm er 80 A)
    sæt('number.wattlas_netladestroem', '20', {'max': 20})
    lader = lambda: hass.states.get('sensor.min_spf_lader').state  # noqa: E731

    async def skub():
        ordrer.clear(); koer_python(hass, 'wattlas_spf_styring'); await hass.async_block_till_done()
        return list(ordrer)
    fælles(hass, 'spf', 50, netlad='off'); await hass.async_block_till_done()  # overtager (gem)
    assert lader() == GEM, ordrer
    # netladning med 20 A: strøm-ordren tabes – laderen tændes ikke (hverken nu eller i de næste kørsler); kun strømmen sendes igen
    ordrer.clear(); sæt('number.wattlas_spf_netladestroem', '20'); sæt('switch.wattlas_spf_netladning', 'on'); await hass.async_block_till_done()
    assert ordrer == [('max_grid_charge_current', '20')] and lader() == GEM, ('laderen tændt på inverterens egen 80 A', ordrer)
    assert await skub() == [('max_grid_charge_current', '20')] and lader() == GEM, ordrer
    # audit 7/12 fund 9: en strøm, der melder "nan" eller "inf", er ukendt – ikke 0 A (så tændtes laderen på en strøm, ingen kender)
    for x in ('nan', 'inf', '-inf'):
        sæt('sensor.min_spf_netstroem', x); await skub()
        assert lader() == GEM, (x, 'laderen tændt på en ukendt strøm', ordrer)
    sæt('sensor.min_spf_netstroem', '80')
    # inverteren tager imod strømmen: i den næste kørsel tændes laderen
    tabt.clear()
    assert await skub() == [('max_grid_charge_current', '20')] and hass.states.get('sensor.min_spf_netstroem').state == '20' and lader() == GEM
    assert await skub() == [('charger_source_priority', LAD)] and lader() == LAD, ordrer
    assert hass.states.get('text.wattlas_spf_tilstand_nu').state == 'lad'
    # fund 8: Home Assistant lukker ned under netladningen – kontrol.ved_stop slår netladningen fra, og laderen slås fra med én skrivning
    from custom_components.wattlas import kanalstyring as KS
    skrevet = float(hass.states.get('number.wattlas_spf_skrivninger').state)
    hass.set_state(core.CoreState.stopping); ordrer.clear()
    await KS.kanal(hass).saet_netladning(False); await hass.async_block_till_done()
    assert ordrer == [('charger_source_priority', GEM)] and lader() == GEM, ('nedlukning under netladning: laderen skal slås fra', ordrer)
    assert hass.states.get('text.wattlas_spf_tilstand_nu').state == 'gem' and float(hass.states.get('number.wattlas_spf_skrivninger').state) == skrevet + 1
    await KS.kanal(hass).saet_netladning(False); await hass.async_block_till_done()
    assert ordrer == [('charger_source_priority', GEM)], ('kun én skrivning', ordrer)
    hass.set_state(core.CoreState.running)
    # ... og i almindelig drift skriver netladningens "fra" ikke selv (styringen gør det – hver skrivning slider)
    sæt('switch.wattlas_spf_netladning', 'on'); sæt('text.wattlas_spf_tilstand_nu', 'lad'); sæt('sensor.min_spf_lader', LAD)
    ordrer.clear(); await KS.kanal(hass).stop_nu()
    assert ordrer == [], ordrer
    await hass.async_stop(force=True)
    print('SPF: tabt strøm-ordre tænder ikke laderen, nedlukning under netladning slår den fra: OK')


async def sonnen():
    """Sonnen (PR #3, hornbech): din egen driftstilstand huskes ved overtagelsen og gives tilbage, når Wattlas slipper – også efter
    nødstoppet; en utilgængelig styring slipper ikke. Maks. lade-/afladestrøm læser konfigurationssensorens tilstand."""
    hass, kald = await ny_hass('sonnen')
    sæt = hass.states.async_set
    status, fejl, langsomt = {'OperatingMode': 10, 'Ubat': 52.0}, [], []

    def batteri():
        sæt('sensor.min_sonnen_status', '500', dict(status))

    async def rest(call):  # batteriet: et nyt mode ses straks i status (som API'et ved næste aflæsning)
        if fejl:
            from homeassistant.exceptions import HomeAssistantError
            fejl.pop(); raise HomeAssistantError('batteriet svarer ikke')
        kald.append((time.monotonic(), call.service, '', dict(call.data)))
        if call.service == 'sonnen_saet_mode':
            status['OperatingMode'] = int(call.data['mode']); batteri()
    from custom_components.wattlas import kanalstyring as KS

    async def http(self, metode, sti, data=None):  # batteriets API → samme form som rest_command før
        if langsomt:
            await asyncio.sleep(0.3)
        if sti == '/api/v2/configurations':
            await rest(type('C', (), {'service': 'sonnen_saet_mode', 'data': {'mode': int(data.split('=')[1])}})())
        else:
            await rest(type('C', (), {'service': 'sonnen_lad' if '/charge/' in sti else 'sonnen_aflad', 'data': {'watt': int(sti.rsplit('/', 1)[1])}})())
    KS.Sonnen.http = http
    MODE = lambda m: ('sonnen_saet_mode', '', {'mode': m})  # noqa: E731
    NUL = [('sonnen_lad', '', {'watt': 0}), ('sonnen_aflad', '', {'watt': 0})]
    flag = lambda: hass.states.get('switch.wattlas_sonnen_fjern_styret').state  # noqa: E731
    husket = lambda: float(hass.states.get('number.wattlas_sonnen_egen_driftstilstand').state)  # noqa: E731

    async def skift(**t):  # tilstandsskift + minut-kørslen; tæller også den kørsel, skiftet selv startede
        kald.clear()
        for e, v in t.items():
            sæt({'styring': 'switch.emhass_styring_aktiv', 'overtaget': 'input_boolean.emhass_har_overtaget'}[e], v)
        return await kør(hass, 'sonnen', kald, ryd=False)

    # batteriet svarer ikke endnu: intet
    sæt('switch.emhass_styring_aktiv', 'on'); sæt('input_boolean.emhass_har_overtaget', 'on')
    assert await kør(hass, 'sonnen', kald) == [] and flag() == 'off'
    # skygge (styring til, ikke overtaget): intet
    batteri(); assert await skift(overtaget='off') == [] and flag() == 'off'
    # overtagelse fra din tidsplan (10): husket, selvforbrug (2) – én gang
    assert await skift(overtaget='on') == [MODE(2)] and flag() == 'on' and husket() == 10
    assert await kør(hass, 'sonnen', kald) == []
    # Wattlas' netladning (1) under styringen: kanalen blander sig ikke
    status['OperatingMode'] = 1; batteri()
    assert await kør(hass, 'sonnen', kald) == []
    # integrationen død midt i netladningen (styringen utilgængelig): slipper IKKE – det gør nødstoppet
    assert await skift(styring='unavailable') == [] and flag() == 'on'
    # nødstoppet slukker "har overtaget": setpointene ryddes, og din tidsplan kommer tilbage
    assert await skift(overtaget='off') == NUL + [MODE(10)] and flag() == 'off' and status['OperatingMode'] == 10
    assert await kør(hass, 'sonnen', kald) == []
    # du slår styringen fra, mens Wattlas har overtaget (batteriet i selvforbrug): backup (6) tilbage
    status['OperatingMode'] = 6; batteri()
    await skift(styring='on', overtaget='on'); assert husket() == 6 and status['OperatingMode'] == 2
    assert await skift(styring='off') == [MODE(6)] and flag() == 'off'
    # 1.1.9 (HACS-review): batteriet står i din manual mode (1) ved overtagelsen: huskes og sættes tilbage, når Wattlas slipper – men
    # ikke lige efter, at Wattlas slap (statussen kan være fra før): først når statussen er læst mindst 10 s efter
    status['OperatingMode'] = 1; batteri()
    assert await skift(styring='on', overtaget='on') == [] and husket() == 6 and flag() == 'off', (husket(), flag())
    fl = hass.states.get('switch.wattlas_sonnen_fjern_styret')
    hass.states.async_remove(fl.entity_id); sæt(fl.entity_id, 'off', fl.attributes, timestamp=time.time() - 30)
    batteri()
    assert await kør(hass, 'sonnen', kald) == [] and husket() == 1 and flag() == 'on', (husket(), flag())
    assert await skift(overtaget='off') == NUL + [MODE(1)]
    # ugyldig husket værdi (fx 7): selvforbrug
    await skift(overtaget='on')
    hass.states.async_remove(fl.entity_id); sæt(fl.entity_id, 'off', fl.attributes, timestamp=time.time() - 30)
    batteri(); await kør(hass, 'sonnen', kald)
    assert flag() == 'on'
    sæt('number.wattlas_sonnen_egen_driftstilstand', '7')
    status['OperatingMode'] = 1; batteri()
    assert 'EM_OperatingMode=2' in str(KS.kanal(hass).slip()[0]), 'også nødstoppets plan: selvforbrug'  # (1.1.9: kun 1, 2, 6, 10 huskes)
    assert await skift(overtaget='off') == NUL + [MODE(2)]
    # batteriet afviser ordren ved overtagelsen: flaget sættes ikke, og der prøves igen næste minut
    status['OperatingMode'] = 10; batteri(); fejl.append(1); kald.clear()
    sæt('input_boolean.emhass_har_overtaget', 'on'); await hass.async_block_till_done()  # (kun kørslen fra skiftet – den fejler)
    assert kald == [] and flag() == 'off' and not fejl
    # audit 6/12 fund 2: netladning, før overtagelsen er registreret (flaget fra): afvises, intet sendes til batteriet – ellers var
    # nødstoppets "slip" tom under en ladning i manual mode, og manual mode (ikke din 10) blev husket som din egen
    from homeassistant.exceptions import HomeAssistantError
    sæt('number.wattlas_sonnen_netladestroem', '40')

    async def netladning(til):
        try:
            await KS.kanal(hass).saet_netladning(til)
        except HomeAssistantError as e:
            return str(e)
    assert 'ikke overtaget' in (await netladning(True) or '') and kald == [] and status['OperatingMode'] == 10, (kald, status)
    assert KS.kanal(hass).slip()[0] == [], 'uden flaget har nødstoppet intet at slippe – derfor må der ikke lades'
    assert await kør(hass, 'sonnen', kald) == [MODE(2)] and flag() == 'on' and husket() == 10
    # ... med flaget: manual mode og setpointet (40 A × 52 V), og nødstoppet kan slippe
    kald.clear()
    assert await netladning(True) is None and [(s, e, v) for _, s, e, v in kald] == [MODE(1), ('sonnen_lad', '', {'watt': 2080})], kald
    assert len(KS.kanal(hass).slip()[0]) == 3
    # audit 6/12 fund 7: stoppet – fejler det første kald (ladning 0), sættes driftstilstanden alligevel tilbage (ved nedlukning prøves der
    # kun én gang); fejlen sendes videre
    fejl.append(1); kald.clear()
    assert 'svarer ikke' in (await netladning(False) or '') and [(s, e, v) for _, s, e, v in kald] == [MODE(2)] and status['OperatingMode'] == 2, kald
    # ... og ved tilbageleveringen
    fejl.append(1); kald.clear()
    sæt('input_boolean.emhass_har_overtaget', 'off'); await hass.async_block_till_done()
    assert kald == [] and flag() == 'on' and not fejl
    assert await kør(hass, 'sonnen', kald) == [MODE(10)] and flag() == 'off'
    # fund 7 i styringen: Wattlas slipper midt i en netladning (1), og det første kald fejler – din tilstand kommer alligevel tilbage;
    # flaget står, til en hel tilbagelevering er gået igennem
    await skift(overtaget='on'); assert flag() == 'on' and husket() == 10
    status['OperatingMode'] = 1; batteri(); fejl.append(1); kald.clear()
    sæt('input_boolean.emhass_har_overtaget', 'off'); await hass.async_block_till_done()
    assert [(s, e, v) for _, s, e, v in kald] == [MODE(10)] and flag() == 'on' and status['OperatingMode'] == 10 and not fejl, kald
    assert await kør(hass, 'sonnen', kald) == [MODE(10)] and flag() == 'off'
    # fund 2, som det sker ved en rigtig overtagelse: reguleringen vil lade straks, mens overtagelsens kald til batteriet endnu er undervejs.
    # Første forsøg afvises rent (intet manual mode før flaget), overtagelsen gør sig færdig (din 10 huskes), og næste runde lader
    langsomt.append(1); kald.clear()
    sæt('input_boolean.emhass_har_overtaget', 'on'); await asyncio.sleep(0.05)  # (styringen venter på batteriets svar)
    assert flag() == 'off' and 'ikke overtaget' in (await netladning(True) or '') and kald == [], kald
    await hass.async_block_till_done()
    assert [(s, e, v) for _, s, e, v in kald] == [MODE(2)] and flag() == 'on' and husket() == 10, kald
    langsomt.clear(); kald.clear()
    assert await netladning(True) is None and [(s, e, v) for _, s, e, v in kald] == [MODE(1), ('sonnen_lad', '', {'watt': 2080})], kald
    assert await skift(overtaget='off') == NUL + [MODE(10)] and flag() == 'off'

    # maks. lade-/afladestrøm = konfigurationens tilstand (IC_InverterMaxPower_w) ÷ batterispændingen (kanal_sensorer.py)
    from custom_components.wattlas import kanal_sensorer as KSN
    from custom_components.wattlas.strompris import Laeser
    sæt('sensor.min_sonnen_konfiguration', '4600', {'EM_OperatingMode': '10', 'EM_USOC': '5'}); batteri()
    for u in ('wattlas_maks_ladestroem', 'wattlas_maks_afladestroem'):
        v, _a, ok = KSN.SPEC['sonnen'][u][0](Laeser(hass), lambda x: x)
        assert ok and v == 88, (u, v, ok)  # 4600 W / 52 V
    await hass.async_stop(force=True)
    print('Sonnen: din egen driftstilstand huskes og gives tilbage (også efter nødstop, med genforsøg), maks. strøm: OK')


async def main():
    await sonnen()
    await langsom()
    await solax()
    await sofar()
    await solis()
    await spf()
    await spf_tabt()

asyncio.run(main())
