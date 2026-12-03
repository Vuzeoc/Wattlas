# Fjernelse (og dermed kanalskift: fjern + tilføj) giver inverteren bevisligt tilbage – med en RIGTIG hass.config_entries.async_remove og
# falske inverter-entiteter (rigtige switch/select/number-entiteter, ingen falske tjenester). HA 2026.11 sletter opsætningen, FØR
# async_remove_entry kaldes (Fable-review 3/12 fund 2, 4 og 42): mellemleddene og kanalens styring skal alligevel nå inverteren, "har overtaget"
# og beskeden skal være sande, og en langsom inverter skal have skrevet færdig, før entiteterne fjernes. Kør: python tests/test_fjernelse.py
import asyncio, pathlib, shutil, sys, tempfile, types
if sys.platform == 'win32':  # Home Assistant importerer to moduler, der kun findes på Linux
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
import logging
from datetime import datetime, timedelta
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.components.number import NumberEntity
from homeassistant.components.select import SelectEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity_platform import EntityPlatform
from homeassistant.setup import async_setup_component

REPO = pathlib.Path(__file__).parent.parent
STYRING, OVERTAGET = 'switch.emhass_styring_aktiv', 'switch.emhass_har_overtaget'
TAL = {'batteri': {'batteri_kwh': 20, 'maks_ladeeffekt_w': 10000, 'maks_afladeeffekt_w': 10000, 'maks_ladestroem_a': 200,
                   'maks_afladestroem_a': 200, 'maks_netladestroem_a': 100, 'maks_netladeeffekt_w': 6000},
       'elnet': {'fase_graense_a': 16, 'import_graense_w': 11000, 'maks_netimport_w': 9000, 'maks_eksport_w': 6000},
       'netselskab': {'netselskab': 'manuel'},
       'priser': {'nettarif_lav': 0.1, 'nettarif_hoej': 0.3, 'nettarif_spids': 0.9, 'elafgift': 0.8}}


class Inverter:
    """Den falske inverter: svarer (eller ej), og viser en ny værdi først efter `forsinkelse` sekunder (en træg Solarman-logger)."""
    svarer, forsinkelse = True, 0.0

    async def skriv(self, ent, v):
        if not self.svarer:
            return  # (tager imod, men gør intet)
        if self.forsinkelse:
            await asyncio.sleep(self.forsinkelse)
        ent.v = v
        ent.async_write_ha_state()


INV = Inverter()


class FKontakt(SwitchEntity):
    def __init__(self, eid, v):
        self.entity_id, self.v, self._attr_unique_id, self._attr_should_poll = eid, v, eid, False

    @property
    def is_on(self):
        return self.v

    async def async_turn_on(self, **_k):
        await INV.skriv(self, True)

    async def async_turn_off(self, **_k):
        await INV.skriv(self, False)


class FValg(SelectEntity):
    def __init__(self, eid, v, valg):
        self.entity_id, self.v, self._attr_options, self._attr_unique_id, self._attr_should_poll = eid, v, valg, eid, False

    @property
    def current_option(self):
        return self.v

    async def async_select_option(self, option):
        await INV.skriv(self, option)


class FTal(NumberEntity):
    def __init__(self, eid, v, maks=100):
        self.entity_id, self.v, self._attr_native_max_value, self._attr_unique_id, self._attr_should_poll = eid, v, maks, eid, False
        self._attr_native_min_value, self._attr_native_step = 0, 1

    @property
    def native_value(self):
        return self.v

    async def async_set_native_value(self, value):
        await INV.skriv(self, value)


async def ny_hass():
    cfg = pathlib.Path(tempfile.mkdtemp())
    (cfg / 'configuration.yaml').write_text('homeassistant:\n', encoding='utf-8')
    shutil.copytree(REPO / 'custom_components', cfg / 'custom_components')
    hass = core.HomeAssistant(str(cfg))
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    hass.config.language = 'da'
    hass.config.skip_pip = True
    hass.config.components.add('repairs')
    hass.set_state(core.CoreState.running)
    t0 = datetime.now().astimezone().replace(minute=0, second=0, microsecond=0)
    hass.states.async_set('sensor.energi_data_service', '1.5', {'raw_today': []})
    hass.states.async_set('binary_sensor.workday_sensor', 'on')
    hass.states.async_set('sensor.helios_power_now', '0', {'forecast': [{'datetime': (t0 + timedelta(minutes=15 * i)).isoformat(), 'watts': 0} for i in range(96)]})
    hass.states.async_set('weather.test', 'sunny', {'temperature': 5})
    for d in ('switch', 'select', 'number'):
        assert await async_setup_component(hass, d, {})
    return hass


async def inverter(hass, ents):
    """Rigtige entiteter i HA's switch/select/number (deres tjenester er HA's egne)."""
    for d in ('switch', 'select', 'number'):
        plat = EntityPlatform(hass=hass, logger=logging.getLogger('falsk'), domain=d, platform_name='falsk', platform=None,
                              scan_interval=timedelta(seconds=30), entity_namespace=None)
        await plat.async_add_entities([e for e in ents if e.entity_id.startswith(d + '.')])
    await hass.async_block_till_done()


async def opsaet(hass, kanal, inverter_e):
    fm = hass.config_entries.flow
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': kanal})
    r = await fm.async_configure(r['flow_id'], {'inverter': inverter_e, 'inverter2': False})
    assert r['step_id'] == 'tjek', r
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    r = await fm.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5000', 'emhass_noegle': 'hemmelig123',
                                               'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    for t in ('batteri', 'elnet', 'netselskab', 'priser'):
        r = await fm.async_configure(r['flow_id'], {k: v for k, v in TAL[t].items() if not (kanal == 'growatt' and t == 'batteri' and k.endswith('_a'))})
    assert r['type'] == 'create_entry', r
    await hass.async_block_till_done()
    return hass.config_entries.async_entries('wattlas')[0]


async def til(hass, e, on=True):
    await hass.services.async_call('switch', 'turn_on' if on else 'turn_off', {'entity_id': e}, blocking=True)
    await hass.async_block_till_done()


async def overtag(hass):
    """Styringen til (genoptagelsen gør intet: Wattlas har ikke overtaget endnu, og spærren er nede), så "har overtaget" til."""
    assert hass.states.get('binary_sensor.wattlas_konfigureret').state != 'on'
    await til(hass, STYRING)
    await til(hass, OVERTAGET)
    assert hass.states.is_state(STYRING, 'on') and hass.states.is_state(OVERTAGET, 'on')


def issue(hass):
    i = ir.async_get(hass).async_get_issue('wattlas', 'fjernet')
    return i and i.translation_key


async def fjern(hass, entry):
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not hass.config_entries.async_entries('wattlas')
    assert 'wattlas_opsaetning' not in hass.data, 'kopien af opsætningen ryddes med fjernelsen (ellers styrer kanalen videre)'


def st(hass, e):
    return hass.states.get(e).state


async def deye(forsinkelse=0.0, loft=240):
    """Deye (mellemled) netlader med Wattlas' programmer, og Wattlas fjernes: netladningen fra, programmerne på reserven – på inverteren."""
    INV.svarer, INV.forsinkelse = True, 0.0
    hass = await ny_hass()
    p = 'mit_anlaeg'
    hass.states.async_set(f'sensor.{p}_pv_power', '0')
    await inverter(hass, [FKontakt(f'switch.{p}_battery_grid_charging', True), FKontakt(f'switch.{p}_export_surplus', True),
                          FTal(f'number.{p}_battery_grid_charging_current', 60),
                          *(FValg(f'select.{p}_program_{i}_charging', 'Grid', ['Disabled', 'Grid', 'Gen', 'Both']) for i in range(1, 7)),
                          *(FTal(f'number.{p}_program_{i}_soc', 90) for i in range(1, 7)),
                          *(FTal(f'number.{p}_program_{i}_power', 5000, 12000) for i in range(1, 7))])
    entry = await opsaet(hass, 'deye', f'sensor.{p}_pv_power')
    K, KO = sys.modules['custom_components.wattlas.kerne'], sys.modules['custom_components.wattlas.kontrol']
    K.VENT_S, KO.VENT_S, K.LOFT_S = 2, 2, loft  # (skaleret: 60 s og 15 s pr. tal)
    assert st(hass, 'switch.wattlas_netladning') == 'on' and st(hass, 'switch.emhass_netladning_p3') == 'on', 'mellemleddet viser inverteren'
    reserve = int(float(st(hass, 'number.wattlas_reserve')))
    await overtag(hass)
    INV.forsinkelse = forsinkelse

    async def oprydning():  # (minutskiftet midt i skrivningen: oprydningen ser netladningen fra og slukker "har overtaget" – fund 42 må ikke afhænge af det)
        while not (st(hass, f'switch.{p}_battery_grid_charging') == 'off' and all(st(hass, f'select.{p}_program_{i}_charging') == 'Disabled' for i in range(1, 7))):
            await asyncio.sleep(0.05)
        await KO.oprydning(hass)
    if loft < 240:  # loftet: et selvforbrug, der skriver længere end LOFT_S, giver "tjek inverteren" (uden minutskiftets oprydning)
        async def intet(_h):
            return None
        ur, KO.oprydning = KO.oprydning, intet
        await fjern(hass, entry)
        KO.oprydning = ur
        assert issue(hass) == 'fjernet_tjek', issue(hass)
        print('Deye, skrivningen varer længere end loftet: "tjek inverteren": OK')
        await hass.async_stop(force=True)
        return
    if forsinkelse:  # (spærren oppe som i drift: skrivningen er vogtet af spærren ELLER "har overtaget" – fund 21 er en anden portion)
        hass.states.async_set('binary_sensor.wattlas_konfigureret', 'on')
        hass.async_create_task(oprydning())
    await fjern(hass, entry)
    assert st(hass, f'switch.{p}_battery_grid_charging') == 'off', 'netladningen skal være slået fra på inverteren'
    assert all(st(hass, f'select.{p}_program_{i}_charging') == 'Disabled' for i in range(1, 7)), 'ingen programmer må lade fra nettet'
    socs = [st(hass, f'number.{p}_program_{i}_soc') for i in range(1, 7)]
    assert socs == [str(float(max(5, reserve)))] * 6, ('alle programmer på reserven – også med en træg inverter', socs)
    assert issue(hass) == 'fjernet', issue(hass)
    print(f'Deye{" (træg inverter)" if forsinkelse else ""}: givet tilbage på inverteren, beskeden "fjernet": OK')
    await hass.async_stop(force=True)


async def growatt(svarer=True, slip=None):
    """Growatt (styring i Python): Wattlas holder VPP-fjernstyringen og har stoppet salget – fjernelsen giver begge tilbage på inverteren."""
    INV.svarer, INV.forsinkelse = True, 0.0
    hass = await ny_hass()
    p = 'mod_10k'
    hass.states.async_set(f'sensor.{p}_battery_soc', '50')
    await inverter(hass, [FValg(f'select.{p}_vpp_remote_control', 'Disabled', ['Disabled', 'Enabled']), FTal(f'number.{p}_vpp_power', 0),
                          FTal(f'number.{p}_grid_export_limit', 80), FValg(f'select.{p}_limit_grid_export', 'Enabled', ['Disabled', 'Enabled']),
                          FTal(f'number.{p}_vpp_ac_charge_max_power_2', 0, 30), FValg(f'select.{p}_vpp_allow_ac_charging', 'Disabled', ['Disabled', 'Enabled']),
                          FTal(f'number.{p}_vpp_time', 0)])
    entry = await opsaet(hass, 'growatt', f'sensor.{p}_battery_soc')
    K, KO = sys.modules['custom_components.wattlas.kerne'], sys.modules['custom_components.wattlas.kontrol']
    KS = sys.modules['custom_components.wattlas.kanalstyring']
    K.VENT_S, KO.VENT_S, K.LOFT_S = 2, 2, 6
    assert 'wattlas_growatt_styring' in hass.data.get(KS.KOERERE, {}), 'Growatts styring er tilmeldt (ellers tester dette fund 35)'
    await overtag(hass)  # → styringen holder batteriet (VPP 0 %)
    await til(hass, 'switch.wattlas_solsalg', False)  # Wattlas stopper solsalget (eksportgrænse 0, din egen huskes)
    await asyncio.sleep(0.2); await hass.async_block_till_done()
    assert st(hass, f'select.{p}_vpp_remote_control') == 'Enabled' and st(hass, f'number.{p}_grid_export_limit') == '0.0', \
        (st(hass, f'select.{p}_vpp_remote_control'), st(hass, f'number.{p}_grid_export_limit'))
    k = KS.kanal(hass)
    assert not K._tilbage(hass, k, '{{ true }}'), 'et af kanalens flag står (fx Huaweis salgsloft, der ikke kan læses tilbage): ikke givet tilbage'
    INV.svarer = svarer
    if slip:  # kanalens tilbagelevering kan ikke regnes (slip rejser) eller tjekket kan ikke regnes: fjernelsen gennemføres, med "tjek inverteren"
        ur = KS.Growatt.slip
        KS.Growatt.slip = (lambda self: 1 / 0) if slip == 'rejser' else (lambda self: ([], '{{ 1 / 0 }}', '{{ 1 / 0 }}'))
        try:
            await fjern(hass, entry)
        finally:
            KS.Growatt.slip = ur
        assert issue(hass) == 'fjernet_tjek', (slip, issue(hass))
        print(f'Growatt, {slip}: fjernelsen gennemføres med "tjek inverteren": OK')
        await hass.async_stop(force=True)
        return
    await fjern(hass, entry)
    if svarer:
        assert st(hass, f'select.{p}_vpp_remote_control') == 'Disabled', 'Wattlas\' fjernstyring skal være slået fra på inverteren'
        assert st(hass, f'number.{p}_grid_export_limit') == '80.0', 'din egen eksportgrænse skal tilbage'
        assert issue(hass) == 'fjernet', issue(hass)
        print('Growatt: VPP slået fra og eksportgrænsen tilbage på inverteren, beskeden "fjernet": OK')
    else:
        assert issue(hass) == 'fjernet_tjek', ('inverteren tog ikke imod: brugeren skal tjekke den', issue(hass))
        print('Growatt uden svar: "tjek inverteren": OK')
    await hass.async_stop(force=True)


async def lader_deaktiveret(skygge=False):
    """Fable-review 3/12 fund 14 (og 13) med en RIGTIG deaktivering: Wattlas har stoppet laderen med 0 A (strøm-tallet er et rigtigt number, min 0)
    – deaktiveres Wattlas, kommer der ingen næste styring, så brugerens egne 13 A skal tilbage. I skygge har Wattlas intet sendt: intet skrives."""
    INV.svarer, INV.forsinkelse = True, 0.0
    hass = await ny_hass()
    p = 'mit_anlaeg'
    hass.states.async_set(f'sensor.{p}_pv_power', '0')
    hass.states.async_set('sensor.lader_w', '0', {'unit_of_measurement': 'W'})
    await inverter(hass, [FKontakt(f'switch.{p}_battery_grid_charging', False), FKontakt(f'switch.{p}_export_surplus', True),
                          FTal(f'number.{p}_battery_grid_charging_current', 60),
                          *(FValg(f'select.{p}_program_{i}_charging', 'Disabled', ['Disabled', 'Grid', 'Gen', 'Both']) for i in range(1, 7)),
                          *(FTal(f'number.{p}_program_{i}_soc', 90) for i in range(1, 7)),
                          *(FTal(f'number.{p}_program_{i}_power', 5000, 12000) for i in range(1, 7)), FTal('number.lader_a', 13, 32)])
    entry = await opsaet(hass, 'deye', f'sensor.{p}_pv_power')
    K, KO, L = (sys.modules[f'custom_components.wattlas.{m}'] for m in ('kerne', 'kontrol', 'lader'))
    K.VENT_S, KO.VENT_S, K.LOFT_S = 2, 2, 6
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'lader': {'slags': 'entiteter', 'effekt': 'sensor.lader_w', 'strom': 'number.lader_a',
                                                                                 'faser': 3, 'maks_a': 16, 'proevet': True, 'inde': True}})
    await L.aktiver(hass, entry)
    s = hass.data[L.NOEGLE]
    s.af[0](); s.af = s.af[1:]  # (styringens trin står stille: testen sætter selv det, et trin efterlader)
    if skygge:
        s.husk.sat, s.skygge = 16, True  # skygge + "lad nu": ordren vises kun, sendt er None
    else:
        await s.lader.lad(16, False); s.sendt = 16  # Wattlas har styret laderen (brugerens 13 A huskes) …
        await s.lader.stop(); s.sendt = 0  # … og stoppet den: tallet står på 0 A
        assert st(hass, 'number.lader_a') == '0.0'
    await hass.config_entries.async_set_disabled_by(entry.entry_id, config_entries.ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert float(st(hass, 'number.lader_a')) == 13, ('deaktiveret: laderen har brugerens egen strøm' + (' (skygge: intet skrevet)' if skygge else ''), st(hass, 'number.lader_a'))
    assert L.NOEGLE not in hass.data and L.EGEN not in hass.data
    print(f'Lader{" i skygge" if skygge else ""}, Wattlas deaktiveret: {"intet skrevet" if skygge else "brugerens strøm tilbage"}: OK')
    await hass.async_stop(force=True)


async def main(valg):
    for navn, k in (('deye', deye()), ('deye_traeg', deye(forsinkelse=0.3)),  # fund 42: 12 tal × 0,3 s > ventetiden (2 s)
                    ('deye_loft', deye(forsinkelse=1.0, loft=3)),
                    ('growatt', growatt()), ('growatt_uden_svar', growatt(svarer=False)),
                    ('growatt_slip_rejser', growatt(slip='rejser')), ('growatt_tjek_fejler', growatt(slip='tjek')),
                    ('lader_deaktiveret', lader_deaktiveret()), ('lader_skygge_deaktiveret', lader_deaktiveret(skygge=True))):
        if not valg or navn in valg:
            await k
        else:
            k.close()


if __name__ == '__main__':  # (test_vindue.py låner inverteren og opsætningen herfra)
    asyncio.run(main(sys.argv[1:]))  # (et eller flere navne: kun dem)
