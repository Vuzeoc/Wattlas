# Omskrivningen fase 7: styrekanalerne med egen styring (kanalstyring.py) = kanalens YAML (tests/tvilling/kanaler_skriv/<kanal>.yaml: hjælpere,
# skabelon-mellemled og automationer). YAML'en kører side om side (mellemled med "_y"); fra samme tilfældige tilstand (inverter, hukommelse,
# hovedafbryder, overtaget, maks. ladeeffekt og klokken) skal styringen, en handling på et mellemled og strømgrænserne give de samme kald til
# inverteren i samme rækkefølge og samme tilstand bagefter. Også: hukommelsen = YAML'ens hjælpere (navn, min/maks/trin/enhed), og nødstoppets
# "slip" giver inverteren tilbage. Kør: python tests/test_kanalstyring_py.py [runder]
import asyncio, copy, logging, random, re, sys
from datetime import datetime, timedelta
from unittest import mock
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import indstilling, kanalstyring as KS, mellemled as M
from custom_components.wattlas.hjaelpere import KANAL_HJAELPERE as _KH

# (1.1.3: hukommelse, der aldrig har været YAML – salgsvalget – er ikke med i tvillingen; Growatt SPH har aldrig haft YAML: tests/test_sph.py)
KANAL_HJAELPERE = {m: tuple(h for h in hs if not h.ny) for m, hs in _KH.items()}
from homeassistant.helpers.entity_component import DATA_INSTANCES
from homeassistant.helpers.entity_platform import EntityPlatform
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
dom = KS._dom
GL = {'switch': 'input_boolean', 'number': 'input_number', 'text': 'input_text', 'date': 'input_datetime'}  # (integrationens domæne → det gamle)
# (VPP Power 1 er med vilje ikke i listen: "netladning fra" lader Growatts hvil blive, YAML'en kendte det ikke – test_growatt_hvil.skift)
NUM = ('0', '5', '10', '40', '100', '600', '2.5', '8000', '-5', 'x', 'unknown', 'unavailable')
SENS = ('-1', '0', '10', '15', '50', '79', '80', '100', '150', '199', '200', '3000', 'x', 'unknown', 'unavailable')
SPF_VALG = ('Utility first', 'Solar/Battery/Utility', 'Solar only', 'Solar and utility simultaneously', 'unknown')
KNAP = ('unknown', '2026-12-02T10:00:00+00:00', '2030-01-01T00:00:00+00:00', 'unavailable', None)
VALG = ('Enabled', 'Disabled', 'Enabled Power Control', 'Enabled No Discharge', 'Passive Mode', 'Self Use', 'unknown', 'unavailable')


def hukommelse_som_yaml(mappe, d):
    """Kanalens hukommelse (hjaelpere.KANAL_HJAELPERE) = YAML'ens input_*-hjælpere: samme navne, grænser, trin og enhed."""
    yaml_ = {(GL_d, k): v for GL_d in ('input_boolean', 'input_number', 'input_text', 'input_datetime') for k, v in (d.get(GL_d) or {}).items()}
    py = {(GL[h.domaene], h.noegle): h for h in KANAL_HJAELPERE[mappe]}
    assert set(yaml_) == set(py), (mappe, set(yaml_) ^ set(py))
    for n, h in py.items():
        y = yaml_[n]
        assert y.get('name') == h.navn, (n, y.get('name'), h.navn)
        if n[0] == 'input_number':
            assert (float(y['min']), float(y['max']), float(y['step']), y.get('unit_of_measurement')) == (h.min, h.max, h.step, h.enhed), (n, y, h)


def art(kald):
    """Hvad styringen gjorde (kun til at tælle dækningen): lad, gem eller fri."""
    ladetal = ('vpp_power', 'active_power', 'minimum_battery_power', 'dispatch_power')
    if any(x[:2] == ('sonnen', 'lad') and x[3] > 0 for x in kald):
        return 'lad'
    if any(x[:2] == ('sonnen', 'mode') for x in kald):
        return 'gem'
    if any(x[1] == 'publish' and x[3] == 'Solar and utility simultaneously' for x in kald):
        return 'lad'
    if any(x[1] == 'publish' and x[3] == 'Utility first' for x in kald):
        return 'gem'
    if any(x[1] == 'forcible_charge' for x in kald) or any(x[1] == 'set_value' and (x[3] or 0) > 0 and any(s in x[2] for s in ladetal) for x in kald):
        return 'lad'
    if any(x[1] == 'select_option' and x[3] in ('Enabled', 'Enabled No Discharge', 'Battery Hold') for x in kald) or             any(x[1] == 'set_value' and x[3] == 0 and any(s in x[2] for s in ('minimum_battery_power', 'discharging_power')) for x in kald):
        return 'gem'
    return 'fri'


async def kanal(mappe, runder):
    d = yaml.load((REPO / f'tests/tvilling/kanaler_skriv/{mappe}.yaml').read_text(encoding='utf-8'), L_)
    hukommelse_som_yaml(mappe, d)
    K = KS.KANALER[mappe]
    blokke = copy.deepcopy([b for b in d['template'] if set(b) <= {'switch', 'number'}])
    for b in blokke:
        for k in ('switch', 'number'):
            for s in b.get(k) or []:
                s['unique_id'] += '_y'; s['default_entity_id'] += '_y'
    aut = {a['id']: a for a in copy.deepcopy(d['automation'])}
    ids = [i for i in aut if not i.endswith('_stroemgraenser')]  # (kanalens automationer – Kanal.automationer har de samme id'er)
    graense = aut.get(f'wattlas_{K.K}_stroemgraenser')  # (SPF har ingen)
    for a in aut.values():
        a['triggers'] = [{'trigger': 'event', 'event_type': 'aldrig'}]  # (testen udløser selv)
        a['mode'] = 'single'
    styr = [yaml.safe_load(yaml.safe_dump(aut[i], sort_keys=False, allow_unicode=True).replace('switch.wattlas_solsalg', 'switch.wattlas_solsalg_y')
                           .replace('seconds: 2', 'seconds: 0').replace('seconds: 5', 'seconds: 0')) for i in ids]  # (pauserne: 0 i begge)
    K.PAUSE = K.SEND_PAUSE = 0
    PL = K.PLADSER or (K.PLADS,)
    invn = lambda e: any(e.split('.', 1)[1].startswith(x + '_') for x in PL)  # noqa: E731 (en inverter-entitet)
    # bevidst forskel (fejl i omskrivningen siden fase 1, portion 3): YAML'en kaldte input_number.set_value på number.wattlas_maks_*_a – det
    # gjorde intet, så strømgrænserne fulgte ikke effekten. Python skriver number.set_value; facit sammenlignes med den tilsigtede handling.
    if graense:
        graense = yaml.safe_load(yaml.safe_dump(graense, sort_keys=False, allow_unicode=True).replace('action: input_number.set_value', 'action: number.set_value'))
    tekst = yaml.safe_dump([styr, blokke], sort_keys=False)
    inv = sorted(set(re.findall(rf"\b(?:sensor|select|number|button|switch)\.(?:{'|'.join(PL)})_[a-z0-9_]+", tekst)))
    egne = sorted(set(re.findall(r"\bsensor\.wattlas_[a-z0-9_]+", tekst)))  # (kanalens egne sensorer, styringen læser – fx Solis' husforbrug)
    hass = await ny_hass()
    S = hass.states.async_set
    assert await async_setup_component(hass, 'input_boolean', {'input_boolean': d['input_boolean']})
    assert await async_setup_component(hass, 'input_number', {'input_number': d['input_number']})
    for dm in ('input_text', 'input_datetime'):
        if d.get(dm):
            assert await async_setup_component(hass, dm, {dm: d[dm]})
    assert await async_setup_component(hass, 'template', {'template': blokke})
    assert await async_setup_component(hass, 'automation', {'automation': [*styr, *([graense] if graense else [])]})
    # enhederne bag inverterens entiteter (Huaweis tjenester tager enhedens id: device_id())
    from homeassistant import config_entries
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    ce = config_entries.ConfigEntry(version=1, minor_version=1, domain='falsk_inverter', title='x', data={}, options={}, source='user',
                                    unique_id='x', discovery_keys={}, subentries_data=None)
    await hass.config_entries.async_add(ce)
    for i, x in enumerate(PL):
        dev = dr.async_get(hass).async_get_or_create(config_entry_id=ce.entry_id, identifiers={('falsk', x)})
        for e in inv:
            if e.split('.', 1)[1].startswith(x + '_'):
                er.async_get(hass).async_get_or_create(e.split('.')[0], 'falsk', e, device_id=dev.id, suggested_object_id=e.split('.', 1)[1])
    indstilling.kanal_mappe = lambda h: mappe
    platforme = {}
    for dm in ('switch', 'number'):
        plat = EntityPlatform(hass=hass, logger=logging.getLogger('test'), domain=dm, platform_name='wattlas', platform=None,
                              scan_interval=timedelta(seconds=30), entity_namespace=None)
        await plat.async_add_entities(KS.lav(hass, dm))
        platforme[dm] = plat
    await hass.async_block_till_done()
    aid = lambda i: next(s.entity_id for s in hass.states.async_all('automation') if s.attributes.get('id') == i)  # noqa: E731
    huk = {h.entity_id: f'{GL[h.domaene]}.{h.noegle}' for h in KANAL_HJAELPERE[mappe]}  # Python → YAML
    kald = []
    graenser = {h.entity_id: {'min': h.min, 'max': h.max} for h in KANAL_HJAELPERE[mappe] if h.domaene == 'number'}

    async def tjeneste(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        s = hass.states.get(e)
        if s is not None and s.state == 'unavailable' and not invn(e):
            return  # (som HA: en entitetstjeneste springer en utilgængelig entitet over)
        if call.service == 'set_value' and s is not None and 'min' in s.attributes and not s.attributes['min'] <= float(call.data['value']) <= s.attributes['max']:
            raise ValueError('uden for min/maks')  # (som HA's number.set_value – før entiteten kaldes)
        if e in huk or e.startswith('number.wattlas_maks_') or e == 'switch.wattlas_growatt_ac_sat':  # hukommelsen og grænserne: som integrationens indstillinger
            v = {'turn_on': 'on', 'turn_off': 'off'}.get(call.service)
            S(e, v if v else str(float(call.data['value'])), (hass.states.get(e).attributes if hass.states.get(e) else {}))
            return
        if not invn(e) or e.startswith('sensor.'):  # mellemled (begge slags) → deres egen handling
            ent = hass.data[DATA_INSTANCES][call.domain].get_entity(e) or platforme[call.domain].entities[e]
            await {'turn_on': lambda: ent.async_turn_on(), 'turn_off': lambda: ent.async_turn_off(),
                   'set_value': lambda: ent.async_set_native_value(float(call.data['value']))}[call.service]()
            return
        v = call.data.get('value', call.data.get('option'))
        kald.append((call.domain, call.service, e, None if v is None else (float(v) if call.service == 'set_value' else v)))
        if svarer[0]:
            S(e, dt_util.utcnow().isoformat() if call.service == 'press' else str(float(v)) if call.service == 'set_value' else v)
    for dm, tj in (('select', 'select_option'), ('switch', 'turn_on'), ('switch', 'turn_off'), ('number', 'set_value'), ('button', 'press')):
        hass.services.async_register(dm, tj, tjeneste)

    async def huawei(call):  # Huawei Solars tjenester (enhedens id): optages
        kald.append(('huawei_solar', call.service, call.data.get('device_id'), call.data.get('power'), call.data.get('duration')))
    for tj in ('forcible_charge', 'stop_forcible_charge', 'set_maximum_feed_grid_power'):
        hass.services.async_register('huawei_solar', tj, huawei)
    MQTT = {'charger_source_priority': 'lader', 'output_source_priority': 'output', 'max_grid_charge_current': 'netstroem'}

    async def mqtt(call):  # Solar Assistant: optages – og inverteren melder den nye værdi tilbage, hvis den svarer
        kald.append(('mqtt', 'publish', call.data['topic'], str(call.data['payload'])))
        emne = call.data['topic'].split('/')[2]
        if svarer[0] and emne in MQTT:
            S(f'sensor.min_spf_{MQTT[emne]}', str(call.data['payload']))
    hass.services.async_register('mqtt', 'publish', mqtt)

    def sonnen_svar(hvad, v):
        kald.append(('sonnen', hvad, None, v))
        s = hass.states.get('sensor.min_sonnen_status')
        if hvad == 'mode' and svarer[0] and s is not None:
            S(s.entity_id, s.state, {**s.attributes, 'OperatingMode': v})

    async def rest(call):  # YAML: rest_command
        hvad = call.service.removeprefix('sonnen_').replace('saet_', '')
        sonnen_svar(hvad, int(float(call.data['mode'])) if hvad == 'mode' else int(float(call.data['watt'])))
    for tj in ('sonnen_saet_mode', 'sonnen_lad', 'sonnen_aflad'):
        hass.services.async_register('rest_command', tj, rest)

    async def http(self, metode, sti, data=None):  # Python: batteriets API
        if sti == '/api/v2/configurations':
            sonnen_svar('mode', int(data.split('=')[1]))
        else:
            sonnen_svar('lad' if '/charge/' in sti else 'aflad', int(sti.rsplit('/', 1)[1]))
    if mappe == 'sonnen':
        K.http = http

    async def tekst(call):  # SPF's tekst- og datohukommelse (integrationens indstillinger)
        S(call.data['entity_id'], str(call.data.get('value', call.data.get('date'))))
    hass.services.async_register('text', 'set_value', tekst)
    hass.services.async_register('date', 'set_value', tekst)
    svarer = [True]
    rnd = random.Random(23)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    n = {'ens': 0, 'kald': 0, 'lad': 0, 'gem': 0, 'fri': 0, 'handling': 0, 'graense': 0, 'slip': 0}
    maks_a = ('number.wattlas_maks_ladestroem_a', 'number.wattlas_maks_afladestroem_a', 'number.wattlas_maks_netladestroem_a')
    maks_w = ('number.wattlas_maks_ladeeffekt_w', 'number.wattlas_maks_afladeeffekt_w', 'number.wattlas_maks_netladeeffekt_w')

    def se():
        """Tilstanden bagefter: inverteren, hukommelsen (YAML-navne) og grænserne."""
        ud = {e: (hass.states.get(e).state if hass.states.get(e) else None) for e in inv + list(maks_a)}
        # (en knaps tilstand er tidspunktet for sidste tryk: "trykket", når det er et nyt tryk – YAML og Python trykker ikke i samme mikrosekund)
        ud |= {e: 'trykket' for e, v in ud.items() if e.startswith('button.') and v not in KNAP}
        return ud

    for runde in range(runder):
        tilst, yhuk = {}, {}
        sund = rnd.random() < .7  # (de fleste runder: en inverter, der svarer – ellers når styringen sjældent forbi "klar")
        for e in inv:
            dm = e.split('.')[0]
            if not sund and rnd.random() < .05:
                tilst[e] = None
            elif dm == 'select':
                tilst[e] = vaelg(*(VALG[:6] if sund else VALG))
            elif dm == 'button':
                tilst[e] = vaelg('unknown', '2026-12-02T10:00:00+00:00', '2030-01-01T00:00:00+00:00') if sund else vaelg('unknown', '2026-12-02T10:00:00+00:00', 'unavailable')
            elif e.endswith(('_output', '_lader')):
                tilst[e] = vaelg(*SPF_VALG)
            elif dm == 'sensor':
                tilst[e] = vaelg(*(SENS[:12] if sund else SENS))
            else:
                tilst[e] = vaelg(*(NUM[:9] if sund else NUM))
        attr = {e: {'max': vaelg(0, 5000, 10000)} for e in inv if e.startswith('number.') and rnd.random() < .8}  # (Huawei læser grænsen som egenskab)
        if mappe == 'sonnen':  # (Sonnen: batteriets tal er statussensorens egenskaber)
            attr['sensor.min_sonnen_status'] = {k: v for k, v in (('OperatingMode', vaelg(1, 2, 6, 10, 'x', None)), ('Ubat', vaelg(0, 52.0, 51.2, None)))
                                                if v is not None}
            tilst['sensor.min_sonnen_status'] = vaelg('500', 'unavailable') if not sund else '500'
        for h in KANAL_HJAELPERE[mappe]:
            if h.domaene == 'text':
                yhuk[h.entity_id] = vaelg('lad', 'gem', 'fri', 'slip', '') if h.noegle.endswith('tilstand_nu') else vaelg(*SPF_VALG[:4], '')
            elif h.domaene == 'date':
                yhuk[h.entity_id] = vaelg('2026-12-01', '2026-12-02')
            elif h.noegle.endswith('skrivninger'):
                yhuk[h.entity_id] = vaelg('0.0', '12.0', '39.0', '40.0', '41.0')
            elif h.domaene == 'switch':
                yhuk[h.entity_id] = vaelg('on', 'off')
            elif h.noegle.endswith('_soc'):
                yhuk[h.entity_id] = vaelg('0.0', '15.0', '50.0', '80.0', '100.0')
            elif h.noegle.endswith('_power'):
                yhuk[h.entity_id] = vaelg('0.0', '40.0', '50.0', '3000.0')
            else:
                yhuk[h.entity_id] = str(float(vaelg(0, 1, 2, 20, 40, 200) if h.min >= 0 else vaelg(-5, 0, 50)))
        bedt = sund and rnd.random() < .5
        if bedt:  # (netladning bedt om: hovedafbryder, overtaget, netladning og programmerne til)
            yhuk |= {h.entity_id: 'on' for h in KANAL_HJAELPERE[mappe] if h.domaene == 'switch' and (h.noegle.endswith('netladning') or h.noegle[-2] == 'p')}
            if mappe == 'sonnen':
                attr.get('sensor.min_sonnen_status', {}).update(OperatingMode=vaelg(1, 2, 10))
            yhuk[KS.Kanal.h(K, 'netladestroem')] = vaelg('20.0', '40.0', '200.0')
        # (fase 8: facit læser den gamle hjælper input_boolean.emhass_har_overtaget – Python gennem aliaset, som før genstarten efter en opdatering)
        tider = {h.entity_id: vaelg(30, 200, 700, 4000) for h in KANAL_HJAELPERE[mappe] if h.noegle.endswith(('tilstand_nu', 'oensket', 'sat_stroem'))}
        faelles = {KS.STYRING: vaelg('on', 'off'), 'input_boolean.emhass_har_overtaget': vaelg('on', 'off'), 'number.wattlas_fase_graense_a': vaelg('0', '16', '25'),
                   **{w: vaelg('0', '5000', '10000', '40000') for w in maks_w}, **{a: vaelg('0', '100', '200') for a in maks_a},
                   **{e: vaelg(*SENS) for e in egne}}
        maalekilde = vaelg({'balance_ok': True}, {'balance_ok': False}, {})
        if bedt and rnd.random() < .7:
            faelles |= {KS.STYRING: 'on', 'input_boolean.emhass_har_overtaget': 'on'}
        nu = datetime(2026, 12, 2, rnd.randrange(24), rnd.choice((0, 10, 17, 30, 59)), tzinfo=dt_util.get_default_time_zone())

        def spf_stop():
            """(fund 6) Wattlas' netladning står (styret, sidst "lad"), og en af styringens målinger mangler."""
            st = lambda n: tilst.get(f'sensor.min_spf_{n}')  # noqa: E731
            mangler = (any(st(x) in (None, 'unknown', 'unavailable') for x in ('output', 'lader'))
                       or int(KS.tal(st('netstroem'), -1)) < 0 or KS.tal(st('soc'), -1) < 0)
            return yhuk[KS.Kanal.h(K, 'styret')] == 'on' and yhuk[KS.Kanal.h(K, 'tilstand_nu')] == 'lad' and mangler

        async def gendan():
            for e, v in tilst.items():
                hass.states.async_remove(e)
                if v is not None:
                    S(e, v, attr.get(e, {}))
            for e, v in yhuk.items():
                if e in tider:  # (SPF regner med, hvor længe siden hukommelsen skiftede: samme tidspunkt i begge)
                    ts = nu.timestamp() - tider[e]
                    for x in (e, huk[e]):
                        a = hass.states.get(x).attributes if hass.states.get(x) else graenser.get(x, {})
                        hass.states.async_remove(x); S(x, v, a, timestamp=ts)
                    continue
                S(e, v, graenser.get(e, {})); S(huk[e], v, hass.states.get(huk[e]).attributes)
                if huk[e].endswith('skrivninger'):  # (input_number.increment tæller fra hjælperens egen værdi, ikke tilstanden)
                    await hass.services.async_call('input_number', 'set_value', {'entity_id': huk[e], 'value': float(v)}, blocking=True)
            for e, v in faelles.items():
                S(e, v)
            S('sensor.emhass_maalekilde', 'Deye', maalekilde)
            if mappe == 'growatt':  # (1.1.9: "Wattlas slog AC charging til" fandtes ikke i YAML'en – fra i begge; selve flaget: test_growatt_119)
                S('switch.wattlas_growatt_ac_sat', 'off')
                S('text.wattlas_growatt_eget_loft', '')  # (1.1.17: dit eget loft huskes – test_growatt_hvil)
            await hass.async_block_till_done()

        async def koer(hvad):
            await gendan(); kald.clear()
            hass.data.pop('wattlas_ordrer', None)  # (1.1.11: Growatt husker sin egen ordre i 10 min – runderne her er uafhængige; se test_growatt_forsinket)
            hass.data.pop('wattlas_growatt_hvil_fejl', None)
            hass.data.pop('wattlas_growatt_sol', None)  # (1.1.17: dødzonen – se test_growatt_hvil)
            await hvad()
            await hass.async_block_till_done()
            return list(kald), se(), {e: hass.states.get(huk[e]).state for e in huk}, {e: hass.states.get(e).state for e in huk}

        with mock.patch.object(dt_util, 'now', lambda time_zone=None: nu):
            svarer[0] = rnd.random() < .9
            for aid_, f, *_ in K(hass).automationer():
                y = await koer(lambda: hass.services.async_call('automation', 'trigger', {'entity_id': aid(aid_), 'skip_condition': False}, blocking=True))
                async def python(f=f):  # (som løberen: en fejl stopper kørslen – som i automationen, der også stopper ved fejlen)
                    try:
                        await f()
                    except Exception:  # noqa: BLE001
                        pass
                p = await koer(python)
                if mappe == 'growatt_spf' and aid_ == 'wattlas_spf_styring' and spf_stop():
                    # bevidst forskel (fund 6): kan styringen ikke køre (en måling mangler), stopper Python alligevel Wattlas' netladning – én
                    # skrivning, og tilstanden er så "gem". YAML'en gjorde intet
                    th, sk, ld = KS.Kanal.h(K, 'tilstand_nu'), KS.Kanal.h(K, 'skrivninger'), 'sensor.min_spf_lader'
                    assert y[0] == [] and p[0] == [('mqtt', 'publish', 'solar_assistant/inverter_1/charger_source_priority/set', 'Solar only')], (runde, y[0], p[0])
                    assert {**y[1], **({ld: 'Solar only'} if svarer[0] else {})} == p[1], (runde, y[1], p[1])
                    assert {**y[2], th: 'gem', sk: str(float(y[2][sk]) + 1)} == p[3], (runde, y[2], p[3])
                    n['spf_stop'] = n.get('spf_stop', 0) + 1
                    if KS.tal(tilst.get('sensor.min_spf_soc'), -1) < 0:  # (SOC stadig ukendt) – næste kørsel sender intet: én skrivning
                        kald.clear(); await python(); await hass.async_block_till_done()
                        assert kald == [], (runde, 'SPF-stop: kun én skrivning', kald)
                        n['spf_stop_igen'] = n.get('spf_stop_igen', 0) + 1
                    continue
                fs = 'switch.wattlas_sonnen_fjern_styret'
                if mappe == 'sonnen' and aid_ == 'wattlas_sonnen_styring' and p[0] == [] and p[3][fs] == 'off' and y[2][fs] == 'on' \
                        and attr.get('sensor.min_sonnen_status', {}).get('OperatingMode') == 1:
                    # bevidst forskel (1.1.9, review): status 1 ved overtagelsen huskes først, når statussen er læst mindst 10 s efter, at Wattlas
                    # sidst slap (kan være Wattlas' egen netladning). YAML'en huskede selvforbrug med det samme
                    n['sonnen_venter'] = n.get('sonnen_venter', 0) + 1
                    continue
                ac = tilst.get('select.min_growatt_vpp_allow_ac_charging')
                if mappe == 'growatt' and aid_ == 'wattlas_growatt_styring' and ac not in ('Enabled', 'Disabled') and p[0] == [] \
                        and ('select', 'select_option', 'select.min_growatt_vpp_allow_ac_charging', 'Enabled') in y[0]:
                    # bevidst forskel (1.1.9, HACS-review): kan din egen VPP Allow AC charging ikke læses (ukendt/utilgængelig/andet), lader
                    # Python ikke fra nettet og skriver intet – den kan ikke sættes tilbage bagefter. YAML'en slog den til
                    n['growatt_ac_ukendt'] = n.get('growatt_ac_ukendt', 0) + 1
                    continue
                if mappe == 'sonnen' and y[0] and p[0] and y[0][:-1] == p[0][:-1] and y[0][-1] == ('sonnen', 'mode', None, 2) \
                        and p[0][-1] == ('sonnen', 'mode', None, 1) and int(KS.tal(yhuk.get(KS.Kanal.h(K, 'egen_driftstilstand')), 0)) == 1:
                    # bevidst forskel (1.1.9, HACS-review): din huskede manual mode (1) sættes tilbage. YAML'en gav selvforbrug (2)
                    p = (y[0], *p[1:]); n['sonnen_manuel'] = n.get('sonnen_manuel', 0) + 1
                if mappe == 'sonnen' and p[0] and p[0][-1][:2] == ('sonnen', 'mode') and p[0][:-1] == y[0]:
                    # bevidst forskel (audit 4/12 A1): slippet sender altid din egen driftstilstand – statussen kan være op til 5 s gammel.
                    # YAML'en sendte den kun, når statussen viste en anden
                    p = (y[0], *p[1:]); n['sonnen_altid_mode'] = n.get('sonnen_altid_mode', 0) + 1
                tid10 = ('number', 'set_value', 'number.min_growatt_vpp_time', 10.0)
                if mappe == 'growatt' and y[0] and y[0][-1] == ('select', 'select_option', 'select.min_growatt_vpp_remote_control', 'Enabled') and p[0][-1:] == [tid10]:
                    # bevidst forskel (1.1.11): tiden skrives igen, lige efter fjernstyringen er slået til. YAML'en ventede til næste minut
                    p = (p[0][:-1], *p[1:]); n['growatt_tid_igen'] = n.get('growatt_tid_igen', 0) + 1
                af = [('select', 'select_option', 'select.min_growatt_vpp_remote_control', 'Disabled'), ('number', 'set_value', 'number.min_growatt_vpp_power', 0.0)]
                if mappe == 'growatt' and p[0][:2] == af and y[0][:2] == af[::-1]:
                    # bevidst forskel (1.1.18): fjernstyringen slås fra, før VPP Power sættes til 0 (0 % med fjernstyringen til er Grid First)
                    p = (y[0][:2] + p[0][2:], *p[1:]); n['growatt_fra_foerst'] = n.get('growatt_fra_foerst', 0) + 1
                pw0 = ('number', 'set_value', 'number.min_growatt_vpp_power', 0.0)
                if mappe == 'growatt' and p[0][:1] == [pw0] and (*pw0[:3], 1.0) in p[0] and float(tilst['number.min_growatt_vpp_power']) < 0:
                    p = (p[0][1:], *p[1:]); n['growatt_salg_stop'] = n.get('growatt_salg_stop', 0) + 1  # bevidst forskel (1.1.18): et salg stoppes, før loftet skrives
                hv = {'number.min_growatt_vpp_power': 1.0, 'number.min_growatt_vpp_ac_charge_max_power_2': .2, 'select.min_growatt_vpp_allow_ac_charging': 'Enabled'}
                if mappe == 'growatt' and any(x[2:] in (('number.min_growatt_vpp_power', 1.0), ('number.min_growatt_vpp_ac_charge_max_power_2', .2)) for x in p[0]):
                    # bevidst forskel (1.1.17): hvil = 1 % med et loft på 0,2 kW og lov til at lade fra nettet. YAML'en satte 0 %, og så aflader
                    # inverteren. Fejler skrivningen af loftet eller loven, holdes der med 0 % som før. Alt andet (nedtællingen, fjernstyringen, flagene) er ens – og kun, hvor YAML'en også hviler
                    uden = lambda k: [x for x in k if x[2] not in hv]  # noqa: E731
                    pw = [x[3] for x in y[0] if x[2] == 'number.min_growatt_vpp_power'] or [float(tilst['number.min_growatt_vpp_power'])]
                    assert pw == [0] and uden(y[0]) == uden(p[0]) and all(
                        x[3] == (hv[x[2]] if svarer[0] or x[2] != 'number.min_growatt_vpp_power' else 0) for x in p[0] if x[2] in hv), (runde, y[0], p[0], tilst)
                    if svarer[0]:
                        assert {k: v if isinstance(v, str) else float(p[1][k]) for k, v in hv.items()} | {'x': p[1]['select.min_growatt_vpp_allow_ac_charging']} \
                            == {**hv, 'x': 'Enabled'}, (runde, p[1])
                    assert {k: v for k, v in y[1].items() if k not in hv} == {k: v for k, v in p[1].items() if k not in hv}, (runde, y[1], p[1])
                    assert y[2] == p[3], (runde, y[2], p[3])
                    n['growatt_hvil'] = n.get('growatt_hvil', 0) + 1; n['kald'] += 1; n['ens'] += 1; n['gem'] += 1
                    continue
                # hukommelsen: YAML'ens hjælpere (y[2]) skal ende som Python's (p[3])
                assert (y[0], y[1], y[2]) == (p[0], p[1], p[3]),(mappe, runde, aid_, nu.hour, {'yaml': y[:3], 'python': (p[0], p[1], p[3])}, tilst, attr, yhuk, faelles)
                n['kald'] += bool(p[0]); n['ens'] += 1
                n[art(p[0])] += 1
            # mellemleddene: tilstand og tilgængelighed (fra den gendannede tilstand) og en tilfældig handling
            await gendan()

            def ml(u, suf):
                s = hass.states.get(f'{dom(u)}.{u}{suf}')
                if s.state == 'unavailable':
                    return ('unavailable',)
                return (s.state, *(round(float(s.attributes[k]), 6) for k in ('min', 'max', 'step') if k in s.attributes), s.attributes.get('unit_of_measurement'))
            for u in M.NAVNE:
                # (bevidst forskel: forsvinder en inverter-entitet helt, opdager skabelonen det ikke altid – Python læser den ved hver visning)
                if ml(u, '') == ('unavailable',) and any(tilst.get(k.N(e) if (k := K(hass)) else e) is None for e in K.KILDER):
                    continue
                assert ml(u, '_y') == ml(u, ''), (mappe, runde, u, ml(u, '_y'), ml(u, ''), tilst, yhuk, faelles)
            u = rnd.choice(list(M.NAVNE)) if rnd.random() < .5 else rnd.choice(('wattlas_netladning', 'wattlas_solsalg'))  # (de, der rører inverteren)
            tj, extra = (vaelg('turn_on', 'turn_off'), {}) if dom(u) == 'switch' else ('set_value', {'value': vaelg(0, 5, 45, 3000, 3001, 99)})
            res = {}
            for suf in ('_y', ''):
                async def handling():
                    res[suf + 'foer'] = ml(u, suf)
                    try:
                        await hass.services.async_call(dom(u), tj, {'entity_id': f'{dom(u)}.{u}{suf}', **extra}, blocking=True)
                        res[suf + 'r'] = 'ok'
                    except Exception as e:  # noqa: BLE001 (fx en værdi uden for min/maks: afvises i begge)
                        res[suf + 'r'] = 'afvist'; res[suf + 'fejl'] = repr(e)
                r = await koer(handling)
                res[suf] = (res[suf + 'r'], r[0], r[1], r[2] if suf == '_y' else r[3])
            # (samme bevidste forskel som ovenfor: en helt forsvundet inverter-entitet – Python's mellemled er utilgængeligt, skabelonen ikke altid)
            # bevidst forskel (audit 3/12 A4): Sonnens "netladning til" sender driftstilstanden (1) kun, når batteriet ikke allerede står i den
            # (setpointet sendes stadig); YAML'en sendte den ved hver regulering
            if mappe == 'sonnen' and u == 'wattlas_netladning' and tj == 'turn_on' and tilst.get(K.STATUS) is not None                     and attr.get(K.STATUS, {}).get('OperatingMode') == 1 and ('sonnen', 'mode', None, 1) in res['_y'][1]:
                res['_y'] = (res['_y'][0], [x for x in res['_y'][1] if x != ('sonnen', 'mode', None, 1)], *res['_y'][2:])
                n['sonnen_allerede_til'] = n.get('sonnen_allerede_til', 0) + 1
            # bevidst forskel (audit 6/12 fund 2): Sonnens "netladning til" afvises, før Wattlas har overtaget batteriet (flaget fra) – YAML'en
            # satte manual mode og setpointet uden flaget (nødstoppets slip var så tom, og manual mode blev husket som din egen)
            if (mappe == 'sonnen' and u == 'wattlas_netladning' and tj == 'turn_on' and res['foer'] != ('unavailable',)
                    and yhuk.get(KS.Kanal.h(K, 'fjern_styret')) != 'on'):
                assert res[''][0] == 'afvist' and res[''][1] == [], (runde, res)
                n['sonnen_uden_flag'] = n.get('sonnen_uden_flag', 0) + 1
            elif not (res['foer'] == ('unavailable',) and any(tilst.get(K(hass).N(x)) is None for x in K.KILDER)):
                assert res['_y'] == res[''], (mappe, runde, u, tj, extra, res['_yfoer'], res['foer'], res, faelles)
            n['handling'] += res[''][0] == 'ok'
            # strømgrænserne
            if graense is None:
                pass
            else:
              yg = await koer(lambda: hass.services.async_call('automation', 'trigger', {'entity_id': aid(f'wattlas_{K.K}_stroemgraenser')}, blocking=True))
              pg = await koer(lambda: KS.stroemgraenser(hass))
              assert yg[1] == pg[1], (mappe, runde, 'strømgrænser', yg[1], pg[1], faelles)
              n['graense'] += yg[1] != {**se(), **{a: faelles[a] for a in maks_a}}
            # nødstoppets slip (fra Python's hukommelse): kaldene får inverteren tilbage – tjekket er sandt bagefter, hvis inverteren svarer
            await gendan()
            k = K(hass)
            slip, tjek, mild = k.slip()
            from homeassistant.helpers.template import Template
            async def afspil():
                kald.clear()
                for dm_, tj_, data, *hvis in slip:
                    if not hvis or Template(hvis[0], hass).async_render():
                        if dm_ == 'wattlas_sonnen':
                            await http(None, tj_, data['sti'], data.get('data'))
                            continue
                        await hass.services.async_call(dm_, tj_, data, blocking=True)
                await hass.async_block_till_done()
                return list(kald)
            foerste = await afspil()
            n['slip'] += bool(foerste)
            # (et tryk i fremtiden – kun for at prøve Sofars timeout-regel – kan ikke ske i drift: Solis' "sendt" sammenligner tidspunkter)
            if svarer[0] and all(v not in (None, 'unknown', 'unavailable', 'x') for e, v in tilst.items() if e.split('.')[0] in ('select', 'number')) and all(v not in (None, 'unavailable') for e, v in tilst.items() if e.startswith('button.')) and all(v not in (None, 'unknown', 'unavailable', 'x') for e, v in tilst.items() if e.endswith(('_output', '_lader', '_netstroem')))                     and not (mappe == 'solis' and '2030-01-01T00:00:00+00:00' in tilst.values())                     and not (mappe == 'sonnen' and (tilst.get('sensor.min_sonnen_status') == 'unavailable'
                                                    or not isinstance(attr.get('sensor.min_sonnen_status', {}).get('OperatingMode'), int))):
                # stubben afspiller hvert minut, til tjekket holder: en ny afspilning må intet sende (Sofar: ville forny Passive-timeouten)
                # (Huaweis salgsloft kan ikke læses tilbage, så det har intet "hvis": stubben sender det kun, til det er gået igennem – test_noedstop_stub 18)
                igen = [x for x in await afspil() if x[1] != 'set_maximum_feed_grid_power']
                if mappe == 'sonnen' and 'EM_OperatingMode=1' in str(slip):
                    # (1.1.9: din manual mode (1) kan ikke skelnes fra Wattlas' netladning – setpointene ryddes igen (0 W, ingen flash); tjekket
                    # holder efter første afspilning, så stubben stopper)
                    igen = [x for x in igen if x[1:3] not in (('lad', None), ('aflad', None)) or x[3] != 0]
                    assert Template(tjek, hass).async_render() is True, (runde, 'sonnen manuel: tjekket holder')
                assert igen == [], (mappe, runde, 'slip igen', slip, foerste, kald, tilst, yhuk)
                if getattr(K, 'TILSTAND', None):  # (Sofar: inverterens egen timeout går tilbage til den tidligere tilstand)
                    S(K.TILSTAND, 'Self Use')
                assert Template(tjek, hass).async_render() is True, (mappe, runde, 'slip', slip, tjek, foerste, tilst, yhuk)
            assert Template(mild, hass).async_render() in (True, False)
    await hass.async_stop(force=True)
    # (Sonnens styring sender kun ved overtagelse og tilbagelevering; netladningen er mellemleddets – den tæller under "handling")
    sonnen = mappe == 'sonnen'
    assert n['kald'] > runder / (8 if sonnen else 4) and n['handling'] > runder / 10 and (n['lad'] or sonnen) and n['gem'] and n['fri']         and (n['graense'] or graense is None) and n['slip'] and (mappe != 'growatt_spf' or n.get('spf_stop_igen'))         and (mappe != 'sonnen' or n.get('sonnen_allerede_til')), n
    print(f'{mappe}: styring, mellemled, strømgrænser og slip i Python = YAML ({runder} runder, {n}): OK')


async def main():
    runder = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    for mappe in (sys.argv[2].split(',') if len(sys.argv) > 2 else [m for m in KS.KANALER if m != 'growatt_sph']):
        await kanal(mappe, runder)


asyncio.run(main())
