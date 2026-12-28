# 1.1.17 tidligt solsalg på Deye via Solarman (ladestroem.py): Deye har ingen nedtælling, så batteriets højeste ladestrøm sænkes til 10 A, mens
# solen sælges, og dit eget tal sættes tilbage ad alle veje. Den rigtige reguleringsrunde, det rigtige selvforbrug, den rigtige nødstop-stub og
# den rigtige plan mod en falsk Deye: solens overskud lader batteriet op til ladestrømmen, resten sendes ud (ANTAGET, ikke målt på en rigtig).
# Den falske kan: tage imod uden at udføre (døv), fejle, vise en ældre læsning (Solarman) og lukke ned for solen.
# Kør: python tests/test_tidligt_deye.py
import asyncio
import types
from datetime import datetime, timedelta

from tvillingtest import ny_hass
from custom_components.wattlas import Noedstop, indstilling, kanal_sensorer as KS, kontrol as K, ladekurve, ladestroem as LS, mellemled as M
from custom_components.wattlas import kerne, noedstop_plan as NP, reguler as RG, tidligtsalg as T
from custom_components.wattlas.strompris import Laeser
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.util import dt as dt_util

P, D = 'min_deye', {'kanal': 'deye', 'prefix': 'min_deye'}
E = f'number.{P}_battery_max_charging_current'
K.VENT_S = 0.05


class Verden:
    def __init__(self, hass):
        self.hass, self.log, self.inv = hass, [], 120.0  # inv: det, inverteren faktisk står på
        self.f = dict(pv=5000, hus=500, soc=40, doev=False, fejler=False, tabt=False, lukker=False, gammel=False)
        self.nu = datetime(2030, 6, 10, 8, 0, 10, tzinfo=dt_util.get_default_time_zone())

    def S(self, e, x, a=None):
        s = self.hass.states.get(e)
        self.hass.states.async_set(e, str(x), a if a is not None else (dict(s.attributes) if s else {}), timestamp=self.nu.timestamp())

    def st(self, e):
        return s.state if (s := self.hass.states.get(e)) else 'unknown'

    def fysik(self):
        f, sol = self.f, self.f['pv'] - self.f['hus']
        self.batt = min(max(sol, -9000), self.inv * 52)      # + = lader
        self.ud = max(0, sol - self.batt)                    # resten sendes ud
        pv = f['pv']
        if f['lukker'] and self.ud > 0:                      # (inverteren lukker ned for solen i stedet for at sende den ud)
            pv, self.ud = pv - self.ud, 0
        self.S('sensor.emhass_solproduktion_samlet', round(pv)); self.S('sensor.emhass_m_load_w_totalpower', f['hus'])
        self.S('sensor.emhass_m_battery_output_w_power', round(-self.batt) + f.get('aflader', 0)); self.S('sensor.emhass_m_grid_out_total_power', round(-self.ud))

    @property
    def skrevet(self):
        return [x[2] for x in self.log if x[1] == E]


async def ny(**f):
    hass = await ny_hass()
    V = Verden(hass)
    V.f.update(f)
    dt_util.now = lambda tz=None: V.nu.astimezone(tz) if tz else V.nu
    dt_util.utcnow = lambda: V.nu.astimezone(dt_util.UTC)
    hass.data['wattlas_opsaetning'] = dict(D)
    for e, x in (('binary_sensor.wattlas_konfigureret', 'on'), ('switch.emhass_har_overtaget', 'on'), ('switch.emhass_styring_aktiv', 'on'),
                 ('switch.wattlas_skygge', 'off'), ('binary_sensor.wattlas_solsalg_stoppet', 'off'), ('sensor.wattlas_aktiv_regel', 'ingen'),
                 ('sensor.emhass_ui_salgspris', 1.5), ('number.wattlas_reserve', 15), ('number.wattlas_maks_eksport_w', 10000),
                 ('number.wattlas_maks_afladeeffekt_w', 8000), ('sensor.emhass_ui_afladegraense_w', 17000), ('sensor.emhass_m_battery_voltage', 52),
                 (T.INDSTILLING, 'on'), (T.AKTIV, 'off'), (LS.BRUGERENS, 'unknown'), ('switch.wattlas_batterisalg', 'off'),
                 ('switch.wattlas_batterisalg_aktiv', 'off'), ('text.wattlas_batterisalg_brugerens', ''), ('text.wattlas_inverter_brugerens', ''),
                 ('switch.wattlas_netladning', 'off'), ('switch.wattlas_solsalg', 'on'), ('switch.emhass_plan_gyldig', 'on'),
                 ('number.emhass_plan_batteri_w', 0), ('number.emhass_plan_net_w', 0), ('number.emhass_plan_soc', 0), ('number.wattlas_netladestroem', 0),
                 ('binary_sensor.wattlas_pv_maaling_ok', 'on'), (f'select.{P}_work_mode', 'Zero Export To CT')):
        V.S(e, x)
    V.S(E, 120.0, {'min': 0, 'max': 240, 'step': 1})
    for i in range(1, 7):
        V.S(f'switch.emhass_netladning_p{i}', 'off')
        V.S(f'number.wattlas_program_{i}_soc', 15, {'min': 0, 'max': 100, 'step': 1}); V.S(f'number.wattlas_program_{i}_power', 17000, {'min': 0, 'max': 20000, 'step': 1})
        V.S(f'select.{P}_program_{i}_charging', 'Disabled'); V.S(f'number.{P}_program_{i}_soc', 15); V.S(f'number.{P}_program_{i}_power', 17000)
    for e in ('switch.{}_battery_grid_charging', 'switch.{}_export_surplus'):
        V.S(e.format(P), 'off' if 'charging' in e else 'on')

    async def tal(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        x = call.data['value']
        V.log.append(('skriv', e, x))
        if e == E:
            if V.f['fejler']:
                raise TimeoutError('Solarman svarer ikke')
            if not V.f['doev']:
                V.inv = float(x)
            if V.f['tabt']:  # (udført, men svaret kom aldrig)
                V.f.update(tabt=False, fejler=True)  # (og de næste når ikke frem)
                raise TimeoutError('svaret gik tabt')
        V.S(e, float(x) if call.domain == 'number' else x)
        V.fysik()

    async def kontakt(call):
        e = call.data['entity_id']
        for x in (e if isinstance(e, list) else [e]):
            V.log.append(('kontakt', x, call.service))
            V.S(x, 'on' if call.service == 'turn_on' else 'off')
    for dom, tj, fn in (('number', 'set_value', tal), ('text', 'set_value', tal), ('switch', 'turn_on', kontakt), ('switch', 'turn_off', kontakt)):
        hass.services.async_register(dom, tj, fn)
    ns = hass.data['wattlas_noedstop'] = types.SimpleNamespace(doed=False, plan={}, runde=lambda: None)

    async def gem(plan):
        ns.plan = plan
        V.log.append(('gem', 'plan', None))
    ns.gem = gem

    async def disk(_d):
        V.log.append(('disk', 'lager', None))
    hass.data[indstilling.LAGER] = (types.SimpleNamespace(async_save=disk), {})
    V.fysik()
    return hass, V


async def runde(hass, V, s=30, plan=True, ur=True, **k):
    slot = (V.nu.timestamp() // 1800) * 1800
    V.S('sensor.emhass_gemt_plan', V.nu.isoformat(), {'schema': 1, 'tidligt_solsalg': [slot] if plan else []})
    v = {'drift_ok': True, 'selected': {'mode': 'Frisk', 'valid': True, 'row': [slot, 0, -4000, 40], 'age': 60}, 'periode': RG.periode(V.nu.hour),
         'soc': V.f['soc'], 'p_batt': 0, 'p_net': -4000, 'maal': 40, 'ts': 'ingen', 'ts_soc': 80, 'storm': {'paa': False, 'r': 0, 'lad': False},
         'elbil': False, 'fuld_aktiv': False, 'fuld_hvile': False, 'fuld_kraevet': False, 'netladning': False, 'ladeamp': 0, **k}
    await RG.koer(hass, v)
    await hass.async_block_till_done()
    V.nu += timedelta(seconds=s)
    V.fysik()
    if ur:
        await uret(hass)


UR = []
_oprindelig = LS.async_track_time_interval
LS.async_track_time_interval = lambda hass, f, hvert: UR.append(f)  # (uret køres i hånden)


async def uret(hass):
    UR.clear(); LS.opret(hass)
    await UR[0]()
    await hass.async_block_till_done()


holder = lambda V: V.inv == 10 and V.batt == 520 and V.ud > 3000  # noqa: E731
fri = lambda V: V.inv == 120 and V.ud == 0  # noqa: E731


async def hold(**f):
    hass, V = await ny(**f)
    await runde(hass, V)
    assert holder(V), (V.inv, V.batt, V.ud, hass.data[T.DATA], V.log[-5:])
    return hass, V


async def faerdig(hass, V, hvorfor):
    """Dit tal er tilbage i inverteren, og efter bekræftelsen er det glemt (uden flere skrivninger)."""
    assert fri(V), (hvorfor, V.inv, V.log[-6:])
    n = len(V.skrevet)
    for _ in range(13):
        V.nu += timedelta(seconds=30)
        await uret(hass)
    assert V.st(LS.BRUGERENS) == '' and LS.tilbage(hass) and len(V.skrevet) == n, (hvorfor, V.st(LS.BRUGERENS), V.skrevet[n:])


async def normal():
    # slået fra: intet skrives, og batteriet lader
    hass, V = await ny()
    V.S(T.INDSTILLING, 'off')
    for _ in range(4):
        await runde(hass, V)
    assert fri(V) and not V.skrevet and V.st(LS.BRUGERENS) == 'unknown'
    # til: husket → disk → nødstoppets plan → først så sænket
    hass, V = await hold()
    navne = [(a, b) for a, b, _ in V.log if b in (LS.BRUGERENS, 'lager', 'plan', E)]
    assert navne == [('skriv', LS.BRUGERENS), ('disk', 'lager'), ('gem', 'plan'), ('skriv', E)], navne
    assert V.st(LS.BRUGERENS) == '120' and V.skrevet == [10]
    # … og bliver ved over flere halve timer uden flere skrivninger; de 10 A er ikke en fejl
    for _ in range(130):
        await runde(hass, V)
        assert holder(V), (V.nu, hass.data[T.DATA])
    assert V.skrevet == [10], V.skrevet
    # planen og reguleringen regner stadig med dit tal, og ladekurven lærer intet
    beregn, kilder = KS.SPEC['deye_solarman']['wattlas_maks_ladestroem']
    n_ = lambda e: e.replace('min_inverter', P)  # noqa: E731
    assert beregn(Laeser(hass), n_)[0] == 120 and LS.BRUGERENS in kilder
    V.S('switch.wattlas_netladning', 'on'); V.S('number.wattlas_netladestroem', 100); V.S('number.emhass_plan_soc', 90); V.S('sensor.emhass_m_battery_soc', 60)
    V.nu += timedelta(minutes=10)
    husk = V.st(LS.BRUGERENS)
    assert ladekurve.maaling(Laeser(hass)) is None
    V.S('sensor.emhass_m_battery_output_w_power', -2000); V.S(LS.BRUGERENS, '')
    assert ladekurve.maaling(Laeser(hass)) is not None, 'ellers ville den lære det'
    assert beregn(Laeser(hass), n_)[0] == 10, 'dit eget 10 A er 10 A'
    V.S(LS.BRUGERENS, husk); V.S('switch.wattlas_netladning', 'off')
    # du har selv sat et andet tal: det er grænsen, også før Wattlas har opdaget det
    V.S(E, 80.0)
    assert beregn(Laeser(hass), n_)[0] == 80
    V.S(E, 10.0)
    # planen slutter: tilbage i samme runde (ikke først ved uret)
    await runde(hass, V, plan=False, ur=False)
    assert V.skrevet == [10, 120]
    await faerdig(hass, V, 'planen slutter')


async def lidt_sol():
    # de ca. 520 W, batteriet stadig får, er ikke en fejl – heller ikke, når der er lidt sol
    hass, V = await ny(pv=1900)
    for _ in range(40):
        await runde(hass, V)
    assert V.skrevet == [10] and V.st(T.AKTIV) == 'on' and V.ud > 700 and not hass.data[T.DATA].get('fejl'), (V.skrevet, hass.data[T.DATA])
    # et hold slutter lige før næste halve time, og det næste begynder: bekræftelsen begynder forfra
    hass, V = await hold()
    V.nu = V.nu.replace(minute=29, second=45)
    await runde(hass, V, plan=False, ur=False)
    assert V.skrevet == [10, 120]
    await runde(hass, V, ur=False)
    assert V.skrevet == [10, 120, 10] and holder(V)
    V.S(E, 120.0)
    assert not LS.tilbage(hass), 'sænket igen: det viste tal er for gammelt'
    V.S(E, 10.0); V.nu += timedelta(minutes=5)
    await LS.saet(hass, False)
    assert V.inv == 120 and V.st(LS.BRUGERENS) == '120', 'glemmes først BEKRAEFT_S efter'
    await LS.saet(hass, False)
    assert V.st(LS.BRUGERENS) == '120'
    # Solarman viser stadig 10 efter tilbageleveringen: ikke bevist endnu
    V.S(E, 10.0)
    assert not LS.tilbage(hass)
    # næste dag tælles der forfra
    hass, V = await ny()
    hass.data[T.DATA] = {'skift': (V.nu.date() - timedelta(days=1), 6)}
    for i in range(240):
        await runde(hass, V, plan=i % 2 == 0)
    assert V.skrevet == [10, 120] * 4, V.skrevet
    # flaget kan ikke sættes: intet sænkes (uret ville sætte det tilbage igen og igen)
    hass, V = await ny()
    V.S(T.AKTIV, 'unavailable')
    for _ in range(3):
        await runde(hass, V)
    assert not V.skrevet
    # fejler skrivningen, prøves der højst en gang i minuttet
    hass, V = await hold()
    V.f['fejler'] = True; V.nu += timedelta(seconds=61); n = len(V.skrevet)
    for _ in range(6):
        await uret(hass); V.nu += timedelta(seconds=30)
    assert len(V.skrevet) - n == 3, V.skrevet
    # inverteren tager ikke så lavt et tal
    hass, V = await ny()
    V.S(E, 120.0, {'min': 20, 'max': 240, 'step': 1})
    await runde(hass, V)
    assert not V.skrevet
    # et gammelt eller forkert husket tal bruges ikke
    for x in ('5', '10', 'nan', ''):
        V.S(LS.BRUGERENS, x)
        assert LS.husket(hass) is None, x


async def tabte_svar():
    """Det viste tal er ikke et bevis, når skrivningen fejlede eller ikke blev udført."""
    # de 10 A blev udført, men svaret gik tabt (HA viser 120), og de næste skrivninger når ikke frem
    hass, V = await ny(tabt=True)
    await runde(hass, V)
    assert V.inv == 10 and V.st(E) == '120.0' and V.st(T.AKTIV) == 'off'
    for _ in range(40):
        V.nu += timedelta(seconds=30); await uret(hass)
        assert not LS.tilbage(hass) and V.st(LS.BRUGERENS) == '120', (V.nu, hass.data[LS.DATA])
    V.f['fejler'] = False
    for _ in range(3):
        V.nu += timedelta(seconds=30); await uret(hass)
    await faerdig(hass, V, 'tabt svar')
    # tilbageskrivningen kvitteres, men udføres ikke: Solarman læser 10 A efter 5 min, og der skrives igen
    hass, V = await hold()
    V.f['doev'] = True; V.nu += timedelta(seconds=61)
    for i in range(10):
        await uret(hass); V.nu += timedelta(seconds=30)
    assert V.inv == 10 and V.st(E) == '120.0' and V.st(LS.BRUGERENS) == '120'
    V.f.update(doev=False, fejler=True); V.S(E, 10.0)
    await uret(hass)
    V.S(E, 120.0)
    assert not LS.tilbage(hass), 'den nye skrivning fejlede: et gammelt 120 beviser intet'
    V.f['fejler'] = False; V.S(E, 10.0); V.nu += timedelta(seconds=61)
    await uret(hass)
    await faerdig(hass, V, 'ikke udført')
    # du sætter selv dit eget tal tilbage under holdet: holdet slutter, og der skrives ikke 10 igen
    hass, V = await hold()
    for _ in range(4):
        await runde(hass, V)
    V.S(E, 120.0); V.inv = 120.0; V.fysik()
    for _ in range(10):
        await runde(hass, V)
        assert V.inv == 120, V.skrevet
    assert V.skrevet.count(10) == 1 and V.st(T.AKTIV) == 'off'
    # langsomme runder: uret giver tilbage imens, og hvert nyt hold tælles
    hass, V = await ny()
    for _ in range(200):
        await runde(hass, V, s=120)
    assert V.skrevet.count(10) == 6 and V.inv == 120, V.skrevet
    # programmets effekt er ikke 0 W under holdet (så kan Deye lukke for solen) – batteriet dækker stadig huset
    hass, V = await ny()
    await runde(hass, V, soc=42, maal=40)
    assert float(V.st(f'number.wattlas_program_{RG.periode(8)}_power')) == 17000, 'under holdet'
    await runde(hass, V, soc=42, maal=40, plan=False)
    assert float(V.st(f'number.wattlas_program_{RG.periode(8)}_power')) == 0, 'ellers som før'


async def fjernelse():
    # nødstoppets plan følger det huskede tal med det samme
    hass, V = await ny()
    NP.opret(hass); await hass.async_block_till_done()
    V.log.clear(); V.S(LS.BRUGERENS, '120'); await hass.async_block_till_done()
    assert ('gem', 'plan', None) in V.log
    # fjernelsen venter på, at inverteren viser dit tal – og siger til, når den aldrig gør
    kerne.VENT_S, kerne.LOFT_S = 0, 4
    for svarer in (True, False):
        hass, V = await hold()
        V.S('switch.emhass_har_overtaget', 'off')
        await LS.saet(hass, False)
        V.S(E, 10.0)  # (en ældre læsning)

        async def vis():
            await asyncio.sleep(1.5)
            V.S(E, 120.0)
        t = asyncio.create_task(vis()) if svarer else None
        assert await kerne._giv_tilbage(hass) is svarer, svarer
        if t:
            await t


async def veje():
    """Alle veje tilbage – også dem, hvor reguleringen ikke kører."""
    hass, V = await hold()
    V.S('switch.wattlas_netladning', 'off')
    await K.selvforbrug(hass)
    await faerdig(hass, V, 'selvforbruget')
    hass, V = await hold()
    V.S('switch.wattlas_skygge', 'on'); V.S('switch.emhass_har_overtaget', 'off')
    await K.selvforbrug(hass)
    assert V.log[-1][1] == E, 'i skygge skrives kun ladestrømmen'
    await faerdig(hass, V, 'selvforbruget i skygge')
    # styringen slået fra: "givet tilbage" først, når ladestrømmen er din
    hass, V = await hold()
    V.S('switch.emhass_styring_aktiv', 'off')
    assert not K._givet_tilbage(hass), 'ladestrømmen er stadig sænket'
    await K.hovedafbryder(hass, False)
    assert V.st('switch.emhass_har_overtaget') == 'off' and V.st(T.AKTIV) == 'off', 'kortet må ikke vise, at solen sælges'
    await faerdig(hass, V, 'hovedafbryderen')
    hass, V = await hold()
    V.f['fejler'] = True
    V.S('switch.emhass_styring_aktiv', 'off')
    await K.hovedafbryder(hass, False)
    assert V.st('switch.emhass_har_overtaget') == 'on' and V.inv == 10, 'Solarman svarer ikke: ikke givet tilbage'
    V.f['fejler'] = False; V.nu += timedelta(seconds=61)
    await K.oprydning(hass)
    assert V.st('switch.emhass_har_overtaget') == 'off'
    await faerdig(hass, V, 'oprydningen')
    # reguleringen dør: uret, når flaget er for gammelt – ikke før
    hass, V = await hold()
    await uret(hass)
    assert holder(V), 'uret rører ikke et hold i gang'
    V.nu += timedelta(seconds=61); await uret(hass)
    await faerdig(hass, V, 'uret')
    # genstart midt i et hold: hukommelsen i hass.data er væk, det huskede tal er ikke – også når HA først viser dit tal fra før
    for vist in (10.0, 120.0):
        hass, V = await hold()
        for k in (T.DATA, LS.DATA, 'wattlas_ordrer'):
            hass.data.pop(k, None)
        V.S(E, vist)
        assert not LS.tilbage(hass), 'det viste tal alene er ikke et bevis'
        await uret(hass)
        await faerdig(hass, V, f'genstart, HA viser {vist}')
    # nedlukning
    hass, V = await hold()
    afmeld = K.opret(hass)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert fri(V), ('nedlukningen', V.inv)
    afmeld()
    # integrationen er død: stubben, med den gemte plan – og med en plan regnet uden den levende kode
    for egen in (False, True):
        hass, V = await hold()
        V.S(LS.BRUGERENS, '120')
        ns = Noedstop(hass, types.SimpleNamespace(async_save=lambda p: asyncio.sleep(0)), NP.egen_plan(hass, D) if egen else hass.data['wattlas_noedstop'].plan)
        assert not ns._tjek(), 'sænket: ikke givet tilbage'
        await ns._afspil('inverter')
        await hass.async_block_till_done()
        assert fri(V) and ns._tjek(), ('stubben', egen, V.inv)
        n = len(V.skrevet)
        await ns._afspil('inverter')
        assert len(V.skrevet) == n, 'kun, når det ikke allerede står'
    # reguleringsvagten (Wattlas lever, men reguleringen står stille): dit tal er også i dens plan, når dine værdier er husket
    hass, V = await hold()
    V.S(NP.BRUGERENS, ','.join(['0'] * 7 + ['1', '0'] + ['15', '17000'] * 6))
    await NP.gem(hass)
    pl = hass.data['wattlas_noedstop'].plan
    assert all(any(k[2].get('entity_id') == E and k[2]['value'] == 120 for k in pl[x]) for x in ('inverter', 'inverter_vagt'))
    # nødstoppet har allerede givet tilbage: uret blander sig ikke
    hass, V = await hold()
    hass.data['wattlas_noedstop'].doed = True
    V.nu += timedelta(minutes=5); n = len(V.skrevet); await uret(hass)
    assert len(V.skrevet) == n
    # fjernet: heller ikke
    hass, V = await hold()
    hass.data[indstilling.FJERNET] = True
    V.nu += timedelta(minutes=5); n = len(V.skrevet); await uret(hass)
    assert len(V.skrevet) == n


async def saert():
    # Solarman viser en ældre læsning lige efter skrivningen: ingen ekstra skrivninger, og det er ikke "din ændring"
    hass, V = await hold()
    V.nu -= timedelta(seconds=29); V.S(E, 120.0); V.nu += timedelta(seconds=29)
    for _ in range(6):
        await runde(hass, V)
    assert V.skrevet == [10] and holder(V) and V.st(LS.BRUGERENS) == '120', V.skrevet
    V.S(E, 10.0)
    await runde(hass, V, plan=False)
    V.nu -= timedelta(seconds=29); V.S(E, 10.0); V.nu += timedelta(seconds=29)  # (og efter tilbageleveringen)
    for _ in range(14):
        V.nu += timedelta(seconds=30); await uret(hass)
    assert V.st(LS.BRUGERENS) == '120' and V.inv == 120, 'glemmes ikke, før inverteren viser det'
    V.S(E, 120.0)
    await faerdig(hass, V, 'ældre læsning')
    # du ændrer selv tallet imens: det er dit, og holdet slutter
    hass, V = await hold()
    for _ in range(4):
        await runde(hass, V)
    V.S(E, 80.0); V.inv = 80.0
    n = len(V.skrevet)
    for _ in range(6):
        await runde(hass, V)
    assert V.inv == 80 and len(V.skrevet) == n and V.st(LS.BRUGERENS) == '' and V.st(T.AKTIV) == 'off', (V.inv, V.skrevet)
    # dit eget tal kan ikke huskes, eller nødstoppets plan kan ikke gemmes: intet sænkes
    for hvad in ('plan', 'husk'):
        hass, V = await ny()
        if hvad == 'plan':
            hass.data['wattlas_noedstop'].gem = lambda p: asyncio.sleep(0)
        else:
            async def tabt(call):
                pass
            hass.services.async_register('text', 'set_value', tabt)
        for _ in range(3):
            await runde(hass, V)
        assert fri(V) and not V.skrevet and V.st(T.AKTIV) == 'off', (hvad, V.skrevet)
    # skrivningen fejler: ingen hold, og dit tal bliver
    hass, V = await ny(fejler=True)
    await runde(hass, V)
    assert V.st(T.AKTIV) == 'off' and V.inv == 120
    V.f['fejler'] = False
    for _ in range(3):
        V.nu += timedelta(seconds=61); await uret(hass)
    await faerdig(hass, V, 'skrivningen fejlede')
    # inverteren tager imod uden at udføre / lukker ned for solen / aflader: opgives, tre gange = et døgns fri
    for f in ({'doev': True}, {'lukker': True}, {'aflader': 5000}):
        hass, V = await ny(**f)
        for _ in range(12):
            await runde(hass, V)
        assert V.st(T.AKTIV) == 'off' and hass.data[T.DATA]['fejl'] == 1 and (f.get('doev') or V.inv == 120), (f, V.inv, hass.data[T.DATA])
        for _ in range(130):
            await runde(hass, V)
        assert hass.data[T.DATA]['laast_til'] > V.nu.timestamp() + 80000, f
        assert len(V.skrevet) <= 6 and V.inv == 120, (f, V.skrevet)
    # planen vipper hver runde: højst ét hold pr. halve time og seks i døgnet
    hass, V = await ny()
    for i in range(8 * 120):
        await runde(hass, V, plan=i % 2 == 0)
    assert V.skrevet == [10, 120] * 6, V.skrevet
    # for lidt sol til en skrivning, og et stort forbrug under holdet
    hass, V = await ny(pv=1600)
    await runde(hass, V)
    assert not V.skrevet
    hass, V = await hold()
    V.f['hus'] = 4600
    for _ in range(20):
        await runde(hass, V)
    assert V.skrevet == [10] and V.st(T.AKTIV) == 'on'
    # betingelserne kun for Deye: solsalget skal stå til, og batteriet være 48 V (10 A ved højvolt er flere kW)
    for e, x in ((T.INDSTILLING, 'off'), ('switch.wattlas_solsalg', 'unavailable'), ('switch.wattlas_solsalg', 'off'), ('sensor.emhass_m_battery_voltage', 'unknown'),
                 ('sensor.emhass_m_battery_voltage', 400), (E, 'unavailable')):
        hass, V = await ny()
        V.S(e, x)
        await runde(hass, V)
        assert not V.skrevet and V.st(T.AKTIV) == 'off', (e, x)
        hass, V = await hold()
        if e != E:
            V.S(e, x)
            await runde(hass, V)
            assert fri(V), (e, x)
    # din egen grænse er allerede 10 A eller mindre: intet at sænke
    for x in (10.0, 5.0):
        hass, V = await ny()
        V.S(E, x)
        await runde(hass, V)
        assert not V.skrevet and not [z for z in V.log if z[1] == LS.BRUGERENS]


def kanaler():
    assert M.ladestroem(D) == E
    for k in ('deye_parallel', 'deye_esphome', 'sunmate', 'growatt', 'solax', None):
        assert M.ladestroem({'kanal': k, 'prefix': P}) is None, k
    # parallel: uændret (summen, uden det huskede tal)
    assert LS.BRUGERENS not in KS.SPEC['deye_parallel']['wattlas_maks_ladestroem'][1]


async def main():
    gl = dt_util.now, dt_util.utcnow
    kanaler()
    for f in (normal, lidt_sol, tabte_svar, fjernelse, veje, saert):
        await f()
        print(f.__name__, 'ok')
    dt_util.now, dt_util.utcnow = gl
    print('tidligt solsalg på Deye: ok')

asyncio.run(main())
