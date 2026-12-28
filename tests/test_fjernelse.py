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
from homeassistant.components.button import ButtonEntity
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
    def __init__(self, eid, v, maks=100, mindst=0):
        self.entity_id, self.v, self._attr_native_max_value, self._attr_unique_id, self._attr_should_poll = eid, v, maks, eid, False
        self._attr_native_min_value, self._attr_native_step = mindst, 1

    @property
    def native_value(self):
        return self.v

    async def async_set_native_value(self, value):
        await INV.skriv(self, value)


class FKnap(ButtonEntity):
    def __init__(self, eid):
        self.entity_id, self._attr_unique_id, self._attr_should_poll = eid, eid, False

    async def async_press(self):
        pass  # (HA sætter selv knappens tilstand til tidspunktet for trykket)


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
    for d in ('switch', 'select', 'number', 'button'):
        assert await async_setup_component(hass, d, {})
    return hass


async def inverter(hass, ents):
    """Rigtige entiteter i HA's switch/select/number (deres tjenester er HA's egne)."""
    for d in ('switch', 'select', 'number', 'button'):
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
        r = await fm.async_configure(r['flow_id'], {k: v for k, v in TAL[t].items() if not (kanal in ('growatt', 'sofar') and t == 'batteri' and k.endswith('_a'))})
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
    # (1.1.2: den gemte reparation "styringen slået fra efter en nedgradering" ryddes med fjernelsen – ellers stod den for evigt, uden tekst)
    ir.async_create_issue(hass, 'wattlas', 'styring_fra_nedgradering', is_fixable=False, is_persistent=True, severity=ir.IssueSeverity.WARNING,
                          translation_key='styring_fra_nedgradering')
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not hass.config_entries.async_entries('wattlas')
    assert ir.async_get(hass).async_get_issue('wattlas', 'styring_fra_nedgradering') is None, 'fjernelsen rydder den gemte reparation om nedgraderingen'
    assert 'wattlas_opsaetning' not in hass.data, 'kopien af opsætningen ryddes med fjernelsen (ellers styrer kanalen videre)'


def st(hass, e):
    return hass.states.get(e).state


async def deye(forsinkelse=0.0, loft=240, ulaeselig=False):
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
    if forsinkelse:  # (spærren nede: skrivningen er kun vogtet af "har overtaget" – fund 21: oprydningen må ikke slukke det midt i selvforbruget)
        hass.async_create_task(oprydning())
    if ulaeselig:  # audit 6/12 fund 11: configuration.yaml kan ikke læses (gemt i en anden tegnkodning) – installeren kaster, men fjernelsen
        # gennemføres med kvitteringen, og de gemte reparationer ryddes (fjern() tjekker det)
        import os
        open(os.path.join(hass.config.config_dir, 'configuration.yaml'), 'wb').write('# køkken\nhomeassistant: {}\n'.encode('latin-1'))
    await fjern(hass, entry)
    assert st(hass, f'switch.{p}_battery_grid_charging') == 'off', 'netladningen skal være slået fra på inverteren'
    assert all(st(hass, f'select.{p}_program_{i}_charging') == 'Disabled' for i in range(1, 7)), 'ingen programmer må lade fra nettet'
    socs = [st(hass, f'number.{p}_program_{i}_soc') for i in range(1, 7)]
    assert socs == [str(float(max(5, reserve)))] * 6, ('alle programmer på reserven – også med en træg inverter', socs)
    assert issue(hass) == 'fjernet', issue(hass)
    print(f'Deye{" (træg inverter)" if forsinkelse else ""}{" (configuration.yaml kan ikke læses)" if ulaeselig else ""}: givet tilbage på inverteren, beskeden "fjernet": OK')
    await hass.async_stop(force=True)


async def sluk_foerst(loft=240, overtaget=True):
    """Audit 3/12 B1: brugeren slår styringen fra og fjerner Wattlas straks efter ("sluk, og slet så"). Fjernelsen skal også da vente på
    selvforbruget (træg inverter) – højst loftet – og uden overtagelse returnere straks."""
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
    K.VENT_S, KO.VENT_S, K.LOFT_S = 2, 2, loft
    reserve = int(float(st(hass, 'number.wattlas_reserve')))
    if overtaget:
        await overtag(hass)
    else:
        await til(hass, STYRING)
    INV.forsinkelse = 0.3 if loft == 240 else 1.0  # (12 tal × 0,3 s > ventetiden; med loftet: længere end loftet)
    async def intet(_h):
        return None
    ur, KO.oprydning = KO.oprydning, intet  # (intet minutskifte: oprydningen må ikke gøre arbejdet for fjernelsen)
    await hass.services.async_call('switch', 'turn_off', {'entity_id': STYRING}, blocking=False)  # (venter ikke på selvforbruget)
    await asyncio.sleep(0)
    t0 = asyncio.get_running_loop().time()
    try:
        await fjern(hass, entry)
    finally:
        KO.oprydning = ur
    varede = asyncio.get_running_loop().time() - t0
    if not overtaget:  # intet overtaget: intet at vente på
        assert varede < 1.5 and issue(hass) == 'fjernet', (varede, issue(hass))
        print('Slået fra og fjernet straks, intet overtaget: ingen ventetid: OK')
    elif loft < 240:
        assert issue(hass) == 'fjernet_tjek' and varede < loft + 4, ('loftet gælder stadig (uden: ca. 20 s skrivning)', varede, issue(hass))
        print('Slået fra og fjernet straks, skrivningen varer længere end loftet: "tjek inverteren" efter loftet: OK')
    else:
        assert st(hass, f'switch.{p}_battery_grid_charging') == 'off', 'netladningen skal være slået fra på inverteren'
        assert all(st(hass, f'select.{p}_program_{i}_charging') == 'Disabled' for i in range(1, 7)), 'ingen programmer må lade fra nettet'
        socs = [st(hass, f'number.{p}_program_{i}_soc') for i in range(1, 7)]
        assert socs == [str(float(max(5, reserve)))] * 6, ('alle programmer på reserven', socs)
        assert issue(hass) == 'fjernet', issue(hass)
        print('Slået fra og fjernet straks (træg inverter): fjernelsen venter på selvforbruget, givet tilbage: OK')
    await hass.async_stop(force=True)


async def sofar():
    """Audit 3/12 A1: Sofar (styring i Python, Passive Mode). Wattlas skifter aldrig selv tilstanden tilbage – inverterens egen timeout gør
    det inden for 10 min. Fjernelsen nøjes med kanalens flag (de frie tal er sendt, eksportgrænsen tilbage): ingen ventetid til loftet og
    ingen falsk "tjek inverteren"."""
    INV.svarer, INV.forsinkelse = True, 0.0
    hass = await ny_hass()
    p = 'hyd'
    hass.states.async_set(f'sensor.{p}_battery_capacity_total', '50')
    await inverter(hass, [FValg(f'select.{p}_energy_storage_mode', 'Self Use', ['Self Use', 'Passive Mode']),
                          FTal(f'number.{p}_passive_maximum_battery_power', 0, 20000, -20000), FTal(f'number.{p}_passive_minimum_battery_power', 0, 20000, -20000),
                          FTal(f'number.{p}_passive_desired_grid_power', 0, 20000, -20000),
                          FKnap(f'button.{p}_passive_update_battery_charge_discharge'), FKnap(f'button.{p}_passive_update_timeout'),
                          FValg(f'select.{p}_passive_timeout', 'Disabled', ['Disabled', '10 Minutes']),
                          FValg(f'select.{p}_passive_timeout_action', 'Force Standby', ['Force Standby', 'Return to Previous Mode']),
                          FTal(f'number.{p}_feedin_maximum_power', 7000, 20000), FValg(f'select.{p}_feedin_limitation_mode', 'Enabled', ['Disabled', 'Enabled']),
                          FKnap(f'button.{p}_feedin_update')])
    entry = await opsaet(hass, 'sofar', f'sensor.{p}_battery_capacity_total')
    K, KO = sys.modules['custom_components.wattlas.kerne'], sys.modules['custom_components.wattlas.kontrol']
    KS = sys.modules['custom_components.wattlas.kanalstyring']
    K.VENT_S, KO.VENT_S, K.LOFT_S = 2, 2, 6
    assert 'wattlas_sofar_styring' in hass.data.get(KS.KOERERE, {}), 'Sofars styring er tilmeldt'
    for e in ('number.wattlas_maks_ladeeffekt_w', 'number.wattlas_maks_afladeeffekt_w'):  # (opsætningens tal overføres først efter genstarten)
        await hass.services.async_call('number', 'set_value', {'entity_id': e, 'value': 10000}, blocking=True)
    await overtag(hass)  # → Passive Mode med timeout
    await til(hass, 'switch.wattlas_solsalg', False)  # Wattlas stopper solsalget (eksportgrænse 0, din egen huskes)
    await asyncio.sleep(0.2); await hass.async_block_till_done()
    assert st(hass, f'select.{p}_energy_storage_mode') == 'Passive Mode' and st(hass, f'number.{p}_feedin_maximum_power') == '0.0', \
        (st(hass, f'select.{p}_energy_storage_mode'), st(hass, f'number.{p}_feedin_maximum_power'))
    assert st(hass, 'switch.wattlas_sofar_fjern_styret') == 'on' and st(hass, 'switch.wattlas_sofar_salg_stoppet') == 'on'
    t0 = asyncio.get_running_loop().time()
    await fjern(hass, entry)
    varede = asyncio.get_running_loop().time() - t0
    assert float(st(hass, f'number.{p}_passive_minimum_battery_power')) == -10000, 'de frie tal ("fri": din egen drift) er sendt'
    assert st(hass, f'number.{p}_feedin_maximum_power') == '7000.0', 'din egen eksportgrænse skal tilbage'
    assert st(hass, f'select.{p}_energy_storage_mode') == 'Passive Mode', '(inverterens egen timeout går tilbage – Wattlas skifter ikke)'
    assert issue(hass) == 'fjernet' and varede < 5, ('ingen falsk "tjek inverteren", og ingen ventetid til loftet', issue(hass), varede)
    print(f'Sofar: frie tal og eksportgrænsen tilbage, timeouten klarer tilstanden – beskeden "fjernet" efter {varede:.1f} s: OK')
    await hass.async_stop(force=True)


async def deaktiveret(svarer=False, fjern_bagefter=False):
    """Audit 3/12 B4/B5: deaktiveres Wattlas, mens inverteren ikke svarer, kommer en gemt reparation ("tjek inverteren"), som forsvinder ved
    aktiveringen. Deaktiveret kan styringen ikke slås til (hverken hovedafbryderen eller genoptagelsen) – "fra" virker stadig."""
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
    K, KO, DR = (sys.modules[f'custom_components.wattlas.{m}'] for m in ('kerne', 'kontrol', 'drift'))
    K.VENT_S, KO.VENT_S, K.LOFT_S = 2, 2, 6
    await overtag(hass)
    INV.svarer = svarer
    tjek = lambda: ir.async_get(hass).async_get_issue('wattlas', 'deaktiveret_tjek')  # noqa: E731
    await hass.config_entries.async_set_disabled_by(entry.entry_id, config_entries.ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert st(hass, STYRING) == 'off'
    if svarer:
        assert tjek() is None, 'givet tilbage: ingen reparation'
        print('Deaktiveret, inverteren svarer: ingen "tjek inverteren": OK')
        await hass.async_stop(force=True)
        return
    assert tjek() is not None and tjek().is_persistent and st(hass, OVERTAGET) == 'on', ('gemt "tjek inverteren"', tjek())
    # deaktiveret: styringen kan ikke slås til – hverken af hovedafbryderen eller genoptagelsen (minuttet); "fra" virker
    hoved, kaldt = [], []
    ur_h, ur_k = KO.hovedafbryder, KO.kald

    async def h(_h, til_):
        hoved.append(til_)

    async def k(_h, navn, **_d):
        kaldt.append(navn)
    KO.hovedafbryder, KO.kald = h, k
    try:
        await til(hass, STYRING)
        await hass.async_block_till_done()
        assert st(hass, STYRING) == 'off' and hoved == [False], ('deaktiveret: "til" sættes tilbage på "fra" – og "fra" virker', st(hass, STYRING), hoved)
        # genoptagelsen hvert minut: også mens kontakten står "til", og opstarten ikke er klar (ellers genoptog den) – kontakten læses som "til"
        ur_l = DR.Laeser
        DR.Laeser = type('L', (ur_l,), {'st': lambda self, e: {STYRING: 'on', 'switch.emhass_opstart_klar': 'off'}.get(e) or ur_l.st(self, e)})
        try:
            await DR.genoptag(hass)
        finally:
            DR.Laeser = ur_l
        await hass.async_block_till_done()
        assert kaldt == [], ('deaktiveret: ingen genoptagelse', kaldt)
    finally:
        KO.hovedafbryder, KO.kald = ur_h, ur_k
    if fjern_bagefter:  # fjernes Wattlas, mens den er deaktiveret: den gemte reparation fjernes også
        await fjern(hass, entry)
        assert tjek() is None, 'fjernet: "tjek inverteren" efter deaktiveringen er væk'
        print('Deaktiveret uden svar og så fjernet: den gemte reparation er væk: OK')
        await hass.async_stop(force=True)
        return
    INV.svarer = True
    await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
    await hass.async_block_till_done()
    assert tjek() is None, 'aktiveret igen: reparationen er væk'
    hoved.clear()
    KO.hovedafbryder = h
    try:
        await til(hass, STYRING)
        assert hoved == [True], ('aktiveret: styringen kan slås til igen', hoved)
    finally:
        KO.hovedafbryder = ur_h
    print('Deaktiveret uden svar: gemt "tjek inverteren" (væk ved aktivering), styringen kan ikke slås til, "fra" virker: OK')
    await hass.async_stop(force=True)


async def growatt(svarer=True, slip=None):
    """Growatt (styring i Python): Wattlas holder VPP-fjernstyringen og har stoppet salget – fjernelsen giver begge tilbage på inverteren."""
    INV.svarer, INV.forsinkelse = True, 0.0
    hass = await ny_hass()
    p = 'mod_10k'
    hass.states.async_set(f'sensor.{p}_battery_soc', '50')
    await inverter(hass, [FValg(f'select.{p}_vpp_remote_control', 'Disabled', ['Disabled', 'Enabled']), FTal(f'number.{p}_vpp_power', 0),
                          FTal(f'number.{p}_grid_export_limit', 80), FValg(f'select.{p}_limit_grid_export', 'Enabled', ['Disabled', 'Enabled']),
                          FTal(f'number.{p}_vpp_ac_charge_max_power_2', 3, 30), FValg(f'select.{p}_vpp_allow_ac_charging', 'Disabled', ['Disabled', 'Enabled']),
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
    assert float(st(hass, f'number.{p}_vpp_ac_charge_max_power_2')) == 0.2, 'hvilet (1.1.17)'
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
        assert float(st(hass, f'number.{p}_vpp_ac_charge_max_power_2')) == 3, 'dit eget loft for ladning fra nettet skal tilbage'
        assert issue(hass) == 'fjernet', issue(hass)
        print('Growatt: VPP slået fra og eksportgrænsen tilbage på inverteren, beskeden "fjernet": OK')
    else:
        assert issue(hass) == 'fjernet_tjek', ('inverteren tog ikke imod: brugeren skal tjekke den', issue(hass))
        print('Growatt uden svar: "tjek inverteren": OK')
    await hass.async_stop(force=True)


async def lader_deaktiveret(skygge=False, nedgradering=False):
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
    fejl = []
    if nedgradering == 'stopper':  # audit 3/12 B10: HA lukker (laderens luk() via stop-hændelsen), og nedgraderingen ses først under nedlukningen
        h = type('H', (logging.Handler,), {'emit': lambda _s, r: fejl.append(r.getMessage()) if r.levelno >= logging.ERROR and 'listener' in r.getMessage() else None})()
        logging.getLogger('homeassistant.core').addHandler(h)
        hass.bus.async_fire(core.EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
        assert st(hass, 'number.lader_a') == '0.0', 'nedlukningen alene: 0 A'
        hass.set_state(core.CoreState.stopping)
        try:
            await K._nedgradering(hass, '0.0.1')
        finally:
            hass.set_state(core.CoreState.running)
    elif nedgradering:  # audit 3/12 B10: der hentes en ældre version – den starter i "fra" og giver aldrig brugerens strøm tilbage
        await K._nedgradering(hass, '0.0.1')
    else:
        await hass.config_entries.async_set_disabled_by(entry.entry_id, config_entries.ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert float(st(hass, 'number.lader_a')) == 13, ('deaktiveret: laderen har brugerens egen strøm' + (' (skygge: intet skrevet)' if skygge else ''), st(hass, 'number.lader_a'))
    assert L.NOEGLE not in hass.data and L.EGEN not in hass.data
    assert not fejl, ('stop-lytteren fjernet efter nedlukningen', fejl)
    print(f'Lader{" i skygge" if skygge else ""}, Wattlas {"nedgraderet" if nedgradering else "deaktiveret"}: {"intet skrevet" if skygge else "brugerens strøm tilbage"}: OK')
    await hass.async_stop(force=True)


async def main(valg):
    for navn, k in (('deye', deye()), ('deye_traeg', deye(forsinkelse=0.3)),  # fund 42: 12 tal × 0,3 s > ventetiden (2 s)
                    ('deye_loft', deye(forsinkelse=1.0, loft=3)), ('deye_ulaeselig', deye(ulaeselig=True)),
                    ('growatt', growatt()), ('growatt_uden_svar', growatt(svarer=False)),
                    ('growatt_slip_rejser', growatt(slip='rejser')), ('growatt_tjek_fejler', growatt(slip='tjek')),
                    ('lader_deaktiveret', lader_deaktiveret()), ('lader_skygge_deaktiveret', lader_deaktiveret(skygge=True)),
                    ('lader_nedgradering', lader_deaktiveret(nedgradering=True)), ('lader_nedgradering_stop', lader_deaktiveret(nedgradering='stopper')),
                    ('sluk_foerst', sluk_foerst()), ('sluk_foerst_loft', sluk_foerst(loft=3)), ('sluk_foerst_intet', sluk_foerst(overtaget=False)),
                    ('sofar', sofar()), ('deaktiveret', deaktiveret()), ('deaktiveret_svarer', deaktiveret(svarer=True)),
                    ('deaktiveret_fjernet', deaktiveret(fjern_bagefter=True))):
        if not valg or navn in valg:
            await k
        else:
            k.close()


if __name__ == '__main__':  # (test_vindue.py låner inverteren og opsætningen herfra)
    asyncio.run(main(sys.argv[1:]))  # (et eller flere navne: kun dem)
