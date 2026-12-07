# Omskrivningen fase 7: Deye-familiens og SunMates egne sensorer i Python (kanal_sensorer.py) = skabelonerne i kanalens YAML fra før
# flytningen (tests/tvilling/kanaler_skriv/<kanal>.yaml), med brugerens egne prefixer. Tilfældige tilstande hos inverteren (tal, −0, tekst,
# nan/inf, unknown/unavailable, manglende entiteter, gamle og friske meldinger) gennem HA's egne skabeloner og Python: tilstand,
# tilgængelighed og kilder skal være ens. Kør: python tests/test_kanal_sensorer.py
import asyncio, random
from datetime import timedelta
import yaml
from tvillingtest import REPO, ny_hass, sammenlign
from custom_components.wattlas import installer, kanal_sensorer as KS
from custom_components.wattlas.strompris import Laeser
from homeassistant.util import dt as dt_util


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
PREFIX = {'deye_solarman': {'min_inverter': 'deye_m'}, 'deye_parallel': {'min_inverter': 'deye_m', 'min_slave': 'deye_s'},
          'deye_esphome': {'min_inverter': 'sun12k'}, 'sunmate': {'min_sunmate': 'sm1'}, 'growatt': {'min_growatt': 'mod_10k'},
          'huawei': {'min_huawei': 'inv', 'min_luna': 'bat', 'min_hmaaler': 'maal'},
          'huawei_emma': {'min_huawei': 'inv', 'min_luna': 'bat', 'min_hmaaler': 'maal', 'min_emma': 'emma'},
          'sofar': {'min_sofar': 'hyd'}, 'solax': {'min_solax': 'x3'}, 'solis': {'min_solis': 's6'}, 'growatt_spf': {'min_spf': 'spf'},
          'sonnen': {'min_sonnen': 'min_sonnen'}}  # (Sonnens prefix er fast)


def skabeloner(mappe):
    tekst = (REPO / f'tests/tvilling/kanaler_skriv/{mappe}.yaml').read_text(encoding='utf-8')
    for p, ny in PREFIX[mappe].items():
        tekst = installer._erstat(tekst, p, ny)
    d = yaml.load(tekst, L_)
    return {s['unique_id']: (k, s) for b in d['template'] if 'triggers' not in b for k in ('sensor', 'binary_sensor') for s in (b.get(k) or [])}


async def main():
    hass = await ny_hass()
    KS._inv2 = lambda h: None  # (ingen opsætning i testen; inverter 2 prøves for sig)
    rnd = random.Random(7)
    v = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    i_alt = 0
    for mappe, erst in PREFIX.items():
        alle = {u: x for u, x in skabeloner(mappe).items() if u not in KS.BLIVER.get(mappe, ())}  # (BLIVER: bevidst stadig YAML)
        assert sorted(alle) == sorted(KS.SPEC[mappe]), (mappe, set(alle) ^ set(KS.SPEC[mappe]))
        mine = [b for b in KS.SENSORER if b.noegle in alle]
        for b in mine:  # navn, enhed og klasser som skabelonen
            k, g = alle[b.noegle]
            assert (b.domaene, b.navn, b.ikon, b.enhed, b.device_class, b.state_class) == (
                k, g['name'], g.get('icon'), g.get('unit_of_measurement'), g.get('device_class'), g.get('state_class')), (mappe, b.noegle)
            assert b.minut or 'now()' not in g['state'], (mappe, b.noegle, 'bruger now(): skal genberegnes hvert minut')
        if mappe in ('sunmate', 'deye_esphome'):  # bevidst forskel (issue #5; ESPHome 1.1.1): forbindelsen følger målekildens hjerteslag, ikke statussens meldetid – prøves nedenfor
            alle = {u: x for u, x in alle.items() if u != 'wattlas_forbindelse'}
            mine = [b for b in mine if b.noegle != 'wattlas_forbindelse']
        KS._mappe = lambda h, m=mappe: m
        N = lambda e, erst=erst: [e := installer._erstat(e, p, ny) for p, ny in erst.items()][-1]  # noqa: E731
        KS._navngiver = lambda h, N=N: N
        kilder = sorted({N(e) for _f, k in KS.SPEC[mappe].values() for e in k})
        for e in kilder:
            hass.states.async_remove(e)

        def tilfaeldig():
            nu[0] = ur() + timedelta(seconds=v(-30, 0, 100, 299, 301, 900))  # (skabelonens now() – meldingerne er "lige nu")
            for e in kilder:
                if rnd.random() < .5:  # (kun nogle ændres hver runde: gamle meldinger bliver stående)
                    continue
                dom = e.split('.')[0]
                x = (v('Disabled', 'Grid', 'General', 'Enabled', 'Enabled', 'maximise_self_consumption', 'maximum_self_consumption', 'third_party_dispatch',
                       'unknown', 'unavailable', '') if dom == 'select' else
                     v('on', 'off', 'unknown', 'unavailable') if dom in ('switch', 'binary_sensor') else
                     v('12.5', '-0', '-0.0', '-3.2', '0', '7', '2', '2.0', '1e3', '7499', '3000', '1', '0.5', 'x', 'nan', 'inf', '-inf', 'unknown', 'unavailable', 'Normal', ''))
                if rnd.random() < .12:
                    hass.states.async_remove(e)
                elif e in ('sensor.min_sonnen_status', 'sensor.min_sonnen_konfiguration'):  # (Sonnen: batteriets tal er egenskaber)
                    a = {k: v(1500, -2400, 0, -0.0, '12.5', 'x', None, 52.0) for k in ('Production_W', 'GridFeedIn_W', 'Pac_total_W', 'Ubat',
                                                                                     'OperatingMode', 'IC_InverterMaxPower_w')}
                    hass.states.async_set(e, x, {k: y for k, y in a.items() if y is not None}, force_update=True)
                else:
                    hass.states.async_set(e, x, {'max': v(5000, 7499, 12000, '9000', 'x', None)} if dom == 'number' and rnd.random() < .7 else {},
                                          force_update=True)  # (Huaweis maks. effekt er egenskaben "max")
        ens, udfald = sammenlign(hass, alle, mine, Laeser, tilfaeldig, 600, uden={'sensor.sun12k_pv'})
        if mappe in KS.INV2:  # AC-koblet inverter 2: lægges til sidst i solproduktionen (som installeren før skrev i kanalens YAML)
            sol = dict(alle['emhass_solproduktion_samlet'][1])
            assert sol['state'].endswith(") | round(0) }}"), sol['state']
            sol['state'] = sol['state'][:-len(") | round(0) }}")] + " + [0, states('sensor.sma_power') | float(0)] | max) | round(0) }}"
            KS._inv2 = lambda h: 'sensor.sma_power'
            kilder.append('sensor.sma_power')
            b_sol = [b for b in mine if b.noegle == 'emhass_solproduktion_samlet']
            e2, u2 = sammenlign(hass, {'emhass_solproduktion_samlet': ('sensor', sol)}, b_sol, Laeser, tilfaeldig, 300)
            assert len(u2['emhass_solproduktion_samlet']) > 8 and any(int(x) >= 1000 for x in u2['emhass_solproduktion_samlet'] if x.isdigit()), u2
            # audit 6/12 fund 13: en inverter 2, der melder i kW, regnes om til W (før: 3,2 kW blev til 3 W)
            hass.states.async_set('sensor.sma_power', '3.2', {'unit_of_measurement': 'W'}); w = b_sol[0].beregn(Laeser(hass))[0]
            hass.states.async_set('sensor.sma_power', '3.2', {'unit_of_measurement': 'kW'}); kw = b_sol[0].beregn(Laeser(hass))[0]
            hass.states.async_set('sensor.sma_power', '-3.2', {'unit_of_measurement': 'kW'}); neg = b_sol[0].beregn(Laeser(hass))[0]
            assert 3196 <= kw - w <= 3198 and neg <= w, (mappe, 'inverter 2 i kW', w, kw, neg)
            kilder.remove('sensor.sma_power')
            KS._inv2 = lambda h: None
            i_alt += e2
        smal = {k: sorted(u) for k, u in udfald.items() if len(u) < 2}
        assert not smal, (mappe, 'hver sensor skal have set flere udfald', smal)
        i_alt += ens
        # opsætningens tjek: samme navne som skabelonerne (pv0–pv9 var en søgning; skabelonens "pv[0-9]" gav et forkert navn)
        gl = set(installer.re.findall(r"\b(?:sensor|binary_sensor|switch|number|select|button)\.min_[a-z]+_[a-z0-9_]+",
                                      str([g for _k, g in skabeloner_raa(mappe).values()]) + str(taellere_raa(mappe)))) - {'sensor.min_inverter_pv'}
        assert gl == set(KS.navne(mappe)), (mappe, gl ^ set(KS.navne(mappe)))
        kanal = next(k for k, (m, _p) in installer.KANALER.items() if m == mappe)
        std = installer.KANALER[kanal][1]
        tjek = installer.entiteter_i_kanal(kanal, erst[std], {p: ny for p, ny in erst.items() if p != std})
        assert {N(e) for e in KS.navne(mappe)} <= set(tjek), (mappe, 'opsætningens tjek skal kende sensorernes kilder', {N(e) for e in KS.navne(mappe)} - set(tjek))
    dt_util.now = ur
    # SunMate (issue #5): statussen er altid "Normal" og meldes aldrig igen (ESPHome melder kun ved ændring). Forbundet = statussen har en
    # værdi, og målekildens SunMate-hjerteslag (nyeste melding af de hurtige målinger) er højst 5 min gammelt
    f, kl = KS.SPEC['sunmate']['wattlas_forbindelse']
    assert 'sensor.emhass_maalekilde' in kl and 'sensor.min_sunmate_inverter_status' in kl, kl
    t0 = dt_util.now().timestamp()
    hass.states.async_set('sensor.min_sunmate_inverter_status', 'Normal', {}, timestamp=t0 - 3600)
    for hb, st, ventet in ((t0 - 10, 'Normal', True), (t0 - 299, 'Normal', True), (t0 - 400, 'Normal', False), (None, 'Normal', False),
                           (t0 - 10, 'unavailable', False)):
        hass.states.async_set('sensor.min_sunmate_inverter_status', st, {}, timestamp=t0 - 3600)
        hass.states.async_set('sensor.emhass_maalekilde', 'SunMate', {} if hb is None else {'sunmate_heartbeat': hb})
        assert f(Laeser(hass, None, None), lambda e: e)[0] is ventet, (hb, st, ventet)
    print('SunMate: forbindelsen følger målekildens hjerteslag (issue #5): OK')
    # Deye via ESPHome (1.1.1): samme – running_status "Normal" meldes ikke igen uden force_update
    f, kl = KS.SPEC['deye_esphome']['wattlas_forbindelse']
    assert 'sensor.emhass_maalekilde' in kl and 'sensor.min_inverter_running_status' in kl, kl
    for hb, st, ventet in ((t0 - 10, 'Normal', True), (t0 - 299, 'Normal', True), (t0 - 400, 'Normal', False), (None, 'Normal', False),
                           (t0 - 10, 'unavailable', False)):
        hass.states.async_set('sensor.min_inverter_running_status', st, {}, timestamp=t0 - 3600)
        hass.states.async_set('sensor.emhass_maalekilde', 'ESPHome', {} if hb is None else {'solarman_heartbeat': hb})
        assert f(Laeser(hass, None, None), lambda e: e)[0] is ventet, (hb, st, ventet)
    print('ESPHome: forbindelsen følger målekildens hjerteslag (1.1.1): OK')
    # registreringen flyttes kun for den installerede kanals flyttede sensorer: for en anden kanal kører skabelonen stadig (og er måske
    # endnu ikke indlæst, når Wattlas starter) – fik Wattlas dens registrering, blev skabelonen til "_2"
    from homeassistant.helpers import entity_registry as er
    from custom_components.wattlas.kerne import _fra_skabeloner
    from custom_components.wattlas import sensor as SEN
    for e in list(hass.states.async_entity_ids()):
        hass.states.async_remove(e)
    reg = er.async_get(hass)
    for dom, u in (('sensor', 'wattlas_maks_ladestroem'), ('binary_sensor', 'wattlas_forbindelse')):
        reg.async_get_or_create(dom, 'template', u, suggested_object_id=u)
    # YAML-tællerne: utility_meter registrerer "<unique_id>_single_tariff", integration sit unique_id
    um = reg.async_get_or_create('sensor', 'utility_meter', 'wattlas_i_dag_ladet_single_tariff', suggested_object_id='wattlas_i_dag_ladet')
    ig = reg.async_get_or_create('sensor', 'integration', 'wattlas_total_forbrug', suggested_object_id='wattlas_total_forbrug')
    uid = lambda x: x._attr_unique_id  # noqa: E731
    KS._mappe = lambda h: 'en_anden_kanal'  # (en kanal, hvis sensorer stadig er YAML)
    _fra_skabeloner(hass)
    assert reg.async_get_entity_id('sensor', 'template', 'wattlas_maks_ladestroem') == 'sensor.wattlas_maks_ladestroem', 'anden kanal: skabelonen beholder sin registrering'
    assert reg.async_get(um.entity_id).platform == 'utility_meter' and reg.async_get(ig.entity_id).platform == 'integration', 'anden kanal: tællerne røres ikke'
    assert not {uid(x) for x in SEN._nye(hass) + SEN._nye(hass, 'binary_sensor')} & set(KS.META), 'anden kanal: ingen af kanalens sensorer i Python'
    bs = {x.entity_id: x._kilde for x in SEN._nye(hass) if uid(x) in ('wattlas_total_batterisalg', 'wattlas_i_dag_batterisalg')}
    assert bs == {'sensor.wattlas_total_batterisalg': 'sensor.wattlas_batterisalg_effekt', 'sensor.wattlas_i_dag_batterisalg': 'sensor.wattlas_total_batterisalg'},         ('1.1.3: batteriets salg tælles på alle kanaler (egetforbruget af sol)', bs)
    KS._mappe = lambda h: 'deye_esphome'
    _fra_skabeloner(hass)
    for dom, u in (('sensor', 'wattlas_maks_ladestroem'), ('binary_sensor', 'wattlas_forbindelse')):
        assert reg.async_get(f'{dom}.{u}').platform == 'wattlas', (u, 'flyttet til Wattlas: historik og statistik fortsætter')
    e = reg.async_get(um.entity_id)  # samme registrering (id → den gemte sum gendannes), nu Wattlas' med det rigtige unique_id
    assert (e.platform, e.unique_id, e.id, e.entity_id) == ('wattlas', 'wattlas_i_dag_ladet', um.id, 'sensor.wattlas_i_dag_ladet'), e
    assert reg.async_get(ig.entity_id).platform == 'integration', 'ESPHome har ingen energitæller: SunMates røres ikke'
    mine = {uid(x) for x in SEN._nye(hass) + SEN._nye(hass, 'binary_sensor')} & set(KS.META)
    # (sensor.wattlas_total_forbrug er i testen optaget af SunMates integration-registrering: den venter, i stedet for at blive "_2")
    assert mine == (set(KS.SPEC['deye_esphome']) | set(KS.TAELLERE['deye_esphome'])) - {'wattlas_total_forbrug'}, ('ESPHome: skabeloner + tællere', mine)
    KS._mappe = lambda h: 'sunmate'
    # en YAML-tæller, der stadig kører (før genstarten): registreringen røres ikke, og Wattlas' tæller venter (ellers "_2")
    kb = reg.async_get_or_create('sensor', 'utility_meter', 'wattlas_i_dag_koebt_single_tariff', suggested_object_id='wattlas_i_dag_koebt')
    hass.states.async_set(kb.entity_id, '1.5')
    _fra_skabeloner(hass)
    assert reg.async_get(kb.entity_id).platform == 'utility_meter' and 'wattlas_i_dag_koebt' not in {uid(x) for x in SEN._nye(hass)}, 'kørende tæller: venter'
    hass.states.async_remove(kb.entity_id)
    # opdatering fra før 0.10.0: første opstart med de gamle pakker – tælleren står i YAML, men er endnu ikke tilføjet (ingen tilstand)
    hass.data[KS.INSTALLERET] = 'utility_meter:\n  wattlas_i_dag_koebt:\n    name: Wattlas købt i dag\n    unique_id: wattlas_i_dag_koebt\n'
    _fra_skabeloner(hass)
    assert reg.async_get(kb.entity_id).platform == 'utility_meter', 'står i de installerede pakker: kører – røres ikke'
    assert 'wattlas_i_dag_koebt' not in {uid(x) for x in KS.taellere(hass)}, '… og Wattlas’ tæller venter'
    hass.data[KS.INSTALLERET] = ''
    _fra_skabeloner(hass)
    assert reg.async_get(kb.entity_id).platform == 'wattlas', 'efter genstarten: flyttet'
    # et navn, brugeren selv har givet sensoren, bevares (kun et "_2"-navn rettes tilbage)
    reg.async_update_entity(kb.entity_id, new_entity_id='sensor.husets_koeb_i_dag')
    _fra_skabeloner(hass)
    assert reg.async_get_entity_id('sensor', 'wattlas', 'wattlas_i_dag_koebt') == 'sensor.husets_koeb_i_dag', 'brugerens eget navn'
    reg.async_update_entity('sensor.husets_koeb_i_dag', new_entity_id='sensor.wattlas_i_dag_koebt_2')
    _fra_skabeloner(hass)
    assert reg.async_get_entity_id('sensor', 'wattlas', 'wattlas_i_dag_koebt') == 'sensor.wattlas_i_dag_koebt', '"_2" får sit rigtige navn'
    e = reg.async_get(ig.entity_id)
    assert (e.platform, e.unique_id, e.id) == ('wattlas', 'wattlas_total_forbrug', ig.id), e
    assert {uid(x) for x in SEN._nye(hass)} >= set(KS.TAELLERE['sunmate']) and 'wattlas_total_forbrug' not in KS.SPEC['sunmate']
    # fund 9: SPF's MQTT-sensorer fra 0.8.0's YAML hører til MQTT-opsætningen (config entry) – HA flytter dem kun med new_config_entry_id.
    # De skal flyttes (samme registrering, uden MQTT's opsætning), og Wattlas' SpfMaaling skal få navnet – ellers styres SPF'en aldrig
    from homeassistant import config_entries
    from custom_components.wattlas import kanalstyring as KST
    ce = config_entries.ConfigEntry(version=1, minor_version=1, domain='mqtt', title='MQTT', data={}, options={}, source='user', unique_id='m',
                                    discovery_keys={}, subentries_data=None, disabled_by=config_entries.ConfigEntryDisabler.USER)  # (sættes ikke op)
    await hass.config_entries.async_add(ce)
    gl = reg.async_get_or_create('sensor', 'mqtt', 'min_spf_soc', suggested_object_id='min_spf_soc', config_entry=ce)
    # (to mere: en, HA alligevel ikke vil flytte – fjernes, så Wattlas' sensor får navnet – og en indlæst MQTT-sensor – røres ikke)
    afvist = reg.async_get_or_create('sensor', 'mqtt', 'min_spf_lader', suggested_object_id='min_spf_lader', config_entry=ce)
    indl = reg.async_get_or_create('sensor', 'mqtt', 'min_spf_output', suggested_object_id='min_spf_output', config_entry=ce)
    from homeassistant.helpers.entity import entity_sources
    entity_sources(hass)[indl.entity_id] = {'domain': 'mqtt', 'custom_component': False, 'config_entry': ce.entry_id}
    for x in (gl, afvist, indl):
        hass.states.async_set(x.entity_id, 'unavailable', {'restored': True})
    ur_flyt = reg.async_update_entity_platform

    def flyt(eid, *a, **k):
        if eid == afvist.entity_id:
            raise ValueError('afvist')
        return ur_flyt(eid, *a, **k)
    reg.async_update_entity_platform = flyt
    hass.data['wattlas_opsaetning'] = {'kanal': 'spf', 'prefix': 'min_spf'}
    KS._mappe = lambda h: 'growatt_spf'
    assert isinstance(KST.kanal(hass), KST.Spf)
    _fra_skabeloner(hass)
    e = reg.async_get('sensor.min_spf_soc')
    assert (e.platform, e.id, e.config_entry_id) == ('wattlas', gl.id, None), ('SPF: flyttet fra MQTT-opsætningen', e)
    assert reg.async_get(afvist.entity_id) is None, 'kan den ikke flyttes, fjernes den'
    assert reg.async_get(indl.entity_id).platform == 'mqtt', 'indlæst: røres ikke'
    nye = {x.entity_id for x in SEN._nye(hass)}
    assert {'sensor.min_spf_soc', 'sensor.min_spf_lader'} <= nye and 'sensor.min_spf_output' not in nye, ('SPF: Wattlas’ målinger får navnet', nye)
    print('SPF: de gamle MQTT-registreringer (med MQTT’s opsætning) flyttes til Wattlas (fund 9): OK')
    # audit 5/12 B2: Deyes produktion i alt = PV + GEN (valgfri). Under opstart har GEN-tælleren endnu ingen tilstand, men står i registret:
    # så er summen utilgængelig – ikke kun PV-delen (et fald over 10 % = nulstilling: statistikken talte hele tælleren igen)
    f = KS._solarman(False)['wattlas_total_produktion'][0]
    N = lambda e: e  # noqa: E731
    for e in list(hass.states.async_entity_ids()):
        hass.states.async_remove(e)
    hass.states.async_set('sensor.min_inverter_total_production', '4400')
    assert f(Laeser(hass, None, None), N)[2] and f(Laeser(hass, None, None), N)[0] == 4400, 'ingen GEN-tæller: kun PV'
    gen = reg.async_get_or_create('sensor', 'solarman', 'gen_total', suggested_object_id='min_inverter_microinverter_energy')
    assert gen.entity_id == 'sensor.min_inverter_microinverter_energy'
    assert not f(Laeser(hass, None, None), N)[2], 'B2: GEN registreret uden tilstand (opstart): utilgængelig'
    hass.states.async_set(gen.entity_id, '613')
    assert f(Laeser(hass, None, None), N)[:3:2] == (5013, True), 'GEN klar: summen'
    hass.states.async_remove(gen.entity_id); reg.async_update_entity(gen.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    assert f(Laeser(hass, None, None), N)[:3:2] == (4400, True), 'deaktiveret GEN tæller som 0'
    print('Audit 5/12 B2: en registreret GEN-tæller uden tilstand gør summen utilgængelig: OK')
    await hass.async_stop(force=True)
    print(f'Kanalernes egne sensorer i Python = skabelonerne ({len(PREFIX)} kanaler, {i_alt} sammenligninger, eget prefix): OK')


def skabeloner_raa(mappe):
    d = yaml.load((REPO / f'tests/tvilling/kanaler_skriv/{mappe}.yaml').read_text(encoding='utf-8'), L_)
    return {s['unique_id']: (k, s) for b in d['template'] if 'triggers' not in b for k in ('sensor', 'binary_sensor') for s in (b.get(k) or [])
            if s['unique_id'] not in KS.BLIVER.get(mappe, ())}


def taellere_raa(mappe):
    """HA's tællere i kanalens YAML: {unique_id: (art, kilde)}."""
    d = yaml.load((REPO / f'tests/tvilling/kanaler_skriv/{mappe}.yaml').read_text(encoding='utf-8'), L_)
    return ({m['unique_id']: ('dag', m['source']) for m in (d.get('utility_meter') or {}).values()}
            | {s['unique_id']: ('energi', s['source']) for s in d.get('sensor') or [] if s.get('platform') == 'integration'})


for _m in PREFIX:  # tællerne som data = kanalens YAML (art og kilde), og intet andet i den (cycle daily; left, k, round 2, 1 min)
    assert taellere_raa(_m) == KS.TAELLERE.get(_m, {}), (_m, taellere_raa(_m))
    _d = yaml.load((REPO / f'tests/tvilling/kanaler_skriv/{_m}.yaml').read_text(encoding='utf-8'), L_)
    assert all({k: v for k, v in m.items() if k not in ('name', 'unique_id', 'source')} == {'cycle': 'daily'} for m in (_d.get('utility_meter') or {}).values())
    assert all({k: v for k, v in s.items() if k not in ('name', 'unique_id', 'source')} == {'platform': 'integration', 'unit_prefix': 'k', 'round': 2,
               'method': 'left', 'max_sub_interval': {'minutes': 1}} for s in _d.get('sensor') or [])
# står tælleren i de installerede pakker? Også når YAML'en har den på én linje (SPF), og ikke for et navn, der blot begynder ens
_h = type('H', (), {'data': {KS.INSTALLERET: "sensor:\n  - {platform: integration, source: sensor.x, name: wattlas_total_ladet, unique_id: wattlas_total_ladet, round: 2}\n"
                                              "utility_meter:\n  wattlas_i_dag_koebt:\n    unique_id: wattlas_i_dag_koebt"}})()
assert KS.i_yaml(_h, 'wattlas_total_ladet') and KS.i_yaml(_h, 'wattlas_i_dag_koebt') and not KS.i_yaml(_h, 'wattlas_total_lad') and not KS.i_yaml(_h, 'wattlas_i_dag')
asyncio.run(main())
