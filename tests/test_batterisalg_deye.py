# 1.1.0: salg fra batteriet i styringen – Deye via Solarman (eksperimentel, standard fra). Kontrakten (invarianter 1–8): wattlas-src/port/
# KONTRAKT_batterisalg_deye.md. Reguleringens runde (reguler.koer) kører mod en falsk Deye efter måleprøven i december 2026: i "Export First" sælger
# batteriet det AKTIVE programs effekt (Deyes eget ur – kan afvige fra Wattlas'), ned til programmets SOC (ANTAGET, ikke målt), og "Zero Export
# To CT" stopper det. Den falske Deye kan: tage imod uden at udføre (døv), afvise tilstanden, lyve om tilstanden og læse effekten som afladning
# i stedet for eksport (b). Vagten `inv1` ser hver skrivning: mens tilstanden er Export First, har højst ét program effekt > 0, og aldrig
# Wattlas' standardværdi. Kør: python tests/test_batterisalg_deye.py [deye_esphome]
# 1.1.1: hele testen kører også for Deye via ESPHome (klatremis – "Selling first"/"Zero export to CT", tidsprogrammernes ESPHome-navne):
# tests/test_batterisalg_esphome.py. Den falske ESPHome viser først valget efter næste aflæsning (klatremis: 15 s – her skaleret).
# 1.1.1: og for SunMate Pulse (tests/test_batterisalg_sunmate.py): arbejdstilstanden er et tal (number "pulse_workmode", ANTAGET Deyes register
# 142: 0 = Selling first, 1 = Zero export to load, 2 = Zero export to CT), som HA viser som "2.0"; samme forsinkede visning som ESPHome (antaget).
import asyncio
import sys
import types
from datetime import datetime, timedelta

from tvillingtest import REPO, ny_hass
from custom_components.wattlas import batterisalg as BS, bestilling as BE, kontrol as K, mellemled as M, noedstop_plan as NP, reguler as RG
from custom_components.wattlas import Noedstop, indstilling, varmtvand as VV
from custom_components.wattlas.strompris import Laeser
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

P = 'min_deye'
KANAL = sys.argv[1] if len(sys.argv) > 1 else 'deye'
ESP, SM = KANAL == 'deye_esphome', KANAL == 'sunmate'
if SM:  # (SunMate Pulse: tallet; testen sammenligner det normaliseret – V.st – men HA's tilstand er "2.0")
    MAPPE, WM, EF, CT, LOAD = 'sunmate', f'number.{P}_workmode', '0', '2', '1'
    PROG, BP, GP, ANDEN_CT = f'number.{P}_timepoint_', f'sensor.{P}_battery_output_w_power', f'sensor.{P}_grid_out_total_power', 'Zero Export To CT'
elif ESP:  # (klatremis: select "Limit control mode", register 142 – samme som Solarmans work_mode)
    MAPPE, WM, EF, CT, LOAD = 'deye_esphome', f'select.{P}_limit_control_mode', 'Selling first', 'Zero export to CT', 'Zero export to load'
    PROG, BP, GP, ANDEN_CT = f'number.{P}_time_point_', f'sensor.{P}_battery_output_power', f'sensor.{P}_total_grid_power', 'Zero Export To CT'
else:
    MAPPE, WM, EF, CT, LOAD = 'deye_solarman', f'select.{P}_work_mode', 'Export First', 'Zero Export To CT', 'Zero Export To Load'
    PROG, BP, GP, ANDEN_CT = f'number.{P}_program_', f'sensor.{P}_battery_power', f'sensor.{P}_grid_power', 'Zero export to CT'
STD_W = 17000  # Wattlas' egen afladegrænse i programmerne (selvforbrug) – må aldrig stå i Export First
K.VENT_S = BS.VENT_S = BS.NED_S = 0.05  # (de falske tjenester svarer straks; en døv/afvisende enhed skal ikke koste 15 s pr. skrivning)
# valgets tilbagelæsning skaleret 1:150 (Solarman 15 s → 0,1 s, ESPHome 45 s → 0,3 s); den falske ESPHome viser valget efter FORSINK_S
M.WORK_MODE = {k: a._replace(vent_s=a.vent_s / 150) for k, a in M.WORK_MODE.items()}
FORSINK_S = 0.15 if ESP or SM else 0
WM_ATTR, UDEN_EF = ({'min': 0, 'max': 2, 'step': 1}, {'min': 1, 'max': 2, 'step': 1}) if SM else ({'options': [EF, LOAD, CT]}, {'options': [LOAD, CT]})


def gendan(x):
    """Nødstoppets kald, der sætter arbejdstilstanden til x."""
    return ['number', 'set_value', {'entity_id': WM, 'value': float(x)}] if SM else ['select', 'select_option', {'entity_id': WM, 'option': x}]


def ER(x):
    """Nødstoppets skabelon for "arbejdstilstanden står i x"."""
    return f"(states('{WM}') | float(-1) == {float(x)})" if SM else f"is_state('{WM}', '{x}')"


class Verden:
    def __init__(self, hass):
        self.hass, self.log, self.brud = hass, [], []
        self.f = dict(per=None, doev=False, afvis=False, lyver=False, afladning=False, hus=200, pv=0, soc=60, net_ekstra=0)
        self.nu = datetime(2030, 1, 15, 22, 0, 10, tzinfo=dt_util.get_default_time_zone())

    def S(self, e, x, a=None):
        s = self.hass.states.get(e)
        if SM and e == WM and str(x).isdigit():
            x = float(x)  # (som HA viser et ESPHome-tal: "2.0")
        self.hass.states.async_set(e, str(x), a if a is not None else (dict(s.attributes) if s else {}), timestamp=self.nu.timestamp())

    def st(self, e):
        s = self.hass.states.get(e)
        if SM and e == WM and s and s.state.replace('.', '', 1).isdigit():
            return f'{float(s.state):g}'
        return s.state if s else 'unknown'

    def prog(self, i):
        from custom_components.wattlas.strompris import tal
        return tal(self.st(f'number.wattlas_program_{i}_soc'), 0.0), tal(self.st(f'number.wattlas_program_{i}_power'), 0.0)

    def fysik(self):
        """Deye efter måleprøven: i Export First sælger det aktive program (Deyes ur) sin effekt ned til programmets SOC (antaget).
        fysisk: tilstanden i inverteren, når HA ikke ved det (en afbrudt skrivning); frys: målingen står stille."""
        f = self.f
        if f.get('frys'):
            return
        per = f['per'] or RG.periode(self.nu.hour)
        s_soc, w = self.prog(per)
        saelger = ((f.get('fysisk') or self.st(WM)) == EF or f['lyver']) and not f['doev'] and f['soc'] > s_soc and w > 0
        if saelger:
            batt, net = (w, -(w - f['hus'])) if f['afladning'] else (w * 1.087 + (f['hus'] if f.get('oveni') else 0), -w * 0.96)
            # (b: effekt = afladning / a: = eksport som målt – oveni (audit 5/12 A2): batteriet dækker også huset, det målte "hus" er stadig ca. 50 W)
        else:
            batt, net = f['hus'], 0  # Zero Export To CT: batteriet dækker huset
        n_inv = round(net - (f['pv'] if isinstance(f['pv'], (int, float)) else 0) + f['net_ekstra'])
        if f.get('elmaaler'):  # (audit 7/12: elmåleren som netmåling – målekilden har inverterens eget tal ved siden af)
            self.S(BS.MK, 'Deye', {'net_inverter': n_inv}); self.S(BS.NET, round(f['elmaaler'](n_inv)))
        else:
            self.S(BS.NET, n_inv)
        if f.get('enfaset'):  # (1.1.3: en enfaset inverter – hele nettallet på fase 1)
            self.S('sensor.emhass_m_external_ct_w_l1', n_inv)
        self.S(BS.BATT, round(batt)); self.S(BS.PV, f['pv'])
        self.S(BS.SOC, f['soc']); self.S('sensor.emhass_m_load_w_totalpower', 50 if saelger else f['hus'])  # (målt: huset 46–69 W under salg)
        for i in (1, 2, 3):  # 1.1.5: en rigtig fasemåling svinger (fasevagt.frossen) – samme tal, skiftevis "300"/"300.0", så den ikke står stille
            x = self.st(f'sensor.emhass_m_external_ct_w_l{i}')
            self.S(f'sensor.emhass_m_external_ct_w_l{i}', x[:-2] if x.endswith('.0') else x + '.0' if x.lstrip('-').isdigit() else x)

    def inv1(self, hvad):
        """Invariant 1, ved hver skrivning: i Export First højst ét program med effekt, aldrig standardværdien, og over reserven."""
        if self.st(WM) != EF:
            return
        w = [self.prog(i) for i in range(1, 7)]
        if sum(1 for s, x in w if x > 0) > 1 or any(x >= STD_W for s, x in w) or any(x > 0 and s < 15 for s, x in w):
            self.brud.append((hvad, w))


async def ny(**f):
    hass = await ny_hass()
    V = Verden(hass)
    V.f.update(f)
    dt_util.now = lambda tz=None: V.nu
    hass.data['wattlas_opsaetning'] = {'kanal': KANAL, 'prefix': P}
    for e, x in (('binary_sensor.wattlas_konfigureret', 'on'), ('switch.emhass_har_overtaget', 'on'), ('switch.emhass_styring_aktiv', 'on'),
                 ('switch.wattlas_skygge', 'off'), ('binary_sensor.wattlas_solsalg_stoppet', 'off'), ('sensor.wattlas_aktiv_regel', 'ingen'),
                 ('sensor.emhass_ui_salgspris', 1.5), ('number.wattlas_reserve', 15), ('number.wattlas_maks_eksport_w', 10000),
                 ('number.wattlas_maks_afladeeffekt_w', 8000), ('number.wattlas_fase_graense_a', 25), ('sensor.emhass_ui_afladegraense_w', STD_W),
                 (BS.INDSTILLING, 'on'), (BS.AKTIV, 'off'), (BS.BRUGERENS, 'unknown'), ('switch.wattlas_netladning', 'off'), ('switch.wattlas_solsalg', 'on'),
                 ('switch.emhass_plan_gyldig', 'on'), ('number.emhass_plan_batteri_w', 0), ('number.emhass_plan_net_w', 0), ('number.emhass_plan_soc', 0)):
        V.S(e, x)
    V.S(WM, CT, WM_ATTR)
    for i in range(1, 7):
        V.S(f'switch.emhass_netladning_p{i}', 'off')
        V.S(f'number.wattlas_program_{i}_soc', 15, {'min': 0, 'max': 100, 'step': 1})
        V.S(f'number.wattlas_program_{i}_power', STD_W, {'min': 0, 'max': 20000, 'step': 1})
    for i in (1, 2, 3):
        V.S(f'sensor.emhass_m_grid_current_v_l{i}', 230); V.S(f'sensor.emhass_m_external_ct_w_l{i}', 300)

    async def tal(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        if SM and e == WM:  # (SunMate: arbejdstilstanden er et tal – som et valg i loggen)
            return await valg(types.SimpleNamespace(data={'entity_id': e, 'option': f"{float(call.data['value']):g}"}, tal=True))
        V.log.append(('tal', e, float(call.data['value'])))
        if e in V.f.get('kast_tal', ()):  # (en fejl midt i rækken)
            raise TimeoutError('Solarman svarer ikke')
        if e in V.f.get('doev_tal', ()):  # (dette tal tager ikke imod)
            return
        V.S(e, float(call.data['value']))
        if e.startswith('number.wattlas_program_'):  # (planens tal ændrer intet i inverteren)
            V.inv1(('tal', e, call.data['value']))
            V.fysik()

    async def valg(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        if SM and e == WM and not getattr(call, 'tal', False):
            raise ValueError(f'{e} er et tal (number) – select.select_option findes ikke for det')  # (som HA: intet select med det navn)
        V.log.append(('valg', e, call.data['option']))
        if call.data['option'] in V.f.get('kast', ()):  # (fx en timeout fra Solarman – ikke en HomeAssistantError)
            raise TimeoutError('Solarman svarer ikke')
        if V.f.get('haeng') and call.data['option'] == EF:  # (rammen er sendt – inverteren står i Export First – men svaret kommer aldrig)
            V.f['fysisk'] = EF; V.fysik()
            await asyncio.Event().wait()
        if not V.f['afvis'] and FORSINK_S:  # ESPHome: inverteren skifter straks, valget vises først efter næste aflæsning (ikke optimistisk)
            V.f['fysisk'] = call.data['option']; V.fysik()

            async def vis(x=call.data['option']):
                await asyncio.sleep(FORSINK_S)
                V.f['fysisk'] = None
                V.S(e, x); V.inv1(('valg', e, x)); V.fysik()
            hass.async_create_task(vis())
            return
        if not V.f['afvis']:
            V.f['fysisk'] = None
            V.S(e, call.data['option'])
        V.inv1(('valg', e, call.data['option']))
        V.fysik()

    async def kontakt(call):
        e = call.data['entity_id']
        for x in (e if isinstance(e, list) else [e]):
            V.log.append(('kontakt', x, call.service))
            if x not in V.f.get('doev_tal', ()):
                V.S(x, 'on' if call.service == 'turn_on' else 'off')

    async def tekst(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        V.log.append(('tekst', e, call.data['value']))
        if e not in V.f.get('doev_tal', ()):
            V.S(e, call.data['value'])
    for dom, tj, fn in (('number', 'set_value', tal), ('select', 'select_option', valg), ('switch', 'turn_on', kontakt), ('switch', 'turn_off', kontakt),
                        ('text', 'set_value', tekst)):
        hass.services.async_register(dom, tj, fn)
    hass.data['wattlas_noedstop'] = types.SimpleNamespace(doed=False, plan={}, runde=lambda: None)

    async def gem(plan):  # (stubbens gem: planen skal have tilstanden FØRST, før Export First skrives)
        hass.data['wattlas_noedstop'].plan = plan
        V.log.append(('gem', plan['inverter'][0][:3] if plan.get('inverter') else None))
    hass.data['wattlas_noedstop'].gem = gem
    V.fysik()
    return hass, V


def v_(V, per=None, p_batt=3000, p_net=-2800, maal=30, **k):
    per = per or RG.periode(V.nu.hour)
    return {'drift_ok': True, 'selected': {'mode': 'Frisk', 'valid': True, 'row': [0, p_batt, p_net, maal], 'age': 60}, 'periode': per, 'soc': V.f['soc'],
            'p_batt': p_batt, 'p_net': p_net, 'maal': maal, 'ts': 'ingen', 'ts_soc': 80, 'storm': {'paa': False, 'r': 0, 'lad': False},
            'elbil': False, 'fuld_aktiv': False, 'fuld_hvile': False, 'fuld_kraevet': False, 'netladning': False, 'ladeamp': 0, **k}


async def runde(hass, V, v=None, s=30, **k):
    await RG.koer(hass, v if v is not None else v_(V, **k))
    await hass.async_block_till_done()
    V.fysik()
    V.nu += timedelta(seconds=s)
    V.fysik()


def issue(hass, n):
    return ir.async_get(hass).async_get_issue('wattlas', n) is not None


def skriv(V, fra=0):
    """Skrivningerne til inverteren: programmerne (mellemleddene) og arbejdstilstanden."""
    return [x for x in V.log[fra:] if x[0] == 'valg' or x[0] == 'tal' and x[1].startswith(('number.wattlas_program_', PROG))]


async def ind(hass, V, **k):
    """Fra normal drift ind i salget og bekræftet (to runder)."""
    await runde(hass, V, **k)
    await runde(hass, V, **k)
    assert V.st(WM) == EF and V.st(BS.AKTIV) == 'on' and BS._d(hass).get('bekraeftet'), (V.st(WM), V.log[-6:])


async def main():
    # 1.1.1: kanalernes navne – stubbens målinger er kanalens egne (kanaldata), valgene klatremis'/Solarmans
    from custom_components.wattlas import kanaldata as KD
    for k, m, pl in (('deye_solarman', KD.SOLARMAN, 'min_inverter'), ('deye_esphome', KD.ESPHOME, 'min_inverter'), ('sunmate', {x: x for x in KD.MAPPING}, 'min_sunmate')):
        a = M.WORK_MODE[k]
        assert (a.batt, a.net) == tuple(f'sensor.{pl}_' + m[x] for x in ('battery_output_w_power', 'grid_out_total_power')), (k, a)
        assert {a.batt, a.net} == set(e for e in KD.LAESER[k] if e.endswith(('_' + m['battery_output_w_power'], '_' + m['grid_out_total_power']))), (k, 'målekildens egne')
    a = M.work_mode({'kanal': KANAL, 'prefix': P})
    assert (a.entitet, a.salg, a.standard, a.batt, a.net) == (WM, EF, CT, BP, GP), a
    assert M.WORK_MODE['deye_esphome'].vent_s > 2 * M.WORK_MODE['deye_solarman'].vent_s, 'ESPHome viser valget først efter næste aflæsning (15 s)'
    # ---- inv. 1 + 2 (ind) + 3: programmerne sikre og læst tilbage FØR tilstanden; brugerens tilstand husket før første skrivning -----------
    hass, V = await ny(net_ekstra=600)  # (huset køber 600 W før salget – det er ikke salgets import)
    V.S(WM, LOAD)

    async def gem_lager(_d):  # (Wattlas' eget lager med indstillingerne: flaget skal være på disken, før Export First skrives)
        V.log.append(('lager',))
    hass.data[indstilling.LAGER] = (types.SimpleNamespace(async_save=gem_lager), {})
    await runde(hass, V)
    V.f['net_ekstra'] = 0
    w = skriv(V)
    i_ef = w.index(('valg', WM, EF))
    per = RG.periode((V.nu - timedelta(seconds=30)).hour)
    assert {e for _, e, _ in w[:i_ef]} >= {f'number.wattlas_program_{i}_power' for i in range(1, 7)}, w
    assert all(x[0] == 'tal' for x in w[:i_ef]) and not any(x[0] == 'tal' for x in w[i_ef + 1:]), ('inv. 2: programmerne før tilstanden', w)
    assert ('tekst', BS.BRUGERENS, LOAD) in V.log and V.log.index(('tekst', BS.BRUGERENS, LOAD)) < V.log.index(('valg', WM, EF)), 'inv. 3: husket før'
    g = [x for x in V.log if x[0] == 'gem']
    assert g and g[-1][1] == gendan(LOAD) and V.log.index(g[-1]) < V.log.index(('valg', WM, EF)), \
        ('inv. 2: nødstoppets plan gemt med tilstanden først, før Export First', g)
    assert V.log.index(('kontakt', BS.AKTIV, 'turn_on')) < V.log.index(('lager',)) < V.log.index(('valg', WM, EF)), 'flaget før skrivningen – og gemt'
    # (1.1.3: planens eksport 2800 + huset 800 (batteri 200 + køb 600), højst planens afladning 3000)
    assert V.prog(per) == (30, 3000) and all(V.prog(i)[1] == 0 and V.prog(i)[0] >= 60 for i in range(1, 7) if i != per), [V.prog(i) for i in range(1, 7)]
    assert float(V.st(BS.NET)) < -2000, 'der sælges (målt)'
    await runde(hass, V)
    assert BS._d(hass)['bekraeftet'] and not V.brud, V.brud
    n = len(V.log)
    await runde(hass, V)
    assert skriv(V, n) == [], ('inv. 6: intet skrives, når intet er ændret', skriv(V, n))
    assert V.st(BS.BRUGERENS) == LOAD, 'inv. 3: aldrig Wattlas\' Export First som brugerens'
    # programgrænse: Deyes ur skifter til næste program før Wattlas – det er allerede sikkert (effekt 0), så salget stopper af sig selv
    nxt = per % 6 + 1
    V.f['per'] = nxt; V.fysik()
    assert float(V.st(BS.NET)) >= 0, 'inv. 1: næste program sælger ikke'
    n = len(V.log)
    await runde(hass, V, per=nxt)
    w = skriv(V, n)
    assert w.index(('tal', f'number.wattlas_program_{per}_power', 0.0)) < w.index(('tal', f'number.wattlas_program_{nxt}_power', 3000.0)), \
        ('det gamle program 0 W før det nye får effekt', w)
    assert not any(x[0] == 'valg' for x in w) and V.st(WM) == EF and not V.brud, (w, V.brud)
    # ---- inv. 2 (ud) + 6: planen sælger ikke mere → tilstanden FØRST og læst tilbage, så programmerne; stop er straks; hvile før næste salg ----
    n = len(V.log)
    await runde(hass, V, per=nxt, p_batt=500, p_net=0)
    w = skriv(V, n)
    assert w[0] == ('valg', WM, LOAD) and V.st(WM) == LOAD and V.st(BS.AKTIV) == 'off', ('inv. 2: tilstanden først', w)
    assert all(V.prog(i) == (15, STD_W) for i in range(1, 7) if i != nxt), ('ude: de andre programmer tilbage til selvforbrugets værdier', [V.prog(i) for i in range(1, 7)])
    assert sum(1 for x in w if f'_{nxt}_' in x[1]) <= 1, ('K15: det aktive program skrives kun af reguleringen', w)
    assert V.prog(nxt)[1] != 3000 or any(x[0] == 'tal' for x in w[1:]), w
    assert not V.brud, V.brud
    n = len(V.log)
    for _ in range(9):  # 4½ min: planen sælger igen, men der hviles 5 min
        await runde(hass, V, per=nxt)
    assert ('valg', WM, EF) not in V.log[n:], 'inv. 6: hvile efter et stop'
    await runde(hass, V, per=nxt); await runde(hass, V, per=nxt)
    assert V.st(WM) == EF, 'efter hvilen sælges der igen'
    # effekten rettes efter den målte eksport mod planens (planen: 3000 W afladning, 2000 W ud – Deye læser effekten som eksport, som målt)
    for _ in range(4):
        await runde(hass, V, per=nxt, p_net=-2000)
    assert abs(-float(V.st(BS.NET)) - 2000) < BS.MARGEN_W and V.prog(nxt)[1] < 3000, ('ned mod planens eksport', V.st(BS.NET), V.prog(nxt))
    # … og læser Deye den som afladning (b), dækker den også huset: højst planens afladning, aldrig mere
    V.f['afladning'] = True; V.fysik()
    n = len(V.log)
    for _ in range(6):
        await runde(hass, V, per=nxt)
    hoejst = max(x for t, e, x in skriv(V, n) if e == f'number.wattlas_program_{nxt}_power')
    assert V.prog(nxt)[1] == 3000 and hoejst == 3000 and not V.brud, ('op igen, men aldrig over planens afladning', hoejst, V.prog(nxt))
    V.f['afladning'] = False
    # ---- inv. 3: "givet tilbage" kræver, at salget er stoppet; kontrol.selvforbrug: tilstanden først, så programmerne -------------------------
    assert not K._givet_tilbage(hass), 'sælger: ikke givet tilbage'
    n = len(V.log)
    await K.kald(hass, 'emhass_selvforbrug')
    w = skriv(V, n)
    assert w[0] == ('valg', WM, LOAD) and V.st(BS.AKTIV) == 'off' and K._givet_tilbage(hass), ('selvforbrug: tilstanden først', w)
    assert ('tal', 'number.wattlas_program_1_power', float(STD_W)) in w and not V.brud, (w, V.brud)
    print('Inv. 1–3 + 6: ind (programmer før tilstand, husket, plan gemt), programgrænse, ud (tilstand først), hvile, regulering: OK')

    # ---- inv. 4: accepteret ≠ udført ----------------------------------------------------------------------------------------------------
    hass, V = await ny(doev=True)  # Deye viser Export First, men sælger ikke
    for _ in range(4):  # (1.1.3: bekræftelsen fejler først efter BEKRAEFT_S = 90 s – runden ved 120 s)
        await runde(hass, V)
    assert V.st(WM) == EF and not issue(hass, BS.IND), '1.1.3: ikke ud før BEKRAEFT_S'
    for _ in range(1):
        await runde(hass, V)
    assert V.st(WM) == CT and V.st(BS.AKTIV) == 'off' and issue(hass, BS.IND), ('inv. 4: intet salg målt → ud + reparation', V.st(WM))
    hass, V = await ny()
    await ind(hass, V)
    V.f['afvis'] = True  # tilstanden kan ikke sættes tilbage
    n = len(V.log)
    await runde(hass, V, p_batt=0, p_net=500)
    assert V.st(WM) == EF and V.st(BS.AKTIV) == 'on' and issue(hass, BS.UD), 'inv. 4: står stadig i Export First'
    assert all(V.prog(i)[1] == 0 for i in range(1, 7)) and not V.brud, ('alle programmer sikre, ingen standardværdier', [V.prog(i) for i in range(1, 7)], V.brud)
    V.S('switch.wattlas_netladning', 'on')
    await K.kald(hass, 'emhass_selvforbrug')
    assert all(V.prog(i)[1] == 0 for i in range(1, 7)) and not K._givet_tilbage(hass) and not V.brud, 'selvforbruget skriver ikke reserven/afladegrænsen'
    assert V.st('switch.wattlas_netladning') == 'off', 'S7: selvforbruget slår netladningen fra, også når salget ikke kan stoppes'
    V.f['kast_tal'] = {'number.wattlas_program_1_power'}; V.S('number.wattlas_program_1_power', 500); V.S('number.wattlas_program_2_power', 500)
    await runde(hass, V, p_batt=0, p_net=500)
    assert V.prog(2)[1] == 0, 'S4/S8: en fejl i én skrivning stopper ikke "alle sikre"'
    V.f['kast_tal'] = set()
    V.f['afvis'] = False
    await runde(hass, V, p_batt=0, p_net=500)
    assert V.st(WM) == CT and V.st(BS.AKTIV) == 'off' and not issue(hass, BS.UD), 'ud, når den tager imod igen'
    hass, V = await ny()
    await ind(hass, V)
    V.f['lyver'] = True  # tilstanden siger ude, men batteriet sælger videre
    n = len(V.log)
    for _ in range(4):  # (K12: ud bekræftes inden for 120 s, ikke 60 – endnu intet nyt forsøg)
        await runde(hass, V, p_batt=0, p_net=500)
    assert not issue(hass, BS.UD) and V.log[n:].count(('valg', WM, CT)) == 1, 'K12: ingen reparation og intet nyt forsøg før 120 s'
    for _ in range(2):
        await runde(hass, V, p_batt=0, p_net=500)
    assert V.st(BS.AKTIV) == 'on' and issue(hass, BS.UD) and all(V.prog(i)[1] == 0 for i in range(1, 7)), ('inv. 4: ud bekræftes på målt effekt', V.st(BS.AKTIV))
    assert V.log[n:].count(('valg', WM, CT)) == 2, ('inv. 6: tilstanden kun skrevet ved ud og ved det nye forsøg', skriv(V, n))
    assert all(V.prog(i)[0] >= 60 for i in range(1, 7)), ('inv. 1: alle sikre = også SOC ≥ nuværende', [V.prog(i) for i in range(1, 7)])
    assert not K._givet_tilbage(hass)
    V.f['lyver'] = False
    await runde(hass, V, p_batt=0, p_net=500)
    assert V.st(BS.AKTIV) == 'off' and not issue(hass, BS.UD)
    hass, V = await ny()  # S10: målingen fryser på salgets tal – ud kan ikke bekræftes; nye forsøg efter 2, 5 og 15 min, ikke hvert 1½ min
    await ind(hass, V)
    V.f['frys'] = True
    n = len(V.log)
    for _ in range(44):  # 22 min
        await runde(hass, V, p_batt=0, p_net=500)
    assert V.log[n:].count(('valg', WM, CT)) == 3 and V.st(BS.AKTIV) == 'on', ('S10: længere mellem forsøgene på ud', V.log[n:].count(('valg', WM, CT)))
    assert len(skriv(V, n)) <= 3 + 12, ('S10: få skrivninger, mens ud ikke kan bekræftes', len(skriv(V, n)))
    for doev in ('number.wattlas_program_1_power', 'number.wattlas_program_2_soc', 'number.wattlas_program_6_power'):  # (6 = det aktive kl. 22)
        hass, V = await ny(doev_tal={doev})  # et program tager ikke imod: ingen Export First
        for _ in range(3):
            await runde(hass, V)
        assert ('valg', WM, EF) not in V.log and V.st(BS.AKTIV) == 'off' and not V.brud, (doev, 'inv. 1/2: et program ikke læst tilbage → ingen Export First')
        assert doev.endswith('6_power') or sum(1 for x in V.log if x[:2] == ('tal', doev)) == 1, (doev, 'inv. 6: et mislykket forsøg giver hvile')
        assert all(V.prog(i) == (15, STD_W) for i in range(1, 6)), (doev, 'S8/K5: de andre programmer tilbage til selvforbrugets værdier')
    hass, V = await ny()  # brugeren skifter selv tilstand under salget: den er det nye valg, og Wattlas skriver ikke den gamle tilbage
    await ind(hass, V)
    n = len(V.log)
    V.S(WM, LOAD); V.fysik()
    for _ in range(9):  # (planen sælger stadig: ingen Export First oven i brugerens valg – først efter hvilen)
        await runde(hass, V)
    assert ('tekst', BS.BRUGERENS, LOAD) in V.log[n:] and V.st(BS.AKTIV) == 'off' and not any(x[0] == 'valg' for x in V.log[n:]), V.log[n:]
    assert V.st(BS.BRUGERENS) == '' and all(V.prog(i) == (15, STD_W) for i in range(1, 6)), 'S6: givet tilbage (programmerne normale) – den huskede glemt'
    hass, V = await ny()  # solen sender ud, når salget er slut: ud er bekræftet (eksporten er solens, ikke batteriets)
    await ind(hass, V)
    V.f['pv'] = 3000; V.f['hus'] = 1500; V.fysik()  # (batteriet dækker huset, mens solen sender ud: kun solens eksport ud over afladningen)
    await runde(hass, V, p_batt=0, p_net=-3000)
    assert V.st(WM) == CT and V.st(BS.AKTIV) == 'off' and float(V.st(BS.NET)) <= -2500, 'inv. 4: ud bekræftet trods solens eksport'
    V.S(BS.BRUGERENS, EF)
    assert BS._brugerens(hass, WM) == CT, 'inv. 3: aldrig Export First som brugerens'
    print('Inv. 4: døv tilstand, afvist tilstand, løgn om tilstanden, døve programmer, brugerens eget skift, sol efter salg: OK')

    # ---- inv. 5: hver stop-betingelse → straks ud (ukendt = ud) --------------------------------------------------------------------------------
    STOP = [('salgspris 0', {'sensor.emhass_ui_salgspris': 0}, {}), ('salgspris ukendt', {'sensor.emhass_ui_salgspris': 'unknown'}, {}),
            ('solsalg stoppet', {'binary_sensor.wattlas_solsalg_stoppet': 'on'}, {}), ('solsalg ukendt', {'binary_sensor.wattlas_solsalg_stoppet': 'unavailable'}, {}),
            ('regel solsalg_stop', {'sensor.wattlas_aktiv_regel': 'solsalg_stop'}, {}), ('skygge', {'switch.wattlas_skygge': 'on'}, {}),
            ('ikke overtaget', {'switch.emhass_har_overtaget': 'off'}, {}), ('indstilling fra', {BS.INDSTILLING: 'off'}, {}),
            ('SOC ved målet', {}, {'maal': 58}), ('reserve', {'number.wattlas_reserve': 60}, {}), ('plan reserve', {}, {'selected': {'mode': 'Reserve', 'age': 800}}), ('plan gammel', {}, {'selected': {'age': 720}}),
            ('ingen plan', {}, {'selected': {'mode': 'Ingen'}}),
            ('måling ukendt', {BS.NET: 'unavailable'}, {}), ('pv ukendt', {BS.PV: 'unknown'}, {}),
            ('fasegrænse', {'sensor.emhass_m_external_ct_w_l2': 6000}, {}), ('hovedsikring', {'number.wattlas_sikring_a': 25,
                                                                                            'sensor.emhass_m_external_ct_w_l1': -5900}, {}),
('fase ukendt', {'sensor.emhass_m_grid_current_v_l3': 'unknown'}, {}),
            ('tilsidesat', {}, {'ts': 'brug'}), ('storm', {}, {'storm': {'paa': True, 'r': 80, 'lad': False}}), ('elbil', {}, {'elbil': True}),
            ('fuldladning', {}, {'fuld_aktiv': True}), ('styrekanal/data', {}, {'drift_ok': False}), ('import', {}, {}),
            ('fase nan', {'sensor.emhass_m_external_ct_w_l2': 'nan'}, {}), ('spænding nan', {'sensor.emhass_m_grid_current_v_l1': 'nan'}, {}),
            ('fasegrænse 0', {'number.wattlas_fase_graense_a': 0, **{f'sensor.emhass_m_external_ct_w_l{i}': -900 for i in (1, 2, 3)}}, {}),
            ('fasegrænse ukendt', {'number.wattlas_fase_graense_a': 'unknown'}, {}), ('eksportloft 0', {'number.wattlas_maks_eksport_w': 0}, {}),
            ('afladeeffekt under MIN_W', {'number.wattlas_maks_afladeeffekt_w': 500}, {}), ('fuld hvile', {}, {'fuld_hvile': True}),
            ('styring fra', {'switch.emhass_styring_aktiv': 'off'}, {}), ('1 % over målet', {BS.SOC: 61}, {'maal': 60})]
    for navn, st, vk in STOP:
        hass, V = await ny()
        await ind(hass, V)
        if navn == 'import':
            V.f['net_ekstra'] = 3500; V.fysik()  # huset trækker mere end salget: nettet importerer
        for e, x in st.items():
            V.S(e, x)
        n = len(V.log)
        v = v_(V, **vk)
        if 'selected' in vk:
            v['selected'] = {**v_(V)['selected'], **vk['selected']}
        await RG.koer(hass, v)
        await hass.async_block_till_done()
        assert V.st(WM) == CT, (navn, 'inv. 5: straks ud', V.st(WM), skriv(V, n))
        assert skriv(V, n)[0] == ('valg', WM, CT) and not V.brud, (navn, skriv(V, n)[:3], V.brud)
    # review 1.1.2 fund 4: salget selv giver eksport over fasegrænsen (enfaset) – ud, og intet nyt forsøg før næste halvtime (ellers ind og ud
    # hver 5. min: 30 s over fasegrænsen hver gang)
    hass, V = await ny()
    await ind(hass, V)
    n = len(V.log)
    for _ in range(70):
        V.S('sensor.emhass_m_external_ct_w_l1', -6000 if V.st(WM) == EF else 300)
        await runde(hass, V)
    assert V.log[n:].count(('valg', WM, EF)) == 1, ('fasegrænsen ved eksport: højst ét forsøg pr. halvtime (35 min: kl. 22:30)', V.log[n:].count(('valg', WM, EF)))
    hass, V = await ny()
    await ind(hass, V)
    assert BS.grund(Laeser(hass), v_(V, drift_ok=False)) is not None, 'data/styrekanal (reguleringen går ellers selv i selvforbrug)'
    assert BS.grund(Laeser(hass), {**v_(V), 'selected': {'mode': 'Reserve', 'valid': True, 'age': 330}}) is None, 'halvtimeskiftet: en 5 min gammel plan sælger videre'
    hass.data['wattlas_noedstop'].doed = True
    assert BS.grund(Laeser(hass), v_(V)) == 'Wattlas styrer ikke', 'nødstoppet aktivt'
    print(f'Inv. 5: {len(STOP) + 1} stop-betingelser giver straks ud (tilstanden først): OK')

    # ---- inv. 2: nedlukning og genstart – tilstanden før nedlukningen, efter start ud før noget andet --------------------------------------
    hass, V = await ny()
    await ind(hass, V)
    n = len(V.log)
    assert not await BS.ud(hass, nedlukning=True)
    assert skriv(V, n) == [('valg', WM, CT)] and V.st(BS.AKTIV) == 'on', ('nedlukning: kun tilstanden – AKTIV huskes', skriv(V, n))
    V.S(WM, EF)  # (værste tilfælde: skrivningen nåede ikke frem før genstarten)
    hass.data.pop(BS.DATA)
    n = len(V.log)
    BS.opret(hass)  # genstart: AKTIV er husket – ud, så snart HA er startet (også uden regulering)
    await hass.async_block_till_done()
    w = skriv(V, n)
    assert w[0] == ('valg', WM, CT) and all(x[0] == 'tal' for x in w[1:]) and V.st(BS.AKTIV) == 'off', ('genstart: ud efter start, tilstanden først', w)
    V.S(BS.AKTIV, 'on'); V.S(WM, EF); V.fysik()  # … og reguleringen selv: ud før noget andet, også når planen stadig sælger (flaget først: Wattlas' eget salg)
    BS._d(hass)['genstart'] = True
    n = len(V.log)
    await runde(hass, V)
    w = skriv(V, n)
    assert w and w[0] == ('valg', WM, CT) and V.st(WM) == CT and V.st(BS.AKTIV) == 'off', ('genstart: ud før noget andet', w)
    for _ in range(9):
        await runde(hass, V)
    assert ('valg', WM, EF) not in V.log[n:], 'genstart: hvile før der sælges igen'
    # HA lukker ned (kontrol.opret's ved_stop): tilstanden sættes tilbage før genstarten
    hass, V = await ny()
    await ind(hass, V)
    K.opret(hass)
    n = len(V.log)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert skriv(V, n)[:1] == [('valg', WM, CT)], ('nedlukning: kontrol.ved_stop sætter tilstanden tilbage', skriv(V, n))
    src = (REPO / 'custom_components/wattlas/kerne.py').read_text(encoding='utf-8')
    assert 'batterisalg.opret(hass)' in src.split('async def async_setup(', 1)[1].split('async def ', 1)[0], 'kernen tilmelder genstart-udgangen'
    # flaget tabt eller slået fra udefra, mens inverteren står i Export First: tilstand = EF + husket brugertilstand er beviset – ud først
    for vej in ('regulering', 'selvforbrug', 'stub'):
        hass, V = await ny()
        await ind(hass, V)
        V.S(BS.AKTIV, 'off')
        n = len(V.log)
        assert BS.saelger(hass) and BS.i_plan(hass) == (WM, CT), vej
        if vej == 'regulering':
            await runde(hass, V)
        elif vej == 'selvforbrug':
            await K.kald(hass, 'emhass_selvforbrug')
        else:
            assert NP.lav(hass, MAPPE, M.for_opsaetning(hass.data['wattlas_opsaetning']))['inverter'][0][:3] == gendan(CT)
            continue
        w = skriv(V, n)
        assert w[0] == ('valg', WM, CT) and V.st(WM) == CT and not V.brud, (vej, 'flaget væk: tilstanden ud før programmerne', w[:3], V.brud)
    # Fable-review 6/12 fund 1: indstillingen slået fra midt i et salg – stubbens plan har stadig tilstanden først og salgsvagten (SunMate:
    # vagten følger ellers indstillingen, review 1.1.1 F2 – men aldrig mens Wattlas selv kan have sat salgsvalget)
    hass, V = await ny()
    await ind(hass, V)
    V.S(BS.INDSTILLING, 'off')
    plan = NP.lav(hass, MAPPE, M.for_opsaetning(hass.data['wattlas_opsaetning']))['inverter']
    assert plan[0][:3] == gendan(CT) and sum(1 for k in plan if k[1] == 'set_value' and k[2].get('value') == 0 and f"{ER(EF)} and" in k[3]) == 6, \
        ('indstillingen fra midt i et salg: planen sætter stadig tilstanden tilbage først', plan[0])
    print('Inv. 2: nedlukning (tilstanden; ved_stop) og genstart (ud først, hvile), flaget væk (EF + husket = vores): OK')

    # ---- inv. 2 + 3: stubbens nødstop (død kerne) afspiller tilstanden først; programmer kun når den er ude; tjekket kræver brugerens ------
    hass, V = await ny()
    d = hass.data['wattlas_opsaetning']
    prox = M.for_opsaetning(d)
    for i in range(1, 7):
        if SM:
            V.S(f'switch.{P}_charge_p{i}', 'off')
        elif ESP:
            V.S(f'switch.{P}_time_point_{i}_charge_enable', 'off')
        else:
            V.S(f'select.{P}_program_{i}_charging', 'Disabled')
        V.S(f'{PROG}{i}_{"capacity" if ESP or SM else "soc"}', 30, {'min': 0, 'max': 100}); V.S(f'{PROG}{i}_power', 3000 if i == 6 else 0, {'min': 0, 'max': 20000})
    V.S(f'switch.{P}_{"grid_charge" if ESP or SM else "battery_grid_charging"}', 'off'); V.S(f'switch.{P}_{"solar_sell" if ESP or SM else "export_surplus"}', 'on')
    V.S('switch.emhass_styring_aktiv', 'unavailable')
    ingen = NP.lav(hass, MAPPE, prox)
    assert not any(k[2].get('entity_id') == WM for k in ingen['inverter']) and WM not in ingen['tjek'], 'uden salg: planen som før'
    # død kerne: Wattlas' egne entiteter er utilgængelige – også indstillingen (Fable-review 6/12 fund 1: med den stående "on" så testen
    # ikke, at SunMates plan hverken fik tilstanden først eller salgsvagten) – flaget og brugerens tilstand er gemt i Wattlas' lager
    V.S(BS.INDSTILLING, 'unavailable'); V.S(WM, EF); V.S(BS.AKTIV, 'unavailable')
    hass.data[indstilling.LAGER] = (None, {BS.AKTIV: ['on', V.nu.isoformat()], BS.BRUGERENS: [LOAD, V.nu.isoformat()]})
    plan = NP.lav(hass, MAPPE, prox)
    assert plan['inverter'][0][:3] == gendan(LOAD), plan['inverter'][0]
    norm = [k for k in plan['inverter'] if k[1] == 'set_value' and k[2]['value'] != 0 and k[2]['entity_id'] != WM]
    nul = [k for k in plan['inverter'] if k[1] == 'set_value' and k[2]['value'] == 0]
    assert norm and all(f"not {ER(EF)}" in k[3] and GP in k[3] and BP in k[3] for k in norm),         'stub: normale værdier kun uden for Export First og når batteriet målt ikke sælger (S13)'
    assert len(nul) == 6 and all(f"{ER(EF)} and" in k[3] for k in nul), 'stub: i Export First effekt 0 i alle seks (S13)'
    V.S(BS.BRUGERENS, EF); hass.data[indstilling.LAGER][1][BS.BRUGERENS] = [EF, V.nu.isoformat()]
    assert BS.i_plan(hass) == (WM, CT), 'aldrig Export First som brugerens i planen'
    hass.data[indstilling.LAGER][1][BS.BRUGERENS] = [LOAD, V.nu.isoformat()]; V.S(BS.BRUGERENS, 'unavailable')
    assert ER(LOAD) in plan['tjek'] and ER(LOAD) in plan['tjek_mild'] and WM not in plan['tjek'].replace(ER(LOAD), ''), 'tjekket: tilstanden én gang'
    ns = Noedstop(hass, types.SimpleNamespace(async_save=lambda p: asyncio.sleep(0)), plan)
    V.f['afvis'] = True; n = len(V.log)
    await ns._afspil('inverter')
    assert [x for x in V.log[n:] if x[0] == 'tal'] == [('tal', f'{PROG}6_power', 0.0)] and not ns._tjek(),         ('stub: står den i Export First, skrives kun effekt 0 (S13)', V.log[n:])
    V.S(WM, 'unknown'); n = len(V.log)
    await ns._afspil('inverter')
    assert not any(x[0] == 'tal' and x[2] != 0 for x in V.log[n:]), ('stub: ukendt tilstand – ingen normale værdier', V.log[n:])
    V.S(WM, EF)
    V.f['afvis'] = False; V.S(BP, 3000); V.S(GP, -2900); n = len(V.log)
    await ns._afspil('inverter'); await hass.async_block_till_done()
    # (netladningen "fra" sendes første gang uanset visningen – 1.1.10)
    assert [x for x in skriv(V, n) if not x[1].endswith('_charging')] == [('valg', WM, LOAD)] and not ns._tjek(), ('stub: batteriet sælger stadig (målt) – ingen normale værdier (S13)', skriv(V, n))
    V.S(BP, 1500); V.S(GP, 0); n = len(V.log)
    await ns._afspil('inverter')
    w = [x for x in skriv(V, n) if not x[1].endswith('_charging')]
    assert w and all(x[0] == 'tal' for x in w) and ns._tjek(), ('stub: tilstanden først, så programmerne', w)
    hass.data[indstilling.LAGER] = (None, {})
    if SM:  # review 1.1.1 F2 med død kerne: intet gemt om indstillingen = som slået fra (ingen vagt på det antagne tal)
        assert WM not in str(NP.egen_plan(hass, d)['inverter']), 'SunMate, død kerne, indstillingen ikke gemt: ingen fremmed-vagt (F2)'
    hass.data[indstilling.LAGER] = (None, {BS.INDSTILLING: ['on', V.nu.isoformat()]})  # (indstillingen er utilgængelig, men gemt som slået til)
    ep = NP.egen_plan(hass, d)['inverter']
    assert not any(k[2].get('entity_id') == WM for k in ep), 'intet husket: ingen tilstand i planen'
    V.S(WM, EF); n = len(V.log)
    await Noedstop(hass, types.SimpleNamespace(async_save=lambda p: asyncio.sleep(0)), {'inverter': ep})._afspil('inverter')
    assert all(x[2] == 0 for x in skriv(V, n) if x[1].endswith('_power')) and any(x[1].endswith('_power') for x in skriv(V, n)),         ('S13: død kerne uden husket salg, inverteren i Export First – effekt 0, aldrig standardværdierne', skriv(V, n))
    print('Inv. 2/3: stubbens plan (død kerne, gemt tilstand) – tilstanden først, programmer kun bagefter, tjekket kræver brugerens: OK')

    # ---- inv. 7: eksport under batterisalg er ikke soloverskud ---------------------------------------------------------------------------------
    hass, V = await ny()
    L = Laeser(hass)
    V.S(VV.SOL_W, 1500); V.S(VV.BILLIGST, 'fra')
    assert VV.krav(L, -3000), 'uden salg: soloverskud'
    V.S(BS.NET, -3000); VV.sol_spor(hass); assert VV.SOL_START in hass.data
    V.S(BS.AKTIV, 'on')
    assert not VV.krav(Laeser(hass), -3000), 'inv. 7: varmtvandets sol-krav er falsk under batterisalg'
    VV.sol_spor(hass); assert VV.SOL_START not in hass.data, 'inv. 7: soloverskuddets ur nulstilles'
    print('Inv. 7: varmtvandets sol-krav og sol-ur under batterisalg (laderen: test_lader_ha): OK')

    # ---- inv. 8: kun med indstillingen, kun Deye via Solarman, kun når planen sælger; planen låst ellers ---------------------------------
    for kanal in ('deye', 'deye_parallel', 'deye_esphome', 'sunmate', 'growatt', 'huawei'):  # (Deye via Solarman, ESPHome, SunMate – og 1.1.3 Growatt/SPH –
        hass, V = await ny()                                                        #  har en arbejdstilstand; deres valg findes ikke her)
        hass.data['wattlas_opsaetning'] = {'kanal': kanal, 'prefix': P}
        kan = kanal == KANAL  # (de falske entiteter er denne kørsels kanals)
        # (1.1.5: også Huawei – kanalens eget valg; Deye parallel stadig ikke)
        assert (BS.entitet(hass) is not None) == (kanal in ('deye', 'deye_esphome', 'sunmate', 'growatt', 'huawei')) and BS.tilladt(Laeser(hass)) == kan, kanal
        for _ in range(3):
            await runde(hass, V)
        assert (('valg', WM, EF) in V.log) == kan, (kanal, V.log[-3:])
    hass, V = await ny()
    V.S(BS.INDSTILLING, 'off')
    for _ in range(3):
        await runde(hass, V)
    assert not any(x[0] == 'valg' for x in V.log) and not BS.tilladt(Laeser(hass)), 'indstillingen fra: Wattlas rører aldrig tilstanden'
    p = {'intervaller': 4, 'pv': [0] * 4, 'koeb': [1] * 4, 'salg': [1] * 4}
    assert BE.basis(Laeser(hass), p, 50, 100, 5000, 5000)['set_nodischarge_to_grid'] is True, 'planen låst uden indstillingen'
    V.S(BS.INDSTILLING, 'on')
    assert BE.basis(Laeser(hass), p, 50, 100, 5000, 5000)['set_nodischarge_to_grid'] is False, 'planen må sælge med indstillingen'
    V.S(WM, CT, UDEN_EF)
    assert BE.basis(Laeser(hass), p, 50, 100, 5000, 5000)['set_nodischarge_to_grid'] is True, 'en inverter uden Export First: låst'
    V.S(WM, CT, WM_ATTR)
    for navn, vk in (('ingen afladning', dict(p_batt=120, p_net=-2800)), ('ingen eksport', dict(p_batt=3000, p_net=-100)),
                     ('kun sol ud', dict(p_batt=3000, p_net=-2800, pv=3000))):
        hass, V = await ny(pv=vk.pop('pv', 0))
        for _ in range(3):
            await runde(hass, V, **vk)
        assert ('valg', WM, EF) not in V.log, (navn, 'planen sælger ikke fra batteriet')
    hass, V = await ny()  # brugerens egen tilstand er Export First: Wattlas sælger ikke og husker den ikke
    V.S(WM, EF)
    await runde(hass, V)
    assert V.st(BS.AKTIV) == 'off' and V.st(BS.BRUGERENS) == 'unknown' and not any(x[0] == 'valg' for x in V.log), 'brugerens egen Export First'
    assert all(V.prog(i)[1] == 0 for i in range(1, 7)) and issue(hass, BS.FREMMED), ('brugerens egen Export First: programmerne sikre (fra udgangspunktets standardværdier)', [V.prog(i) for i in range(1, 7)])
    async with BS._laas(hass):  # (kapløb: tilstanden skifter til Export First, mens ind venter på låsen – ind selv må aldrig huske den)
        assert await BS._ind(hass, Laeser(hass), v_(V)) and V.st(BS.BRUGERENS) == 'unknown' and ('valg', WM, EF) not in V.log, 'ind: brugerens Export First'
    print('Inv. 8: indstilling, kanal (kun Deye via Solarman og ESPHome), planens salg og den låste plan: OK')

    # ---- de rene dele: effekten og målet ----
    hass, V = await ny()
    L = Laeser(hass)
    V.S(BS.BATT, 0)  # (batteriet står stille før salget: hele grænsen er luft – A2)
    assert BS.maal_soc(L, {'maal': 22}) == 25 and BS.maal_soc(L, {'maal': 5}) == 15, 'målet rundes op og er mindst reserven'
    v = v_(V, p_batt=9000, p_net=-8000)
    assert BS.effekt(L, v, None, 0, 0) == 8000, 'højst afladeeffekten'
    V.S('number.wattlas_maks_eksport_w', 4000)
    assert BS.effekt(L, v, None, 0, 0) == 4000 and BS.effekt(L, v, 6000, 0, 10) == 4000, 'højst eksportloftet – også en tidligere højere'
    V.S(BS.NET, -1000); assert BS.effekt(L, v, 3000, 0, 100) == 4000, 'reguleret op: aldrig over eksportloftet'
    V.S(BS.NET, -3000); assert BS.effekt(L, v_(V, p_batt=3000, p_net=-2000), 3000, 0, 100) == 2000, 'for meget ud: ned'
    assert BS.effekt(L, v_(V, p_batt=3000, p_net=-2000), 3000, 50, 100) == 3000, 'højst hvert minut'
    print('Effekt og mål: OK')
    await fable_0512()


async def fable_0512():
    # ---- Fable-review 5/12 (FABLE_REVIEW_05-12_sikkerhed.md S1–S13, _korrekthed.md K1–K16) ------------------------------------------------
    # S1/K1: flaget tændt på en kanal uden arbejdstilstand – reguleringen og selvforbruget skriver som før, flaget ryddes
    for kanal in ('spf', 'deye_parallel'):  # (1.1.3: Growatt har nu et salgsvalg; 1.1.5: Huawei også)
        hass, V = await ny()
        hass.data['wattlas_opsaetning'] = {'kanal': kanal, 'prefix': P}
        V.S(BS.AKTIV, 'on'); V.S('switch.wattlas_netladning', 'on'); V.S('switch.emhass_netladning_p6', 'on')
        assert not BS.saelger(hass), kanal
        await runde(hass, V, p_batt=0, p_net=500)
        assert V.st('switch.wattlas_netladning') == 'off' and V.st(BS.AKTIV) == 'off', (kanal, 'S1: reguleringen kører (netladningen fra), flaget ryddet')
        V.S(BS.AKTIV, 'on'); V.S('switch.wattlas_netladning', 'on')
        await K.kald(hass, 'emhass_selvforbrug')
        assert V.st('switch.wattlas_netladning') == 'off' and K._givet_tilbage(hass), (kanal, 'S1: selvforbruget giver tilbage')
    # S2: rammen med Export First er sendt, men svaret kommer aldrig (HA viser stadig brugerens) – og så slås styringen fra
    hass, V = await ny()
    V.f['haeng'] = True
    t = hass.async_create_task(RG.koer(hass, v_(V)))
    for _ in range(300):
        await asyncio.sleep(0.01)
        if V.f.get('fysisk') == EF:
            break
    assert V.f.get('fysisk') == EF and V.st(WM) == CT and V.st(BS.AKTIV) == 'on' and float(V.st(BS.NET)) < -2000, 'S2: inverteren sælger, HA ved det ikke'
    t.cancel()
    await asyncio.gather(t, return_exceptions=True)
    V.f['haeng'] = False
    n = len(V.log)
    await K.kald(hass, 'emhass_selvforbrug')
    assert skriv(V, n)[:1] == [('valg', WM, CT)] and V.f.get('fysisk') in (None, CT), ('S2: tilstanden skrives, selv om HA allerede viser brugerens', skriv(V, n))
    assert float(V.st(BS.NET)) >= 0 and V.st(BS.AKTIV) == 'off' and K._givet_tilbage(hass) and not V.brud
    # S2 (b): oprydningen stopper et salg, også når "har overtaget" er slukket
    hass, V = await ny()
    await ind(hass, V)
    V.S('switch.emhass_styring_aktiv', 'off'); V.S('switch.emhass_har_overtaget', 'off')
    n = len(V.log)
    await K.oprydning(hass)
    assert skriv(V, n)[:1] == [('valg', WM, CT)] and V.st(BS.AKTIV) == 'off', ('S2: oprydningen', skriv(V, n))
    # S3: et salg under MIN_W kan ikke bekræftes – det sælges ikke; effekten går ikke under MIN_W
    for pb, pn in ((550, -2800), (3000, -500)):
        hass, V = await ny()
        for _ in range(3):
            await runde(hass, V, p_batt=pb, p_net=pn)
        assert ('valg', WM, EF) not in V.log, (pb, pn, 'S3: under MIN_W afladning eller eksport sælges der ikke')
    assert BS.effekt(Laeser(hass), v_(V, p_batt=3000, p_net=-200), None, 0, 0) == BS.MIN_W
    hass, V = await ny(doev=True)
    await runde(hass, V)
    V.S('number.wattlas_program_6_power', 'unavailable')
    await runde(hass, V)
    assert not BS._d(hass).get('bekraeftet'), 'S3: intet salg målt = ikke bekræftet (heller ikke med et ukendt program)'
    # S4: en anden fejl end HomeAssistantError (timeout fra Solarman) ved ud – og midt i ind
    hass, V = await ny()
    await ind(hass, V)
    V.f['kast'] = (CT,)
    await runde(hass, V, p_batt=0, p_net=500)
    assert V.st(WM) == EF and issue(hass, BS.UD) and all(V.prog(i)[1] == 0 for i in range(1, 7)) and not V.brud, 'S4: timeout = afvist – alle sikre + reparation'
    hass, V = await ny()
    V.f['kast'] = (EF,)
    await runde(hass, V)
    assert V.st(WM) == CT and V.st(BS.AKTIV) == 'off' and issue(hass, BS.IND) and all(V.prog(i) == (15, STD_W) for i in range(1, 6)), \
        ('S4: Export First kaster – ud, og programmerne tilbage', [V.prog(i) for i in range(1, 7)])
    hass, V = await ny()

    async def gem_kaster(plan):
        raise RuntimeError('lageret')
    hass.data['wattlas_noedstop'].gem = gem_kaster
    await runde(hass, V)
    assert ('valg', WM, EF) not in V.log and V.st(BS.AKTIV) == 'off' and all(V.prog(i) == (15, STD_W) for i in range(1, 6)), 'S4: en fejl midt i ind → ud'
    # S5: flaget eller den huskede tilstand lander ikke – ingen Export First
    for doev in (BS.AKTIV, BS.BRUGERENS):
        hass, V = await ny(doev_tal={doev})
        for _ in range(3):
            await runde(hass, V)
        assert ('valg', WM, EF) not in V.log and issue(hass, BS.IND) and all(V.prog(i) == (15, STD_W) for i in range(1, 6)), (doev, 'S5')
    hass, V = await ny(doev_tal={BS.AKTIV})  # … også når nødstoppets plan står med tilstanden først fra et tidligere salg (gem gemmer intet nyt)
    hass.data['wattlas_noedstop'].plan = {'inverter': [gendan(CT)]}

    async def gem_intet(plan):
        pass
    hass.data['wattlas_noedstop'].gem = gem_intet
    await runde(hass, V)
    assert ('valg', WM, EF) not in V.log, 'S5: flaget læses tilbage – ikke kun planen'
    for vej in ('regulering', 'oprydning'):
        hass, V = await ny()
        await ind(hass, V)
        V.S('switch.wattlas_skygge', 'on'); V.S('switch.emhass_har_overtaget', 'off')
        if vej == 'oprydning':
            V.S('switch.emhass_styring_aktiv', 'off')
        n = len(V.log)
        if vej == 'regulering':
            await runde(hass, V)
        else:
            await K.oprydning(hass)
        assert skriv(V, n) == [('valg', WM, CT)] and V.st(BS.AKTIV) == 'off' and V.st(BS.BRUGERENS) == '', \
            (vej, 'skygge: kun Wattlas\' eget salg afsluttes (tilstanden) – ingen programmer; glemt', skriv(V, n))
    # S6/K2: givet tilbage → den huskede glemt; en senere Export First er brugerens: i skygge skrives intet, med indstillingen fra kun sikre programmer
    hass, V = await ny()
    await ind(hass, V)
    await runde(hass, V, p_batt=0, p_net=500)
    assert V.st(BS.AKTIV) == 'off' and V.st(BS.BRUGERENS) == '' and all(V.prog(i) == (15, STD_W) for i in range(1, 6)), 'S6: glemt, når givet tilbage'
    V.S('switch.wattlas_skygge', 'on'); V.S('switch.emhass_har_overtaget', 'off'); V.S(WM, EF); V.fysik()
    n = len(V.log)
    for _ in range(3):
        await runde(hass, V)
    await K.kald(hass, 'emhass_selvforbrug'); await K.oprydning(hass)
    assert skriv(V, n) == [], ('S6: skygge – intet skrives til inverteren', skriv(V, n))
    V.S('switch.wattlas_skygge', 'off'); V.S('switch.emhass_har_overtaget', 'on'); V.S(BS.INDSTILLING, 'off')
    V.S('switch.wattlas_netladning', 'on')
    n = len(V.log)
    await runde(hass, V)
    if SM:  # review 1.1.1 F2: SunMate med indstillingen fra – at tallet 0 er salg, er antaget, så ingen fremmed-vagt (styringen kører som før)
        assert not any(x[0] == 'valg' for x in V.log[n:]) and not issue(hass, BS.FREMMED) and not BS.fremmed_aktiv(hass), \
            ('F2: SunMate med indstillingen fra – ingen fremmed-vagt', [V.prog(i) for i in range(1, 7)])
        V.S(BS.INDSTILLING, 'on'); V.S('switch.wattlas_netladning', 'on'); n = len(V.log)
        await runde(hass, V)  # (med indstillingen til gælder vagten – resten af prøven som for Deye)
    assert V.st('switch.wattlas_netladning') == 'off', 'S1/S7: tager batterisalget runden, er netladningen fra'
    assert not any(x[0] == 'valg' for x in V.log[n:]) and all(V.prog(i)[1] == 0 for i in range(1, 7)) and issue(hass, BS.FREMMED), \
        ('brugerens egen Export First (indstillingen fra): tilstanden røres ikke, programmerne sikre, reparation', [V.prog(i) for i in range(1, 7)])
    V.S('switch.wattlas_netladning', 'on')
    await K.kald(hass, 'emhass_selvforbrug')
    assert not K._givet_tilbage(hass) and all(V.prog(i)[1] == 0 for i in range(1, 7)) and not any(x[0] == 'valg' for x in V.log[n:]), \
        'selvforbruget i brugerens Export First: ingen standardværdier – og (audit 5/12 A3) ikke givet tilbage, mens programmerne står på 0 W'
    assert not any(x[2] >= STD_W for x in skriv(V, n) if x[0] == 'tal'), ('aldrig standardværdierne i Export First (V.brud: brugerens skift fandt dem)', skriv(V, n))
    V.S(WM, CT); await runde(hass, V)
    assert not issue(hass, BS.FREMMED) and all(V.prog(i) == (15, STD_W) for i in range(1, 6)),         ('ude af Export First: reparationen væk, programmerne normale igen', [V.prog(i) for i in range(1, 7)])
    # S7/K9: netladningen fra, før programmerne skrives – og kan den ikke slås fra: ingen Export First
    hass, V = await ny()
    V.S('switch.wattlas_netladning', 'on'); V.S('switch.emhass_netladning_p6', 'on')
    await runde(hass, V)
    forste = min(i for i, x in enumerate(V.log) if x[0] == 'tal' and x[1].startswith('number.wattlas_program_'))
    assert V.st(WM) == EF and V.log.index(('kontakt', 'switch.wattlas_netladning', 'turn_off')) < forste \
        and V.log.index(('kontakt', 'switch.emhass_netladning_p6', 'turn_off')) < forste, 'S7: netladningen fra før salget'
    hass, V = await ny(doev_tal={'switch.emhass_netladning_p3'})
    V.S('switch.emhass_netladning_p3', 'on')
    for _ in range(2):
        await runde(hass, V)
    assert ('valg', WM, EF) not in V.log, 'S7: netladningen kan ikke slås fra – ingen Export First'
    # K5 (H): afladegrænsen er 0 ved stop – nødstoppets huskede afladegrænse; kendes ingen, skrives 0 W aldrig, og den huskede står, til de er normale
    hass, V = await ny()
    await ind(hass, V)
    V.S('sensor.emhass_ui_afladegraense_w', 0)
    hass.data['wattlas_noedstop'].plan = {**hass.data['wattlas_noedstop'].plan, 'aflad_w': 12000}
    await runde(hass, V, p_batt=0, p_net=500)
    assert all(V.prog(i) == (15, 12000) for i in range(1, 6)) and V.st(BS.BRUGERENS) == '', ('K5: nødstoppets afladegrænse', [V.prog(i) for i in range(1, 7)])
    hass, V = await ny()
    await ind(hass, V)
    V.S('sensor.emhass_ui_afladegraense_w', 0)
    hass.data['wattlas_noedstop'].plan = {**hass.data['wattlas_noedstop'].plan, 'aflad_w': 0}
    await K.kald(hass, 'emhass_selvforbrug')
    assert V.st(BS.AKTIV) == 'off' and V.prog(6)[1] == 3000 and V.st(BS.BRUGERENS) == CT, ('K5: 0 W skrives aldrig – ikke bekræftet normale', V.prog(6))
    V.S('sensor.emhass_ui_afladegraense_w', STD_W)
    await K.kald(hass, 'emhass_selvforbrug')
    assert all(V.prog(i) == (15, STD_W) for i in range(1, 7)) and V.st(BS.BRUGERENS) == '', 'K5: næste gang normale – så glemt'
    # S8/K5 (D): et program, der ikke tager imod: de andre tilbage til selvforbrugets værdier
    hass, V = await ny(doev_tal={'number.wattlas_program_3_power'})
    await runde(hass, V)
    assert ('valg', WM, EF) not in V.log and all(V.prog(i) == (15, STD_W) for i in range(1, 6)), ('S8', [V.prog(i) for i in range(1, 7)])
    # S10/K11: Export First uden salg – ét forsøg pr. halvtime, efter 3 i træk intet salg resten af programperioden; indstillingen fra nulstiller
    hass, V = await ny(doev=True)
    for _ in range(50):  # 25 min: første forsøg mislykkes – intet nyt i samme halvtime (K11)
        await runde(hass, V)
    assert V.log.count(('valg', WM, EF)) == 1, ('K11: intet nyt forsøg i samme halvtime', V.log.count(('valg', WM, EF)))
    for _ in range(190):  # 2 timer i alt
        await runde(hass, V)
    assert V.log.count(('valg', WM, EF)) == 3 and issue(hass, BS.LOFT) and issue(hass, BS.IND), ('S10/K11', V.log.count(('valg', WM, EF)))
    assert len(skriv(V)) <= 3 * 30, ('S10: loft over skrivningerne', len(skriv(V)))
    V.S(BS.INDSTILLING, 'off'); await runde(hass, V)
    assert not issue(hass, BS.IND) and not issue(hass, BS.LOFT) and 'fejl' not in BS._d(hass), 'K4: indstillingen fra rydder reparationerne og tællingen'
    # S10: et program, der ikke tager imod (står på 0 W efter salget / på 17 000 W i brugerens Export First), skrives ikke hver runde
    hass, V = await ny()
    await ind(hass, V)
    V.f['doev_tal'] = {'number.wattlas_program_2_power'}
    for _ in range(40):  # 20 min uden salg
        await runde(hass, V, p_batt=0, p_net=500)
    n2 = sum(1 for x in V.log if x[:2] == ('tal', 'number.wattlas_program_2_power'))
    assert 2 <= n2 <= 6 and V.st(BS.BRUGERENS) == CT, ('S10: programmerne tilbage – nye forsøg efter 5 min, ikke hver runde', n2)
    hass, V = await ny(doev_tal={'number.wattlas_program_3_power'})
    V.S(BS.INDSTILLING, 'on' if SM else 'off'); V.S(WM, EF)  # (SunMate: vagten kun med indstillingen til – review 1.1.1 F2)
    for _ in range(40):
        await runde(hass, V)
    n3 = sum(1 for x in V.log if x[:2] == ('tal', 'number.wattlas_program_3_power'))
    assert 2 <= n3 <= 6 and V.prog(1)[1] == 0, ('S10: brugerens Export First – 0 W igen efter 5 min, ikke hver runde', n3)
    # S11: nødstoppets plan blev ikke gemt med tilstanden først – ingen Export First
    hass, V = await ny()

    async def gem_ikke(plan):
        V.log.append(('gem', None))
    hass.data['wattlas_noedstop'].gem = gem_ikke
    await runde(hass, V)
    assert ('valg', WM, EF) not in V.log and V.st(BS.AKTIV) == 'off' and issue(hass, BS.IND), 'S11'
    # K15: målet nået, men næste halvtime sælger også – tilstanden ud (målt stop), programmerne står sikre til da, og ind igen koster få skrivninger
    for igen in (True, False):
        hass, V = await ny()
        slot = (V.nu.timestamp() // 1800 + 1) * 1800
        V.S('sensor.emhass_gemt_plan', 'x', {'schema': 1, 'rows': [[slot, 3000, -2800, 20]]})
        await ind(hass, V)
        while V.nu.timestamp() < slot - 100:
            await runde(hass, V)
        V.f['soc'] = 31; V.fysik()
        n = len(V.log)
        await runde(hass, V)
        assert V.st(WM) == CT and skriv(V, n)[:1] == [('valg', WM, CT)] and all(V.prog(i)[1] == 0 for i in range(1, 6)), ('K15: ud ved målet', skriv(V, n))
        while V.nu.timestamp() < slot:
            await runde(hass, V)
        n = len(V.log)
        if igen:
            await runde(hass, V, maal=20)
            assert V.st(WM) == EF and len(skriv(V, n)) <= 4, ('K15: ind igen med få skrivninger', skriv(V, n))
        else:
            for _ in range(3):
                await runde(hass, V, p_batt=0, p_net=500)
            assert V.st(WM) == CT and all(V.prog(i) == (15, STD_W) for i in range(1, 6)) and V.st(BS.BRUGERENS) == '', 'K15: sælger næste halvtime ikke: normale'
    # K8: de vagter, testen før ikke ramte
    hass, V = await ny()  # genstart uden salg: det første salg efter hvilen afbrydes ikke af genstart-flaget
    BS.opret(hass); await hass.async_block_till_done()
    for _ in range(14):
        await runde(hass, V)
    assert V.st(WM) == EF and BS._d(hass).get('bekraeftet') and V.log.count(('valg', WM, EF)) == 1, 'genstart uden salg: salget afbrydes ikke'
    hass, V = await ny()  # genstart midt i et salg, hvor udgangen ved start mislykkes: reguleringen går ud før noget andet
    await ind(hass, V)
    hass.data.pop(BS.DATA); V.f['afvis'] = True
    BS.opret(hass); await hass.async_block_till_done()
    V.f['afvis'] = False
    await runde(hass, V)
    assert V.st(WM) == CT, 'genstart: ud før noget andet, også når udgangen ved start mislykkedes'
    hass, V = await ny()  # et program, der ikke læses tilbage midt i et salg (Wattlas' programskift), giver ud
    await ind(hass, V)
    V.f['doev_tal'] = {'number.wattlas_program_1_power'}
    await runde(hass, V, per=1)
    assert V.st(WM) == CT and not V.brud, ('midt i salget: et program tager ikke imod → ud', V.brud)
    hass, V = await ny()  # en inverter uden "Export First": programmerne røres ikke
    V.S(WM, CT, UDEN_EF)
    for _ in range(3):
        await runde(hass, V)
    assert not any(x[0] == 'tal' and x[1].endswith('_power') and x[2] == 0 for x in V.log), 'uden Export First i listen: ingen salgsprogrammer'
    hass, V = await ny()  # arbejdstilstanden utilgængelig: intet salg, intet husket
    V.S(WM, 'unavailable')
    await runde(hass, V)
    assert ('valg', WM, EF) not in V.log and V.st(BS.BRUGERENS) != 'unavailable', 'ukendt tilstand: ingen Export First'
    hass, V = await ny()  # en husket tilstand, inverteren ikke har: standarden
    await ind(hass, V)
    V.S(BS.BRUGERENS, 'Gammel tilstand')
    await runde(hass, V, p_batt=0, p_net=500)
    assert V.st(WM) == CT, 'en husket tilstand, inverteren ikke har → standarden'
    hass, V = await ny()  # 1.1.1 kanalskift: den anden kanals tilstand (Solarman "Zero Export To CT" / ESPHome "Zero export to CT") → denne kanals standard
    await ind(hass, V)
    V.S(BS.BRUGERENS, ANDEN_CT)
    assert BS.i_plan(hass) == (WM, CT), ('review 1.1.1 F4: også stubbens plan får kanalens standard, ikke den anden kanals valg', BS.i_plan(hass))
    await runde(hass, V, p_batt=0, p_net=500)
    assert V.st(WM) == CT and BS.i_plan(hass) is None and ('valg', WM, ANDEN_CT) not in V.log, 'kanalskift: aldrig den anden kanals valg'
    hass, V = await ny()  # eksporten tæller højst med batteriets afladning (fx en mikroinverter, solmålingen ikke ser)
    await ind(hass, V)
    V.f['hus'] = 0; V.f['net_ekstra'] = -3000
    await runde(hass, V, p_batt=0, p_net=-3000)
    assert V.st(BS.AKTIV) == 'off', 'eksport fra batteriet = højst batteriets afladning'
    hass, V = await ny()
    V.S(WM, EF); V.S(BS.BRUGERENS, EF)
    assert not BS.saelger(hass), 'en husket "Export First" er aldrig Wattlas\''
    # K8: koblingen beslut() → grund(): en rigtig reguleringsrunde ud fra den gemte plan sælger
    hass, V = await ny()
    slot = V.nu.timestamp() // 1800 * 1800
    for e, x in (('number.wattlas_maks_ladeeffekt_w', 8000), ('number.wattlas_maks_netimport_w', 11000), ('binary_sensor.emhass_ui_data_frisk', 'on'),
                 ('binary_sensor.emhass_styrekanal_ok', 'on'), ('datetime.emhass_plan_tid', (V.nu - timedelta(minutes=1)).isoformat()),
                 ('binary_sensor.wattlas_tilsidesaettelse_aktiv', 'off'), ('binary_sensor.wattlas_elbil_hold', 'off'), ('switch.emhass_fuld_opladning', 'off')):
        V.S(e, x)
    V.S('sensor.emhass_gemt_plan', (V.nu - timedelta(minutes=1)).isoformat(), {'schema': 1, 'rows': [[slot, 3000, -2800, 30]]})
    await RG.koer(hass); await hass.async_block_till_done(); V.fysik()
    assert V.st(WM) == EF and V.prog(6) == (30, 3000), ('K8: beslut → grund → salg', V.st(WM), V.prog(6))
    # K3: "periode følger ikke planen" slår ikke til, mens salget selv retter effekten
    from custom_components.wattlas import beskeder as BK
    for e, x in (('binary_sensor.emhass_plan_brugbar', 'on'), ('number.emhass_plan_batteri_w', 3000), ('number.emhass_plan_net_w', -1500),
                 ('number.emhass_plan_soc', 30), ('number.wattlas_program_6_power', 1600)):
        V.S(e, x)
    assert not BK.indstillingsfejl(Laeser(hass))[0], 'K3: ingen falsk alarm under salg'
    V.S(BS.AKTIV, 'off')
    assert BK.indstillingsfejl(Laeser(hass))[0], 'K3: ellers som før'
    # (20/12, set live kl. 22:27) bilen lader, og reguleringen holder med vilje batteriet på husets forbrug (elbil_hus_w): ingen falsk alarm
    hass.data[RG.HUS_INDE] = True
    assert not BK.indstillingsfejl(Laeser(hass))[0], 'bilen lader: batteriet dækker kun huset, det er ikke en fejl'
    V.S('number.wattlas_program_6_power', 9000)
    assert BK.indstillingsfejl(Laeser(hass))[0], 'bilen lader, og programmet giver mere end planen: batteriet lader bilen – alarm'
    V.S('number.wattlas_program_6_power', 1600)
    hass.data[RG.HUS_INDE] = False
    assert BK.indstillingsfejl(Laeser(hass))[0], 'uden bilens regel: som før'
    # S9/K4: reparationernes tekster findes (byg_integration), og "salget stopper ikke" kommer også som besked
    import json
    strings = json.loads((REPO / 'custom_components/wattlas/strings.json').read_text(encoding='utf-8'))
    import re
    noegler = {BS.IND, BS.UD, BS.LOFT, BS.FREMMED} | {m for f in (REPO / 'custom_components/wattlas').glob('*.py')
                                                     for m in re.findall(r'async_create_issue\(hass, DOMAIN, "([a-z_]+)"', f.read_text(encoding='utf-8'))}
    assert noegler <= set(strings['issues']), ('K4: hver reparation har en tekst', noegler - set(strings['issues']))
    hass, V = await ny()
    beskeder = []

    async def note(call):
        beskeder.append(call.data.get('title'))
    hass.services.async_register('persistent_notification', 'create', note)
    await ind(hass, V)
    V.f['afvis'] = True
    for _ in range(3):
        await runde(hass, V, p_batt=0, p_net=500)
    await hass.async_block_till_done()
    assert beskeder == ['Wattlas kan ikke stoppe salget fra batteriet'], ('S9: én besked', beskeder)
    # K7: husprognosen springer halvtimer med salg fra batteriet over (husets måling viste ca. 50 W)
    from custom_components.wattlas import historik as HI
    t0 = 1_800_000_000 // 1800 * 1800
    assert HI.salg({HI.BATT: [{'start': t0, 'mean': 1600}, {'start': t0 + 300, 'mean': 1000}, {'start': t0 + 1800, 'mean': 1600}],
                    HI.NET: [{'start': t0, 'mean': -1400}, {'start': t0 + 300, 'mean': 200}, {'start': t0 + 1800, 'mean': -100}]}) == [t0]
    hass, V = await ny()
    assert HI.salg_serier(hass, 'emhass_husforbrug_historik') == (HI.NET, HI.BATT) and HI.salg_serier(hass, 'wattlas_husforbrug_lang') == ()
    hass.data['wattlas_opsaetning'] = {'kanal': 'spf', 'prefix': P}  # (1.1.5: Huawei kan nu sælge)
    assert HI.salg_serier(hass, 'emhass_husforbrug_historik') == (), 'B3: en kanal uden arbejdstilstand henter ikke salgets serier'
    hass.data['wattlas_opsaetning'] = {'kanal': KANAL, 'prefix': P}
    start = V.nu.timestamp() // 1800 * 1800
    lt = dt_util.as_local(dt_util.utc_from_timestamp(start))
    kt = [int((lt - timedelta(days=k)).timestamp()) for k in range(1, 8)]
    V.S('sensor.emhass_husforbrug_historik', 7, {'data': [[t, 50 if i == 0 else 1000] for i, t in enumerate(kt)], 'salg': [kt[0]]})
    assert BE.hus(Laeser(hass), {'intervaller': 1}, start, None)['liste'] == [1000], 'K7: salgets halvtime tæller ikke'
    V.S('sensor.emhass_husforbrug_historik', 7, {'data': [[t, 50 if i == 0 else 1000] for i, t in enumerate(kt)], 'salg': []})
    assert BE.hus(Laeser(hass), {'intervaller': 1}, start, None)['liste'] == [864], 'uden salg: som før'
    # audit 5/12 B1: salg i samme halvtime alle 7 døgn – så dag 8–9 før reserven, og aldrig husets måling under et salg (ca. 50 W)
    kt9 = [int((lt - timedelta(days=k)).timestamp()) for k in range(1, 10)]
    V.S('sensor.emhass_husforbrug_historik', 9, {'data': [[t, 50 if i < 7 else 1000] for i, t in enumerate(kt9)], 'salg': kt9[:7]})
    assert BE.hus(Laeser(hass), {'intervaller': 1}, start, None)['liste'] == [1000], 'B1: dag 8–9, når salget tog de 7'
    V.S('sensor.emhass_husforbrug_historik', 7, {'data': [[t, 50] for t in kt], 'salg': kt})
    V.S('sensor.emhass_m_load_w_totalpower', 50); V.S(BS.AKTIV, 'on')
    assert BE.hus(Laeser(hass), {'intervaller': 1}, start, None)['liste'] == [500], 'B1: ingen historik og salg nu: 500 W, ikke målingen'
    kt2 = [t + 1800 for t in kt]  # (næste halvtime: salg alle 7 døgn, ingen dag 8–9 – den forrige halvtimes prognose)
    V.S('sensor.emhass_husforbrug_historik', 9, {'data': [[t, 50 if i < 7 else 1000] for i, t in enumerate(kt9)] + [[t, 50] for t in kt2],
                                                 'salg': kt9[:7] + kt2})
    assert BE.hus(Laeser(hass), {'intervaller': 2}, start, None)['liste'] == [1000, 1000], 'B1: den forrige halvtimes prognose før reserven'
    # 5/12: en baggrundskørsel, der fejler (EMHASS svarer ikke), logges – ingen "Task exception was never retrieved"
    from custom_components.wattlas.strompris import KOERSLER

    async def fejler(_h):
        raise RuntimeError('EMHASS svarer ikke')
    hass.data.setdefault(KOERSLER, {})['script.emhass_test_helios'] = K.Koersel(hass, 'emhass_test_helios', fejler, 'single', 1, True)
    opg, orig = [], hass.async_create_task
    hass.async_create_task = lambda c, n=None, **k: (opg.append(orig(c, n, **k)), opg[-1])[1]
    K.saet_i_gang(hass, 'emhass_test_helios')
    await hass.async_block_till_done()
    hass.async_create_task = orig
    ydre = [t for t in opg if t.get_name() == 'wattlas_emhass_test_helios_start']
    assert len(ydre) == 1 and ydre[0].done() and ydre[0].exception() is None, 'saet_i_gang: fejlen er hentet og logget (ikke "Task exception was never retrieved")'
    print('Fable-review 5/12: S1–S13 og K1–K16 (kanal uden tilstand, afbrudt skrivning, små salg, timeout, flag, glemt tilstand, brugerens '
          'Export First, netladning, afladegrænse, loft, plan, halvtimer, K8-vagterne, beslut, alarmen, tekster, husprognosen): OK')
    await audit_0512()


async def audit_0512():
    # ---- Fable-audit 5/12 (wattlas-src/audit_05-12/A_styring_batterisalg.md) og ekstra 2 ---------------------------------------------
    # A2: Deye læser effekten som eksport (a), og huset bruger mere end planen: batteriet dækker huset OVENI salget. Den målte afladning må
    #     aldrig blive over planens afladning / afladeeffekten (5000 W) – ned med det samme, op kun med den luft, der er
    for afl, graense in ((6000, 5000), (4600, 4600)):  # (planens afladning 5000 W binder – og afladeeffekten)
        hass, V = await ny(oveni=True, hus=500)
        V.S('number.wattlas_maks_afladeeffekt_w', afl)
        k = dict(p_batt=5000, p_net=-4000)
        await ind(hass, V, **k)
        per = RG.periode(V.nu.hour)
        # (1.1.3: ind med planens eksport + huset (4500) – som eksport læst dækker batteriet huset oveni, næste runde trækker ned under grænsen)
        assert 3500 <= V.prog(per)[1] <= 4500 and float(V.st(BS.BATT)) <= graense + BS.MARGEN_W, (afl, V.prog(per), V.st(BS.BATT))
        V.f['hus'] = 3500; V.fysik()  # (ovn og varmepumpe: batteriet aflader nu ca. 7,8 kW)
        hoejst = []
        for i in range(12):  # 6 min
            await runde(hass, V, **k)
            if i:
                hoejst.append(float(V.st(BS.BATT)))
        assert V.st(WM) == EF and max(hoejst) <= graense + BS.MARGEN_W and V.prog(per)[1] < 2000, ('A2: afladningen holdt under grænsen', afl, hoejst, V.prog(per))
        V.f['hus'] = 5000; V.fysik()  # (huset alene er over grænsen: selv MIN_W giver for meget afladning – ud)
        for _ in range(4):
            await runde(hass, V, **k)
        assert V.st(WM) == CT and not V.brud, ('A2: ved MIN_W og stadig over grænsen: ud', afl, V.st(WM), V.prog(per))
        for _ in range(20):  # 10 min: huset bruger stadig næsten hele grænsen – ingen ny indgang efter hvilen (før salget måles batteriets luft)
            await runde(hass, V, **k)
        assert ('valg', WM, EF) not in V.log[-60:] and V.st(WM) == CT, ('A2: ingen ny indgang uden luft', afl)
    # … og ind med et hus over planens. 1.1.3 (Deye: effekten er et afladningsloft – målt): ind med planens eksport + huset, højst afl. En
    # inverter, der læser effekten som eksport, aflader så den FØRSTE runde højst huset over grænsen; fra næste runde under (accepteret 7/12)
    hass, V = await ny(oveni=True, hus=2500)
    V.S('number.wattlas_maks_afladeeffekt_w', 6000)
    k = dict(p_batt=5000, p_net=-4000)
    hoejst = []
    for _ in range(8):
        await runde(hass, V, **k)
        hoejst.append(float(V.st(BS.BATT)))
    assert V.st(WM) == EF and hoejst[0] <= 5000 * 1.087 + 2500 and max(hoejst[1:]) <= 5000 + BS.MARGEN_W,         ('A2: højst én runde over grænsen, højst med huset', hoejst, V.prog(RG.periode(V.nu.hour)))
    # … og læser Deye den som afladning (b), ændrer det intet: effekten er afladningen, og den er allerede højst planens
    hass, V = await ny(afladning=True, hus=500)
    await ind(hass, V)
    for _ in range(6):
        await runde(hass, V)
    assert V.st(WM) == EF and V.prog(RG.periode(V.nu.hour))[1] == 3000, ('A2 (b): uændret', V.prog(RG.periode(V.nu.hour)))
    # A5: ind først 2 % over målet (ud ved 1 %): ellers ind og ud hvert minut ved et udsving på 1 %
    hass, V = await ny(soc=32)
    assert BS.grund(Laeser(hass), v_(V, maal=30)) == BS.MAAL, 'A5: ind kræver mål + 2'
    V.f['soc'] = 33; V.fysik()
    assert BS.grund(Laeser(hass), v_(V, maal=30)) is None, 'A5: 3 % over: ind'
    # A3: brugerens egen Export First, og styringen slås så fra: "har overtaget" står (programmerne er Wattlas' 0 W), og oprydningen giver dem
    #     selvforbrugets værdier, når tilstanden er ude – også efter en genstart (reparationen er gemt)
    for genstart in (False, True):
        hass, V = await ny()
        V.S(BS.INDSTILLING, 'on' if SM else 'off'); V.S(WM, EF); V.fysik()
        await runde(hass, V, p_batt=0, p_net=300)
        assert all(V.prog(i)[1] == 0 for i in range(1, 7)) and issue(hass, BS.FREMMED)
        assert ir.async_get(hass).async_get_issue('wattlas', BS.FREMMED).is_persistent, 'A3: mærket (reparationen) gemmes – overlever en genstart'
        V.S('switch.emhass_styring_aktiv', 'off')
        await K.hovedafbryder(hass, False)
        assert V.st('switch.emhass_har_overtaget') == 'on' and not K._givet_tilbage(hass), 'A3: ikke givet tilbage med programmerne på 0 W'
        if genstart:
            hass.data.pop(BS.DATA)
            assert BS.fremmed_aktiv(hass) and not K._givet_tilbage(hass), 'A3: efter genstart, før noget har set tilstanden: reparationen er mærket'
        await K.oprydning(hass)
        assert V.st('switch.emhass_har_overtaget') == 'on' and all(V.prog(i)[1] == 0 for i in range(1, 7)), 'A3: stadig Export First – intet ændret'
        V.S(WM, CT); V.fysik()
        V.nu += timedelta(seconds=60)
        await K.oprydning(hass)
        assert all(V.prog(i) == (15, STD_W) for i in range(1, 7)) and V.st('switch.emhass_har_overtaget') == 'off' and not issue(hass, BS.FREMMED), \
            ('A3: ude af Export First – programmerne normale, givet tilbage', genstart, [V.prog(i) for i in range(1, 7)])
    # … og "har overtaget" slukket af andet (fx stubbens nødstop), mens mærket står: oprydningen retter alligevel programmerne og fjerner det
    hass, V = await ny()
    V.S(WM, EF); V.fysik()
    await runde(hass, V, p_batt=0, p_net=300)
    V.S('switch.emhass_styring_aktiv', 'off'); V.S('switch.emhass_har_overtaget', 'off'); V.S(WM, CT); V.fysik()
    await K.oprydning(hass)
    assert all(V.prog(i) == (15, STD_W) for i in range(1, 7)) and not issue(hass, BS.FREMMED), ('A3: oprydningen uden overtaget', [V.prog(i) for i in range(1, 7)])
    # … og med styringen til: genstart, mens den står i en anden Export First, og den er ude bagefter – reguleringen giver de andre programmer
    #    selvforbrugets værdier (mærket er reparationen)
    hass, V = await ny()
    V.S(WM, EF); V.fysik()
    await runde(hass, V, p_batt=0, p_net=300)
    hass.data.pop(BS.DATA)
    V.S(WM, CT); V.fysik()
    await runde(hass, V, p_batt=0, p_net=300)
    per = RG.periode((V.nu - timedelta(seconds=30)).hour)
    assert all(V.prog(i) == (15, STD_W) for i in range(1, 7) if i != per) and not issue(hass, BS.FREMMED), \
        ('A3: efter genstart, reguleringen: de andre programmer normale', [V.prog(i) for i in range(1, 7)])
    # A6: genstart midt i et salg (nedlukningen satte tilstanden tilbage); Solarman er ikke klar efter start: ingen falsk "kan ikke stoppe salget"
    hass, V = await ny()
    titler = []

    async def note(call):
        titler.append(call.data.get('title'))
    hass.services.async_register('persistent_notification', 'create', note)
    await ind(hass, V)
    await BS.ud(hass, nedlukning=True); V.fysik()
    hass.data.pop(BS.DATA)
    opts = dict(hass.states.get(WM).attributes)
    hass.states.async_set(WM, 'unavailable', {}); V.f['afvis'] = True
    assert not await BS.ud(hass) and not issue(hass, BS.UD), 'A6: valget ukendt lige efter start – ikke bekræftet endnu, ingen reparation'
    V.nu += timedelta(seconds=BS.TJEK_UD_S + 10)
    assert not await BS.ud(hass) and issue(hass, BS.UD), 'A6: ukendt i over TJEK_UD_S – reparation'
    await hass.async_block_till_done()
    assert titler == ['Wattlas kan ikke stoppe salget fra batteriet'] and 'kan ikke stoppe salget' in V.st('text.emhass_ui_seneste_besked'), \
        ('A6 + C3: én besked – også i kortets "Seneste beskeder"', titler, V.st('text.emhass_ui_seneste_besked'))
    V.f['afvis'] = False; hass.states.async_set(WM, CT, opts); V.fysik()
    for _ in range(2):
        await runde(hass, V)
    assert not issue(hass, BS.UD) and V.st(BS.AKTIV) == 'off', 'A6: Solarman klar – ude og bekræftet'
    tekster, gl = [], K._besked

    async def fang(h, titel, tekst, tag, url=None):
        tekster.append(tekst)
    K._besked = fang
    BS._besked_ud(hass, sikre=False); BS._besked_ud(hass, sikre=True); await hass.async_block_till_done()
    K._besked = gl
    assert '0 W' not in tekster[0] and '0 W' in tekster[1], ('A6: "0 W" kun, når programmerne faktisk er sat', tekster)
    # A7: fjernelse midt i et salg venter (højst LOFT_S), til salget er bekræftet ude – ikke kun VENT_S
    from custom_components.wattlas import kerne as KE
    hass, V = await ny()
    await ind(hass, V)
    V.S('switch.emhass_har_overtaget', 'off'); V.S('switch.emhass_styring_aktiv', 'off')
    KE.VENT_S, KE.LOFT_S = 0, 3
    gl_kanal = KE.kanalstyring.kanal
    KE.kanalstyring.kanal = lambda h: None  # (Deye: tidsprogrammer, ingen kanal med eget tjek – ellers ventede den alligevel)

    async def ude_om_lidt():
        await asyncio.sleep(1.5)
        V.S(WM, CT); V.S(BS.AKTIV, 'off')  # (ude: tilstanden tilbage og flaget slukket)
    import time as tid_
    t0 = tid_.monotonic()
    ude = hass.async_create_task(ude_om_lidt())
    await KE._giv_tilbage(hass)
    brugt = tid_.monotonic() - t0
    await ude
    KE.kanalstyring.kanal = gl_kanal
    assert 1.4 <= brugt < 2.9, ('A7: ventede på, at salget var bekræftet ude (og ikke længere)', brugt)
    # D4: kortet viser "Må sælge fra batteriet" kun ud fra kontaktens egenskab arbejdstilstand – den skal pege på inverterens valg
    from custom_components.wattlas import switch as SW
    assert SW.Kontakt.extra_state_attributes.fget(types.SimpleNamespace(entity_id=BS.INDSTILLING, hass=hass)) == {'arbejdstilstand': WM, 'salgsvalg': EF}
    assert SW.Kontakt.extra_state_attributes.fget(types.SimpleNamespace(entity_id='switch.wattlas_skygge', hass=hass)) is None
    # A8: skygge – en anden styrings Export First: intet skrives, ingen rød reparation om 0 W
    hass, V = await ny()
    V.S('switch.wattlas_skygge', 'on'); V.S('switch.emhass_har_overtaget', 'off'); V.S(WM, EF); V.fysik()
    n = len(V.log)
    for _ in range(2):
        await runde(hass, V)
    assert skriv(V, n) == [] and not issue(hass, BS.FREMMED) and not BS.fremmed_aktiv(hass), ('A8: skygge', skriv(V, n))
    # Ekstra 2: brugerens egen Export First mens Wattlas styrer – programmerne 0 W med det samme (lytteren), ikke først ved næste regulering
    hass, V = await ny()
    BS.opret(hass); await hass.async_block_till_done()
    if SM: V.S(BS.INDSTILLING, 'on')  # (review 1.1.1 F2: SunMate-vagten kun med indstillingen til)
    assert all(V.prog(i)[1] == STD_W for i in range(1, 7))  # (normal drift: programmerne har selvforbrugets værdier)
    V.S(WM, EF); V.fysik()
    await hass.async_block_till_done()
    assert all(V.prog(i)[1] == 0 for i in range(1, 7)) and issue(hass, BS.FREMMED), \
        ('ekstra 2: straks 0 W', [V.prog(i) for i in range(1, 7)])
    # … samtidig med en reguleringsrunde: hvert program skrives højst én gang (samme lås)
    hass, V = await ny()
    BS.opret(hass); await hass.async_block_till_done()
    if SM: V.S(BS.INDSTILLING, 'on')  # (review 1.1.1 F2: SunMate-vagten kun med indstillingen til)
    n = len(V.log)
    V.S(WM, EF)
    await asyncio.gather(RG.koer(hass, v_(V, p_batt=0, p_net=300)), hass.async_block_till_done())
    await hass.async_block_till_done()
    nul = [e for t, e, x in skriv(V, n) if t == 'tal' and e.endswith('_power') and x == 0]
    assert sorted(nul) == sorted(set(nul)) and len(nul) == 6 and all(V.prog(i)[1] == 0 for i in range(1, 7)), ('ekstra 2: én skrivning pr. program', nul)
    # … ikke i skygge (Wattlas har ikke overtaget), ikke med styringen fra, og ikke Wattlas' egen Export First
    for e, x in (('switch.emhass_har_overtaget', 'off'), ('switch.emhass_styring_aktiv', 'off')):
        hass, V = await ny()
        BS.opret(hass); await hass.async_block_till_done()
        if SM: V.S(BS.INDSTILLING, 'on')  # (review 1.1.1 F2: SunMate-vagten kun med indstillingen til)
        V.S(e, x); n = len(V.log)
        V.S(WM, EF); await hass.async_block_till_done()
        assert skriv(V, n) == [] and not issue(hass, BS.FREMMED), (e, x, skriv(V, n))
    hass, V = await ny()
    BS.opret(hass); await hass.async_block_till_done()
    BS._d(hass).pop('stop_t'); BS._d(hass).pop('genstart')  # (ingen hvile efter "genstarten")
    await ind(hass, V)
    assert not issue(hass, BS.FREMMED) and V.prog(RG.periode(V.nu.hour))[1] > 0, 'ekstra 2: Wattlas\' egen Export First røres ikke'
    print('Fable-audit 5/12 A2, A3, A5–A8 og ekstra 2 (afladning målt under salg, 0 W huskes til givet tilbage, hysterese, Solarman ikke klar, '
          'fjernelse venter, skygge, straks 0 W ved en anden Export First): OK')


async def saelg_112():
    """1.1.2 "Sælg batteriet" som tilsidesættelse og regel: reguler.beslut gør, at planen "sælger" med afladegrænsen ned til det valgte mål
    (≥ reserven) – kun med indstillingen til og en kanal, der kan, ikke under storm eller fuldladning; batterisalg.grund og alle dens vagter gælder."""
    async def verden(regel=False, soc_maal=50, **st):
        hass, V = await ny()
        slot = V.nu.timestamp() // 1800 * 1800
        for e, x in (('number.wattlas_maks_ladeeffekt_w', 8000), ('number.wattlas_maks_netimport_w', 11000), ('binary_sensor.emhass_ui_data_frisk', 'on'),
                     ('binary_sensor.emhass_styrekanal_ok', 'on'), ('datetime.emhass_plan_tid', (V.nu - timedelta(minutes=1)).isoformat()),
                     ('binary_sensor.wattlas_tilsidesaettelse_aktiv', 'off' if regel else 'on'), ('select.wattlas_tilsidesaettelse', 'saelg'),
                     ('number.wattlas_tilsidesaet_soc', soc_maal), ('binary_sensor.wattlas_elbil_hold', 'off'), ('switch.emhass_fuld_opladning', 'off'),
                     ('sensor.emhass_ui_afladegraense_w', 6000)):
            V.S(e, x)
        if regel:
            V.S('sensor.wattlas_aktiv_regel', 'saelg', {'soc': soc_maal})
        V.S('sensor.emhass_gemt_plan', (V.nu - timedelta(minutes=1)).isoformat(), {'schema': 1, 'rows': [[slot, -2000, 2500, 90]]})  # (planen selv: lad fra nettet)
        for e, x in st.items():
            V.S(e, x)
        return hass, V

    def b(hass):
        return RG.beslut(Laeser(hass))

    async def rund(hass, V):
        V.S('datetime.emhass_plan_tid', (V.nu - timedelta(minutes=1)).isoformat())
        V.S('sensor.emhass_gemt_plan', (V.nu - timedelta(minutes=1)).isoformat(), {'schema': 1, 'rows': [[V.nu.timestamp() // 1800 * 1800, -2000, 2500, 90]]})
        await runde(hass, V, v=b(hass))
    # tilsidesættelsen: sælger med afladegrænsen (min(maks. afladeeffekt, afladegrænse)) ned til det valgte mål – og stopper dér
    hass, V = await verden()
    v = b(hass)
    assert (v['ts'], v['p_batt'], v['p_net'], v['maal'], v['netladning']) == ('saelg', 6000, -6000, 50, False), v
    await rund(hass, V)
    per = RG.periode(V.nu.hour)
    assert V.st(WM) == EF and V.prog(per)[0] == 50 and V.prog(per)[1] > 0 and not V.brud, ('sælg batteriet: salget starter', V.st(WM), V.prog(per))
    await rund(hass, V)
    assert BS._d(hass).get('bekraeftet'), 'bekræftet på målt eksport'
    V.f['soc'] = 52; V.fysik()
    await rund(hass, V)
    assert V.st(WM) == EF, 'over målet: sælger videre'
    V.f['soc'] = 51; V.fysik()
    await rund(hass, V)
    assert V.st(WM) == CT and V.st(BS.AKTIV) == 'off' and not V.brud, ('stopper ved det valgte mål', V.st(WM))
    # aldrig under reserven; ukendt reserve = intet salg (mål 100)
    hass, V = await verden(soc_maal=20, **{'number.wattlas_reserve': 30})
    v = b(hass)
    assert v['maal'] == 30, ('reserven er bunden', v['maal'])
    await rund(hass, V)
    assert V.st(WM) == EF and V.prog(RG.periode(V.nu.hour))[0] == 30, V.prog(RG.periode(V.nu.hour))
    hass, V = await verden(**{'number.wattlas_reserve': 'unknown'})
    assert b(hass)['ts'] == 'gem' and b(hass)['p_batt'] == 0, 'reserven ukendt (= under reserven): holder batteriet'
    await rund(hass, V)
    assert ('valg', WM, EF) not in V.log, 'reserven ukendt: intet salg'
    # under målet (eller reserven): tilsidesættelsen holder batteriet (som "gem", uden netladning – planens -2000 W lader ikke) til den udløber
    for soc_maal, st in ((70, {}), (50, {'number.wattlas_reserve': 65})):
        hass, V = await verden(soc_maal=soc_maal, **st)
        v = b(hass)
        assert (v['ts'], v['p_batt'], v['netladning']) == ('gem', 0, False), (soc_maal, st, v['ts'], v['p_batt'], v['netladning'])
    hass, V = await verden(soc_maal=60)
    assert b(hass)['ts'] == 'saelg', 'ved målet: tilsidesættelsen gælder stadig (holder batteriet dér)'
    # gælder ikke: indstillingen fra, kanalen kan ikke, fuldladningen hviler, stormvarsel (regel) – så planens egne tal
    fuld_hvile = {'switch.emhass_fuld_opladning': 'on', 'binary_sensor.emhass_batteri_fuldt': 'on',
                  'date.emhass_sidst_fuld': (V.nu - timedelta(days=8)).date().isoformat(), 'sensor.emhass_ui_koebspris': 2}
    for navn, st, regel in (('indstilling fra', {BS.INDSTILLING: 'off'}, False), ('indstilling fra (regel)', {BS.INDSTILLING: 'off'}, True),
                            ('kanalen kan ikke', {}, False), ('fuld hvile', fuld_hvile, False), ('fuld hvile (regel)', fuld_hvile, True),
                            ('storm (regel)', {}, True)):
        hass, V = await verden(regel=regel, **st)
        if navn == 'kanalen kan ikke':
            V.S(WM, CT, UDEN_EF)
        if navn.startswith('storm'):  # (batteriet over stormens 80 %: stormen lader ikke – reglen gælder alligevel ikke)
            V.f['soc'] = 90; V.fysik()
            V.S('binary_sensor.wattlas_storm', 'on', {'fra': (V.nu + timedelta(hours=30)).isoformat()})
        v = b(hass)
        assert v['ts'] != 'saelg' and v['p_batt'] <= 0 and (regel or v['ts'] == 'ingen'), (navn, v['ts'], v['p_batt'])  # (manuel: ikke "hold")
        if navn in ('indstilling fra (regel)', 'fuld hvile (regel)'):  # (en sælg-regel holder kun batteriet under sit mål – ikke her: planens ladning bliver)
            assert (v['ts'], v['p_batt']) == ('ingen', -2000), (navn, 'reglen holder ikke batteriet', v['ts'], v['p_batt'])
        await rund(hass, V)
        assert ('valg', WM, EF) not in V.log and V.st(WM) != EF, (navn, 'intet salg')
    # gælder, men en vagt i batterisalget stopper det: salgspris ≤ 0, elbilen lader, afladegrænse ukendt
    for navn, st in (('salgspris 0', {'sensor.emhass_ui_salgspris': 0}), ('salgspris negativ', {'sensor.emhass_ui_salgspris': -0.3}),
                     ('elbil', {'binary_sensor.wattlas_elbil_hold': 'on'}), ('afladegrænse ukendt', {'sensor.emhass_ui_afladegraense_w': 'unknown'}),
                     ('eksportloft ukendt', {'number.wattlas_maks_eksport_w': 'unavailable'})):
        hass, V = await verden(**st)
        for _ in range(3):
            await rund(hass, V)
        assert ('valg', WM, EF) not in V.log and not V.brud, (navn, 'intet salg', skriv(V)[:4])
    # valgt 6/12 (audit B) – "Bilen går forud" (standard): lader bilen over 1 kW på den lader, Wattlas kender, holder salget pause. En manuel
    # sælg tilsidesætter intet imens (planens egne tal: her lad fra nettet), en sælg-regel holder ikke batteriet, og batterisalg.grund
    # stopper også planens eget salg. Under 1 kW, med ukendt effekt eller uden lader: som før
    lader = lambda w: types.SimpleNamespace(_effekt=lambda: w)  # noqa: E731 (lader.Styring: det, laderen selv måler)
    for regel in (False, True):
        hass, V = await verden(regel=regel)
        hass.data['wattlas_lader'] = lader(3700.0)
        v = b(hass)
        assert (v['ts'], v['p_batt']) == ('ingen', -2000), ('bilen lader: salget holder pause, planen gælder', regel, v['ts'], v['p_batt'])
        for _ in range(3):
            await rund(hass, V)
        assert ('valg', WM, EF) not in V.log and not V.brud, ('bilen lader: intet salg', regel)
        assert BS.grund(Laeser(hass), v_(V)) == 'elbilen lader (bilen går forud)', 'også planens eget salg'
        for w in (900.0, 1000.0, None):
            hass.data['wattlas_lader'] = lader(w)
            assert b(hass)['ts'] == 'saelg' and BS.grund(Laeser(hass), v_(V)) is None, ('bilen lader ikke (over 1 kW): salget gælder', regel, w)
        del hass.data['wattlas_lader']
        assert b(hass)['ts'] == 'saelg' and BS.grund(Laeser(hass), v_(V)) is None, 'uden lader: som før'
    # … et salg, der kører, stoppes i den første runde efter, at bilen er begyndt at lade – og begynder igen, når bilen er færdig (efter hvilen)
    hass, V = await verden()
    await rund(hass, V); await rund(hass, V)
    assert V.st(WM) == EF and BS._d(hass).get('bekraeftet'), 'salget kører'
    hass.data['wattlas_lader'] = lader(3700.0)
    await rund(hass, V)
    assert V.st(WM) == CT and V.st(BS.AKTIV) == 'off' and not V.brud, ('bilen begynder at lade: salget stoppes', V.st(WM))
    # "Vagten venter under salg" (brugerens valg): salget fortsætter, mens bilen lader (laderens ur står imens – test_lader_ha)
    hass, V = await verden(**{BS.VED_SALG: 'vagt'})
    hass.data['wattlas_lader'] = lader(3700.0)
    assert b(hass)['ts'] == 'saelg' and BS.grund(Laeser(hass), v_(V)) is None and not BS.bil_forud(Laeser(hass)), 'vagten venter: salget gælder'
    await rund(hass, V); await rund(hass, V)
    assert V.st(WM) == EF and BS.vagt_venter(hass), ('vagten venter: salget kører, og laderens ur står', V.st(WM))
    BS._d(hass)['bekraeftet'] = False
    assert not BS.vagt_venter(hass), 'et salg, der ikke er bekræftet på målt eksport, venter vagten ikke på'
    BS._d(hass)['bekraeftet'] = True
    V.S(BS.VED_SALG, 'bil')
    assert not BS.vagt_venter(hass), 'med "Bilen går forud" venter vagten aldrig'
    hass, V = await verden(**{BS.VED_SALG: 'vagt'})
    assert not BS.vagt_venter(hass), 'uden et salg venter vagten ikke'
    hass, V = await verden(**{'sensor.emhass_ui_afladegraense_w': 'unknown'})
    assert (b(hass)['p_batt'], b(hass)['p_net']) == (0, 0), 'ukendt afladegrænse = 0'
    hass, V = await verden(**{'number.wattlas_maks_eksport_w': 'unavailable'})
    assert b(hass)['p_net'] == 0, 'ukendt eksportloft = 0'
    hass, V = await verden(**{'number.wattlas_maks_eksport_w': 3000})
    assert b(hass)['p_net'] == -3000, 'højst eksportloftet'
    # Fable-review 6/12 fund 5 (klemmerne havde ingen test): en negativ eller uendelig grænse giver aldrig negativ afladning eller "eksport" den
    # forkerte vej – 0 = intet salg
    for st, ventet in (({'sensor.emhass_ui_afladegraense_w': -500}, (0, 0)), ({'number.wattlas_maks_eksport_w': -100}, (6000, 0)),
                       ({'sensor.emhass_ui_afladegraense_w': 'inf', 'number.wattlas_maks_afladeeffekt_w': 'inf'}, (0, 0)),
                       ({'sensor.emhass_solproduktion_samlet': 'inf', 'number.wattlas_maks_eksport_w': 'inf'}, (6000, 0))):
        hass, V = await verden(**st)
        assert (b(hass)['ts'], b(hass)['p_batt'], b(hass)['p_net']) == ('saelg', *ventet), ('sælg: klemt til 0', st, b(hass)['p_batt'], b(hass)['p_net'])
    # tjenesten (kortets knap): tilstanden og målet sættes, med udløb
    from custom_components.wattlas import tjenester as TJ

    async def tid(call):
        V.S(call.data['entity_id'][0], call.data['datetime'].isoformat())
    hass.services.async_register('datetime', 'set_value', tid)
    await TJ.tilsidesaet(hass, 'saelg', 60, 33)
    assert (V.st('select.wattlas_tilsidesaettelse'), float(V.st('number.wattlas_tilsidesaet_soc'))) == ('saelg', 35.0), 'tjenesten: sælg ned til 35 %'
    from custom_components.wattlas import hjaelpere as HJ  # (uden "saelg" i listen/valget afviser HA kortets knap – før kun set i VM'en)
    assert 'saelg' in TJ.TILSTANDE and 'saelg' in next(h for h in HJ.DRIFT if h.noegle == 'wattlas_tilsidesaettelse').valg, 'tjenesten og valget tager imod saelg'
    # reglen: samme vej, mål fra reglen
    hass, V = await verden(regel=True, soc_maal=40)
    v = b(hass)
    assert (v['ts'], v['maal']) == ('saelg', 40), (v['ts'], v['maal'])
    await rund(hass, V)
    assert V.st(WM) == EF and V.prog(RG.periode(V.nu.hour))[0] == 40, 'regel: salget starter'
    # under salget: salgsprisen falder til 0 → straks ud
    V.S('sensor.emhass_ui_salgspris', 0)
    await rund(hass, V)
    assert V.st(WM) == CT, 'salgspris 0 under salget: ud'
    # review 1.1.2 fund 1: en manuel sælg, der ikke gælder, tilsidesætter intet – stormvarslet og reglerne gælder (før: storm fra, regler sprunget over)
    storm = {'fra': (V.nu + timedelta(hours=4)).isoformat()}
    hass, V = await verden(**{BS.INDSTILLING: 'off'})
    V.S('binary_sensor.wattlas_storm', 'on', storm)
    v = b(hass)
    assert v['storm']['paa'] and v['ts'] in ('lad', 'gem'), ('manuel sælg (indstilling fra) + storm: stormen gælder', v['storm'], v['ts'])
    V.S('binary_sensor.wattlas_storm', 'off', {}); V.S('sensor.wattlas_aktiv_regel', 'lad', {'soc': 90})
    assert (b(hass)['ts'], b(hass)['ts_soc']) == ('lad', 90), ('manuel sælg (indstilling fra): reglen med sit eget mål', b(hass)['ts'], b(hass)['ts_soc'])
    # valgt 6/12 (svingningen ved målet): en manuel sælg, der KUN ikke gælder, fordi batteriet er under målet/reserven, tilsidesætter
    # stadig og holder batteriet (som "gem", uden netladning) – reglerne og stormvarslet gælder ikke (stormbeskeden går), til den udløber.
    # Før: under målet ladede stormen fra nettet, ved målet slap den igen – batteriet lå ved målet, og netladningen gik til og fra
    hass, V = await verden(soc_maal=50)
    V.f['soc'] = 45; V.fysik()
    V.S('sensor.wattlas_aktiv_regel', 'lad', {'soc': 90})
    v = b(hass)
    assert (v['ts'], v['p_batt'], v['netladning']) == ('gem', 0, False), ('manuel sælg under målet: holder, reglen gælder ikke', v['ts'], v['p_batt'])
    V.S('sensor.wattlas_aktiv_regel', 'ingen', {'soc': 80})
    V.S('number.wattlas_maks_netladeeffekt_w', 6000); V.S('number.wattlas_batteri_kwh', 20)
    V.S('binary_sensor.wattlas_storm', 'on', {'fra': (V.nu + timedelta(hours=1)).isoformat()})  # (inden for stormens ladevindue)
    n = len(V.log)
    for soc in (49, 50, 51, 50, 49, 48, 49, 50, 49):  # over og under målet, runde for runde
        V.f['soc'] = soc; V.fysik()
        v = b(hass)
        assert (v['ts'], v['storm']['paa'], v['storm_tilsidesat'], v['netladning']) == ('gem' if soc < 50 else 'saelg', False, True, False),             ('storm + manuel sælg ved målet', soc, v['ts'], v['storm'], v['netladning'])
        assert v['p_batt'] == 0 if soc < 50 else v['p_batt'] > 0, ('holder under målet', soc, v['p_batt'])
        await rund(hass, V)
    assert ('kontakt', 'switch.wattlas_netladning', 'turn_on') not in V.log[n:] and ('valg', WM, EF) not in V.log[n:],         ('ingen netladning frem og tilbage, intet salg ved/under målet', [x for x in V.log[n:] if x[0] != 'tal'][:6])
    # valgt efter Fable-reviewet (beslutning A): også en sælg-REGEL under sit mål holder batteriet, når ingen anden regel gælder (sensoren
    # melder stadig "saelg" – regler._regel): ingen netladning, selv om planen vil lade – før gjaldt planen under målet og reglen ved målet,
    # så netladningen kunne gå til og fra. Stormvarslet går stadig forud for en regel
    hass, V = await verden(regel=True, soc_maal=50)
    V.S('number.wattlas_maks_netladeeffekt_w', 6000); V.S('number.wattlas_batteri_kwh', 20)
    n = len(V.log)
    for soc in (49, 50, 51, 50, 49, 48, 49, 50, 49):  # over og under målet, runde for runde
        V.f['soc'] = soc; V.fysik()
        v = b(hass)
        assert (v['ts'], v['storm']['paa'], v['netladning']) == ('gem' if soc < 50 else 'saelg', False, False), ('sælg-regel ved målet', soc, v['ts'], v['netladning'])
        assert v['p_batt'] == 0 if soc < 50 else v['p_batt'] > 0, ('reglen holder under målet', soc, v['p_batt'])
        await rund(hass, V)
    assert ('kontakt', 'switch.wattlas_netladning', 'turn_on') not in V.log[n:] and ('valg', WM, EF) not in V.log[n:],         ('sælg-regel: ingen netladning frem og tilbage, intet salg ved/under målet', [x for x in V.log[n:] if x[0] != 'tal'][:6])
    V.f['soc'] = 45; V.fysik()
    V.S('binary_sensor.wattlas_storm', 'on', {'fra': (V.nu + timedelta(hours=30)).isoformat()})  # (varsel, men endnu ikke i ladevinduet)
    v = b(hass)
    assert v['storm']['paa'] and (v['ts'], v['p_batt']) == ('gem', -2000), ('stormvarslet går forud for reglens hold: planens ladning bliver', v['ts'], v['p_batt'])
    V.S('binary_sensor.wattlas_storm', 'on', {'fra': (V.nu + timedelta(hours=1)).isoformat()})
    assert b(hass)['ts'] == 'lad', 'stormen lader, selv om reglen ville holde batteriet'
    # review 1.1.2 fund 6: alle veje ud af et bekræftet salg – én hændelse, én runde: tilstanden tilbage og flaget af. Tilsidesættelsens
    # binary_sensor regnes som integrationens egen (inddata.tilsidesaettelse), så udløbet er rigtigt
    from custom_components.wattlas import inddata as ID

    def ts_aktiv(hass, V):
        t, a, _ = ID.tilsidesaettelse(Laeser(hass))
        V.S('binary_sensor.wattlas_tilsidesaettelse_aktiv', 'on' if t else 'off', a)
    for navn in ('stop', 'udløb', 'indstilling fra', 'genstart', 'storm (manuel)', 'storm (regel)'):
        hass, V = await verden(regel=navn == 'storm (regel)')
        V.S(ID.TS_TIL, (V.nu + timedelta(seconds=90)).isoformat())
        if navn == 'storm (regel)':
            V.S(ID.TS, 'ingen')
        for _ in range(2):
            ts_aktiv(hass, V); await rund(hass, V)
        assert V.st(WM) == EF and V.st(BS.AKTIV) == 'on' and BS._d(hass).get('bekraeftet'), (navn, 'bekræftet salg')
        if navn == 'stop':
            V.S(ID.TS, 'ingen'); V.S(ID.TS_TIL, 'unknown')
        elif navn == 'udløb':
            V.nu += timedelta(seconds=60)
            assert BS._d(hass).get('bekraeftet') and V.st(WM) == EF
        elif navn == 'indstilling fra':
            V.S(BS.INDSTILLING, 'off')
        elif navn == 'genstart':  # (select og flaget gendannet: tilsidesættelsen gælder stadig, salget kører videre i inverteren)
            V.S(ID.TS_TIL, (V.nu + timedelta(hours=1)).isoformat())
            hass.data.pop(BS.DATA); BS._d(hass).update(stop_t=V.nu.timestamp(), genstart=True)  # (= batterisalg.opret, før HA er startet)
        else:
            V.f['soc'] = 90; V.fysik()  # (over stormens 80 %: stormen lader ikke, den holder kun)
            V.S(ID.TS_TIL, (V.nu + timedelta(hours=1)).isoformat())
            V.S('binary_sensor.wattlas_storm', 'on', {'fra': (V.nu + timedelta(hours=4)).isoformat()})
        ts_aktiv(hass, V)
        n = len(V.log)
        await rund(hass, V)
        if navn == 'storm (manuel)':  # valgt (review 1.1.2 fund 2): en manuel tilsidesættelse går forud for stormvarslet – den sælger videre
            assert V.st(WM) == EF and V.st(BS.AKTIV) == 'on', (navn, 'manuel sælg under storm sælger', V.st(WM))
            continue
        assert V.st(WM) == CT and V.st(BS.AKTIV) == 'off' and skriv(V, n)[0] == ('valg', WM, CT) and not V.brud, (navn, 'ud', V.st(WM), skriv(V, n)[:3])
        if navn == 'genstart':
            for _ in range(9):
                ts_aktiv(hass, V); await rund(hass, V)
            assert ('valg', WM, EF) not in V.log[n:], 'genstart: hvile før der sælges igen'
    # valgt i review 1.1.2 fund 2: en manuel tilsidesættelse går stadig forud for stormvarslet, men brugeren får én besked (send_besked:
    # Seneste beskeder, notifikation og push) – én gang pr. varsel og tilsidesættelse; ingen, når stormen alligevel gælder
    from custom_components.wattlas import tjenester as TJ2
    sendt, gl = [], TJ2.send_besked

    async def fang(_hass, titel, tekst, tag):
        sendt.append((str(titel), str(tekst), str(tag)))
    TJ2.send_besked = fang
    try:
        for navn, st, regel in (('uden storm', {}, False), ('sælg gælder ikke', {BS.INDSTILLING: 'off'}, False), ('regel', {}, True),
                                ('manuel', {}, False)):
            sendt.clear()
            hass, V = await verden(regel=regel, **st)
            if regel:
                V.S(ID.TS, 'ingen')
            V.S(ID.TS_TIL, (V.nu + timedelta(hours=2)).isoformat())
            V.S('binary_sensor.wattlas_storm', 'off', {})  # (stormsensoren findes – uden varsel)
            if navn != 'uden storm':
                V.S('binary_sensor.wattlas_storm', 'on', {'fra': (V.nu + timedelta(hours=4)).isoformat()})
            for _ in range(4):
                ts_aktiv(hass, V); await rund(hass, V)
            if navn != 'manuel':
                assert not sendt, (navn, 'ingen besked', sendt)
                continue
            assert len(sendt) == 1 and sendt[0][0].startswith('Stormvarsel') and 'sælg batteriet' in sendt[0][1], ('én besked, ikke hvert 30. s', sendt)
            assert 'Stop den' in sendt[0][1] and ' fra ' in sendt[0][1] and ' til ' in sendt[0][1], sendt[0]
            V.S(ID.TS, 'brug'); V.S(ID.TS_TIL, (V.nu + timedelta(hours=3)).isoformat())  # (ny tilsidesættelse under samme varsel)
            for _ in range(3):
                ts_aktiv(hass, V); await rund(hass, V)
            assert len(sendt) == 2 and 'brug batteriet' in sendt[1][1], ('ny tilsidesættelse: ny besked', sendt)
    finally:
        TJ2.send_besked = gl
    print('1.1.2 Sælg batteriet (tilsidesættelse og regel): starter, stopper ved målet, reserven er bunden, kun med indstillingen og en kanal, '
          'der kan, ikke ved storm/fuldladning/elbil/pris ≤ 0/ukendte tal; ud ved stop, udløb, indstilling fra, genstart: OK')


async def audit_0712():
    """Audit 7/12 fund 1: salg fra batteriet i sol – den målte sol kommer oven i programmets effekt. Manuel "Sælg batteriet" (afladegrænsen
    6 kW) og planens eget salg (6 kW batteri / 8 kW net, prognosen ventede 2 kW sol), begge tolkninger af effekten (eksport og afladning),
    eksportloft 8 kW og målt sol 5 kW: aldrig over loftet, højst ét skift af arbejdstilstanden på 20 min – og der sælges. Også med solen, der
    stiger 200 W pr. runde, og med en sol, der ikke er et tal."""
    from custom_components.wattlas.strompris import tal

    async def forloeb(manuel, afladning, sol, runder=40):
        hass, V = await ny(afladning=afladning, pv=sol(0))
        for e, x in (('number.wattlas_maks_ladeeffekt_w', 8000), ('number.wattlas_maks_netimport_w', 11000), ('binary_sensor.emhass_ui_data_frisk', 'on'),
                     ('binary_sensor.emhass_styrekanal_ok', 'on'), ('binary_sensor.wattlas_tilsidesaettelse_aktiv', 'on' if manuel else 'off'),
                     ('select.wattlas_tilsidesaettelse', 'saelg' if manuel else 'ingen'), ('number.wattlas_tilsidesaet_soc', 30),
                     ('binary_sensor.wattlas_elbil_hold', 'off'), ('switch.emhass_fuld_opladning', 'off'), ('sensor.emhass_ui_afladegraense_w', 6000),
                     ('number.wattlas_maks_eksport_w', 8000)):
            V.S(e, x)
        V.fysik()
        eksport = []
        for i in range(runder):
            V.f['pv'] = sol(i); V.fysik()
            eksport.append(-tal(V.st(BS.NET), 0))  # (solen har ændret sig, programmet endnu ikke – sådan står det til næste runde)
            V.S('datetime.emhass_plan_tid', (V.nu - timedelta(minutes=1)).isoformat())
            slot = V.nu.timestamp() // 1800 * 1800
            V.S('sensor.emhass_gemt_plan', (V.nu - timedelta(minutes=1)).isoformat(),
                {'schema': 1, 'rows': [[slot, 0, 0, 30] if manuel else [slot, 6000, -8000, 30]]})
            await runde(hass, V, v=RG.beslut(Laeser(hass)))
            eksport.append(-tal(V.st(BS.NET), 0))
        skift = [x for x in V.log if x[0] == 'valg' and x[1] == WM]
        return eksport, skift, V
    for manuel in (False, True):
        for afladning in (False, True):
            navn = ('manuel' if manuel else 'plan', 'afladning' if afladning else 'eksport')
            eksport, skift, V = await forloeb(manuel, afladning, lambda i: 5000)
            assert max(eksport) <= 8000, (navn, 'aldrig over eksportloftet', eksport)
            assert len(skift) <= 1 and V.st(WM) == EF and max(eksport) >= 7000, (navn, 'ét skift, og der sælges', skift, eksport)
            assert not V.brud, (navn, V.brud)
            # solen stiger 200 W pr. runde (5 → 7,8 kW): effekten følger ned, aldrig over loftet; når der ikke er plads til MIN_W, er salget ude
            eksport, skift, V = await forloeb(manuel, afladning, lambda i: min(7800, 5000 + 200 * i))
            assert max(eksport) <= 8000, (navn, 'stigende sol: aldrig over eksportloftet', eksport)
            assert V.st(WM) == CT and len(skift) == 2, (navn, 'stigende sol: ude, når der ikke er plads', skift)
            # sol uden tal: intet salg (måling mangler), intet skift
            eksport, skift, V = await forloeb(manuel, afladning, lambda i: 'nan', runder=6)
            assert not skift and V.st(WM) == CT, (navn, 'sol ukendt: intet salg', skift)
    # bælte og seler: en sky-kant (sol 2 ↔ 5 kW hver 4. runde, 1 time) – salget regnet på 2 kW sol går over loftet, når solen springer.
    # Stoppet ved "eksportloftet" spærrer resten af halvtimen (som fasegrænsen): højst ét forsøg pr. halvtime (før 8 og 8 runder over loftet)
    for manuel in (False, True):
        eksport, skift, V = await forloeb(manuel, False, lambda i: 5000 if (i // 4) % 2 else 2000, runder=120)
        forsoeg = [x for x in skift if x[2] == EF]
        assert len(forsoeg) <= 2 and sum(e > 8000 for e in eksport) <= 2, (manuel, 'sky-kant: højst ét forsøg pr. halvtime', len(forsoeg), sum(e > 8000 for e in eksport))
    # effekt() alene: loftet er eksportloftet minus den målte sol (også midt i en runde, hvor solen er steget siden grund)
    hass, V = await ny(pv=5000)
    L = Laeser(hass)
    v = v_(V, p_batt=6000, p_net=-8000)
    V.S('number.wattlas_maks_eksport_w', 8000); V.S('number.wattlas_maks_afladeeffekt_w', 6000); V.S(BS.PV, 5000); V.S(BS.BATT, 0)
    assert BS.effekt(Laeser(hass), v, None, 0, 0) <= 3000, ('loft = eksportloft − sol', BS.effekt(Laeser(hass), v, None, 0, 0))
    assert BS.effekt(Laeser(hass), v, 5800, 0, 10) <= 3000, 'også en tidligere højere effekt sættes ned straks'
    for x in ('nan', 'unknown', 'inf'):
        V.S(BS.PV, x)
        assert BS.effekt(Laeser(hass), v, None, 0, 0) == BS.MIN_W, (x, 'sol ukendt: kun det mindste')
    print('Audit 7/12 fund 1: salg i sol – aldrig over eksportloftet, ét skift, stigende sol, ukendt sol: OK')

    # review 7/12 fund 5: elmåleren som netmåling må aldrig gøre salget mindre forsigtigt – en elmåler, der viser for lidt salg (fx én fase),
    # eller for meget. Eksportloftet, stoppet og effekten bruger det største salg af elmålerens og inverterens tal; ind og import det mindste
    hass, V = await ny()
    await ind(hass, V)
    V.f['lyver'] = True; V.f['elmaaler'] = lambda n: n / 10 if n < 0 else n  # (tilstanden siger ude, batteriet sælger videre; elmåleren viser 10 %)
    for _ in range(3):
        await runde(hass, V, p_batt=0, p_net=500)
    assert V.st(BS.AKTIV) == 'on', 'for lidt salg på elmåleren: et salg, der ikke stoppede, meldes ikke stoppet'
    hass, V = await ny()
    await ind(hass, V)
    V.f['elmaaler'] = lambda n: n / 2 if n < 0 else n; V.fysik()
    V.S('number.wattlas_maks_eksport_w', 2600)
    # (1.1.3 f: under salget skrues der ned – overskuddet regnes på det største salg af de to)
    assert BS._overskud(Laeser(hass)) == (2880 - 2600 + BS.MARGEN_W, 'eksportloftet'), ('for lidt salg på elmåleren: eksportloftet ses stadig', V.st(BS.NET))
    V.S('number.wattlas_maks_eksport_w', 10000)
    V.f['net_ekstra'] = 3500; V.f['elmaaler'] = lambda n: n - 4000; V.fysik()  # (inverteren måler import under salget, elmåleren salg)
    await runde(hass, V)
    assert V.st(WM) == CT, ('import på inverterens tal: ud, selv om elmåleren viser salg', V.st(BS.NET))
    hass, V = await ny(doev=True, hus=4000, elmaaler=lambda n: n - 1000)  # (intet salg – elmåleren viser 1 kW mere salg end inverteren)
    for _ in range(2):
        await runde(hass, V, p_batt=6000, p_net=-5000)
    assert V.st(BS.AKTIV) == 'on' and not BS._d(hass).get('bekraeftet'), 'ind bekræftes kun på det mindste salg af de to'
    hass, V = await ny()
    V.S('number.wattlas_maks_afladeeffekt_w', 8000); V.S(BS.BATT, 3000); V.S(BS.PV, 0)
    V.S(BS.NET, -1000); V.S(BS.MK, 'Deye', {'net_inverter': -4000})
    assert BS.effekt(Laeser(hass), v_(V, p_batt=6000, p_net=-4000), 3000, 0, 100) == 3000, 'effekten reguleres efter det største salg af de to'
    V.S(BS.MK, 'Deye', {})
    assert BS.effekt(Laeser(hass), v_(V, p_batt=6000, p_net=-4000), 3000, 0, 100) == 6000, 'uden elmåler: som før (NET)'
    print('Review 7/12 fund 5: elmåleren gør aldrig salget mindre forsigtigt (stop, eksportloft, import, ind, effekt): OK')


async def salgsstart_113():
    # 1.1.3 salgets start (målt på et rigtigt Deye-anlæg med husforbrug: programmets effekt er et loft for batteriets AFLADNING, eksporten = effekt
    # − hus). En plan med p_batt 3642 W / p_net −918 W og et hus på 2,3 kW gav før effekt 900 W → batteri ca. 1 kW, nettet KØBTE 1,25 kW, og
    # bekræftelsen fejlede efter 60 s uden at effekten nogensinde blev rettet. Begge tolkninger af effekten skal bestå (afladning = det målte)
    k = dict(p_batt=3642, p_net=-918)
    for afladning in (True, False):
        hass, V = await ny(afladning=afladning, oveni=not afladning, hus=2300)
        for _ in range(4):  # 2 min
            await runde(hass, V, **k)
        per = RG.periode(V.nu.hour)
        navn = 'afladning' if afladning else 'eksport'
        assert V.st(WM) == EF and BS._d(hass).get('bekraeftet') and not issue(hass, BS.IND) and not issue(hass, BS.LOFT),             (navn, 'salget bekræftes – ingen reparation', V.st(WM), V.prog(per), V.st(BS.NET))
        assert abs(-float(V.st(BS.NET)) - 918) < BS.MARGEN_W and float(V.st(BS.BATT)) <= 3642 + BS.MARGEN_W and not V.brud,             (navn, 'eksporten ≈ planens, afladningen højst planens', V.st(BS.NET), V.st(BS.BATT))
    hass, V = await ny(afladning=True, hus=2300)
    await runde(hass, V, **k)
    assert V.prog(RG.periode(V.nu.hour))[1] == 3200, ('første effekt = planens eksport + huset (918 + 2300), hele 100 W', V.prog(RG.periode(V.nu.hour)))
    # med sol: huset er batteri + net + SOLEN (sol 2 kW sender ud før salget, batteriet dækker huset på 300 W) – første effekt 3000 + 300
    hass, V = await ny(afladning=True, hus=300, pv=2000)
    await runde(hass, V, p_batt=5000, p_net=-5000)
    assert V.prog(RG.periode(V.nu.hour))[1] == 3300, ('planens eksport ud over solen + huset (med solen i balancen)', V.prog(RG.periode(V.nu.hour)))
    # morgenens tilfælde (hus ca. 300 W, effekt ≈ planens eksport + huset) – uændret: bekræftet straks, ingen regulering bagefter
    for afladning in (True, False):
        hass, V = await ny(afladning=afladning, oveni=not afladning, hus=300)
        await ind(hass, V, p_batt=3600, p_net=-3300)
        n = len(V.log)
        for _ in range(4):
            await runde(hass, V, p_batt=3600, p_net=-3300)
        assert not issue(hass, BS.IND) and V.st(WM) == EF and float(V.st(BS.BATT)) <= 3600 + BS.MARGEN_W, (afladning, V.st(BS.BATT))
        assert not afladning or abs(-float(V.st(BS.NET)) - 3300) < BS.MARGEN_W and skriv(V, n) == [],             ('morgenens salg (det målte: effekten er afladningen)', V.st(BS.NET), skriv(V, n))
    # import under et bekræftet salg (huset springer op, langt under planens afladning): stop som før – "huset bruger planens afladning"
    # fanger det ikke her (hus 3,5 kW + 600 W < planens 6 kW)
    hass, V = await ny(afladning=True, hus=300)
    await ind(hass, V, p_batt=6000, p_net=-2800)
    V.f['hus'] = 3500; V.fysik()
    assert float(V.st(BS.NET)) > BS.MARGEN_W and BS.grund(Laeser(hass), v_(V, p_batt=6000, p_net=-2800)) == 'salget giver import', V.st(BS.NET)
    # huset bruger mere end planens afladning minus MIN_W: intet forsøg (ingen Export First, ingen reparation, intet tal skrevet)
    hass, V = await ny(afladning=True, hus=2000, net_ekstra=1100)  # (batteriet dækker 2 kW, nettet 1,1 kW – huset 3,1 kW)
    assert BS.grund(Laeser(hass), v_(V, **k)) == 'huset bruger planens afladning'
    for _ in range(4):
        await runde(hass, V, **k)
    assert ('valg', WM, EF) not in V.log and V.st(BS.AKTIV) == 'off' and not any(x[1] == BS.AKTIV for x in V.log)         and not issue(hass, BS.IND) and not issue(hass, BS.LOFT), skriv(V)
    # 1.1.11: det samme, når eksportloftet holder effekten under huset + MIN_W (2300 + 600 > 2800) – og ved 2900 W sælges der. Også efter en
    # nedskruning i halvtimen (ned_loft)
    for loft, ned, salg in ((2800, None, False), (2900, None, True), (10000, 2800, False), (10000, 2900, True)):
        hass, V = await ny(afladning=True, hus=2300)
        V.S('number.wattlas_maks_eksport_w', loft)
        if ned:
            BS._d(hass).update(ned_loft=ned, ned_til=V.nu.timestamp() + 1800)
        assert (BS.grund(Laeser(hass), v_(V, **k)) is None) == salg, (loft, ned, BS.grund(Laeser(hass), v_(V, **k)))
        for _ in range(4):
            await runde(hass, V, **k)
        assert (('valg', WM, EF) in V.log) == salg and not issue(hass, BS.IND) and not issue(hass, BS.LOFT), (loft, ned, skriv(V))
    hass, V = await ny(afladning=True, hus=2300)
    V.S(BS.PV, 'unknown')
    assert BS.grund(Laeser(hass), v_(V, **k)) is not None, 'ukendt hus = intet salg'
    # effekten rettes efter målingen FØR bekræftelsen kan fejle: huset stiger efter ind (1 → 2 kW) – første runde efter ind retter effekten,
    # og salget bekræftes inden for BEKRAEFT_S
    hass, V = await ny(afladning=True, hus=1000)
    await runde(hass, V, **k)
    per = RG.periode(V.nu.hour)
    foer = V.prog(per)[1]
    V.f['hus'] = 2000; V.fysik()
    await runde(hass, V, **k)
    assert V.prog(per)[1] > foer and not BS._d(hass).get('bekraeftet'), ('FOERSTE_S: rettet i første runde efter ind', foer, V.prog(per))
    for _ in range(2):
        await runde(hass, V, **k)
    assert BS._d(hass).get('bekraeftet') and V.st(WM) == EF and not issue(hass, BS.IND), ('bekræftet efter rettelsen', V.st(BS.NET))
    assert BS.BEKRAEFT_S >= 3 * BS.FOERSTE_S and BS.REGULER_S == 60, 'bekræftelsen fejler først efter mindst én rettelse; REGULER_S uændret'
    print('1.1.3 salgets start: planens eksport + huset, rettet før bekræftelsen, huset over planens afladning = intet forsøg (begge tolkninger): OK')


async def nedskru_113():
    # 1.1.3 (f): under et salg skrues effekten ned ved fasegrænsen og eksportloftet i stedet for at stoppe; stop kun, når det ikke hjælper inden
    # for NED_S, når effekten allerede står på MIN_W, eller ved hovedsikringen (straks). Før salget starter: som før (ingen start)
    k = dict(p_batt=9000, p_net=-8000)
    for afladning in (True, False):
        hass, V = await ny(afladning=afladning, enfaset=True, hus=300)  # (enfaset: hele salget på fase 1 – 8 kW er 35 A > 25 A)
        V.S('number.wattlas_maks_afladeeffekt_w', 10000)
        fase = []
        for _ in range(70):  # 35 min (over halvtimeskiftet kl. 22:30: så må den op igen – men ikke over fasegrænsen)
            await runde(hass, V, **k)
            fase.append(-float(V.st('sensor.emhass_m_external_ct_w_l1')))
        navn = 'afladning' if afladning else 'eksport'
        assert V.st(WM) == EF and V.st(BS.AKTIV) == 'on', (navn, 'fase over → skruet ned, ikke stoppet', V.st(WM), fase)
        assert max(fase[2:]) <= 25 * 230 and max(fase[2:58]) < 2000 and fase[-1] > 3000,             (navn, 'under fasegrænsen fra runden efter, holdt nede resten af halvtimen, så op – men ikke over grænsen', fase)
        assert V.log.count(('valg', WM, EF)) == 1 and not V.brud, (navn, 'ét forsøg', V.brud)
    # stadig over efter nedskruningen (målingen står over grænsen): stop inden for NED_S, og ingen nyt forsøg resten af halvtimen
    hass, V = await ny()
    await ind(hass, V)
    n = len(V.log)
    V.S('sensor.emhass_m_external_ct_w_l1', -6000)
    await runde(hass, V)
    w = skriv(V, n)
    assert w[0][0] == 'tal' and w[0][2] < 3000 and ('valg', WM, CT) in w and V.st(WM) == CT, ('skruet ned først, så stop', w)
    assert BS._d(hass)['spaerret_til'] > V.nu.timestamp(), 'spærret resten af halvtimen'
    # effekten står allerede på MIN_W, og fasen er stadig over: stop straks (uden at skrive effekten)
    hass, V = await ny()
    await ind(hass, V)
    per = RG.periode(V.nu.hour)
    V.S(f'number.wattlas_program_{per}_power', BS.MIN_W)
    V.S('sensor.emhass_m_external_ct_w_l1', -6000)
    assert BS.grund(Laeser(hass), v_(V)) == 'fasegrænsen'
    n = len(V.log)
    await runde(hass, V)
    assert skriv(V, n)[0] == ('valg', WM, CT), ('ved MIN_W: straks ud', skriv(V, n))
    # over hovedsikringen: straks stop (ingen nedskruning) og spærret
    hass, V = await ny()
    await ind(hass, V)
    V.S('number.wattlas_sikring_a', 25); V.S('number.wattlas_fase_graense_a', 20); V.S('sensor.emhass_m_external_ct_w_l2', -5800)
    assert BS.grund(Laeser(hass), v_(V)) == 'hovedsikringen'
    n = len(V.log)
    await runde(hass, V)
    assert skriv(V, n)[0] == ('valg', WM, CT) and BS._d(hass)['spaerret_til'] > V.nu.timestamp(), ('hovedsikringen: straks stop', skriv(V, n))
    V.S('number.wattlas_sikring_a', 0); V.S('sensor.emhass_m_external_ct_w_l2', -4000)
    assert BS.grund(Laeser(hass), v_(V)) is None or BS.grund(Laeser(hass), v_(V)) != 'hovedsikringen', 'sikring 0 = ikke sat'
    # købssiden over fasegrænsen: et mindre salg hjælper ikke – stop som før
    hass, V = await ny()
    await ind(hass, V)
    V.S('sensor.emhass_m_external_ct_w_l2', 6000)
    assert BS.grund(Laeser(hass), v_(V)) == 'fasegrænsen'
    # eksportloftet sænkes under salget (eller solen stiger): skruet ned, ikke stoppet – eksporten under loftet
    for afladning in (True, False):
        hass, V = await ny(afladning=afladning, oveni=not afladning)
        await ind(hass, V)
        V.S('number.wattlas_maks_eksport_w', 2000)
        for _ in range(3):
            await runde(hass, V)
        assert V.st(WM) == EF and -float(V.st(BS.NET)) <= 2000 and V.st(BS.AKTIV) == 'on', (afladning, 'eksportloft: skruet ned', V.st(BS.NET))
    # før salget starter: over grænsen = ingen start (som før)
    hass, V = await ny()
    V.S('sensor.emhass_m_external_ct_w_l1', -6000)
    assert BS.grund(Laeser(hass), v_(V)) == 'fasegrænsen'
    V.S('sensor.emhass_m_external_ct_w_l1', 300); V.S(BS.NET, -3000); V.S('number.wattlas_maks_eksport_w', 2000)
    assert BS.grund(Laeser(hass), v_(V)) == 'eksportloftet'
    # ukendt måling under salget: straks ud (som før)
    for e in ('sensor.emhass_m_external_ct_w_l1', 'sensor.emhass_m_grid_current_v_l3'):
        hass, V = await ny()
        await ind(hass, V)
        V.S(e, 'nan')
        assert BS.grund(Laeser(hass), v_(V)) == 'fasegrænsen', e
    print('1.1.3 (f): skruet ned ved fasegrænsen og eksportloftet (begge tolkninger), stop ved MIN_W / vedvarende / hovedsikring / ukendt: OK')
    # 1.1.5: fasemålingen står stille under salget (alle tre uændret i 15 min) = ukendt: straks ud (fasevagt.frossen)
    hass, V = await ny()
    await ind(hass, V)
    for i in (1, 2, 3):
        e = f'sensor.emhass_m_external_ct_w_l{i}'
        x = hass.states.get(e).state
        hass.states.async_remove(e); hass.states.async_set(e, x, {}, timestamp=V.nu.timestamp() - 900)
    assert BS.grund(Laeser(hass), v_(V)) == 'fasemålingen står stille'
    n = len(V.log)
    await runde(hass, V)
    assert skriv(V, n)[0] == ('valg', WM, CT), ('fasemålingen står stille: straks ud', skriv(V, n))
    print('1.1.5: frossen fasemåling under salget: straks ud: OK')


async def salgsloft_113():
    # 1.1.3 (e): inverterens eget salgsloft (Deye Solarman: grid_max_export_power – Max Sell Power). Over hovedsikringen (3 × A × 230 V) med
    # salget fra batteriet slået til: en reparation, intet skrives. Og Wattlas' eksportloft regnes aldrig højere end inverterens, når det kan læses
    from custom_components.wattlas import plan as PL
    SL = f'number.{P}_grid_max_export_power'
    hass, V = await ny()
    kendt = KANAL == 'deye'  # (ESPHome/SunMate: intet kendt navn – intet tjek, intet loft)
    V.S(SL, 12000); V.S('number.wattlas_sikring_a', 16)
    await runde(hass, V)
    i = ir.async_get(hass).async_get_issue('wattlas', BS.SALGSLOFT)
    assert (i is not None) == kendt, ('salgsloft 12000 W > 3 × 16 A × 230 V = 11040 W: reparation', i)
    assert not kendt or (i.translation_placeholders['loft'], i.translation_placeholders['graense']) == ('12000', '11040'), i.translation_placeholders
    assert not any(x[1] == SL for x in V.log), 'Wattlas ændrer ikke inverterens salgsloft'
    for st in ({SL: 11000}, {'number.wattlas_sikring_a': 0}, {BS.INDSTILLING: 'off'}, {SL: 'unavailable'}, {'number.wattlas_sikring_a': 'unknown'}):
        hass, V = await ny()
        V.S(SL, 12000); V.S('number.wattlas_sikring_a', 16)
        for e, x in st.items():
            V.S(e, x)
        await runde(hass, V)
        assert not issue(hass, BS.SALGSLOFT), (st, 'intet tjek / under sikringen: ingen reparation')
    hass, V = await ny()
    V.S(SL, 12000); V.S('number.wattlas_sikring_a', 16)
    await runde(hass, V)
    V.S(SL, 10000)
    await runde(hass, V)
    assert not issue(hass, BS.SALGSLOFT), 'sat ned: reparationen forsvinder'
    # eksportloftet: min(Wattlas', inverterens) – i planen (bestillingen, planens tjek, reguleringens valg) og i salget; ukendt = Wattlas' eget
    hass, V = await ny()
    L = Laeser(hass)
    V.S(SL, 5000)
    assert BS.eksportloft(L) == (5000 if kendt else 10000), BS.eksportloft(L)
    V.S(SL, 'unavailable')
    assert BS.eksportloft(L) == 10000, "inverterens ukendt: Wattlas' eget"
    V.S(SL, 'nan')
    assert BS.eksportloft(L) == 10000
    V.S(SL, 5000)
    if kendt:
        p = {'pv': [9000.0], 'koeb': [1.0], 'salg': [0.5], 'intervaller': 1}
        d = BE.basis(L, p, 50, 100, 5000, 5000)
        assert d['maximum_power_to_grid'] == 5000 and d['compute_curtailment'], ('bestillingen (og den lette hjerne) bruger inverterens loft', d['maximum_power_to_grid'])
        assert not PL._inden_for(L, 0, -6000, 50) and PL._inden_for(L, 0, -5000, 50), 'planens tjek'
        slot = V.nu.timestamp() // 1800 * 1800
        V.S('sensor.emhass_gemt_plan', (V.nu - timedelta(minutes=1)).isoformat(), {'schema': 1, 'rows': [[slot, 3000, -6000, 30]]})
        V.S('number.wattlas_maks_ladeeffekt_w', 8000); V.S('number.wattlas_maks_netimport_w', 11000)
        assert RG._valgt(L)['mode'] == 'Ingen', 'reguleringen: en række over inverterens loft er ikke gyldig'
        v = v_(V, p_batt=6000, p_net=-6000)
        assert BS.effekt(L, v, None, 0, 0) <= 5000, ('salget: højst inverterens loft', BS.effekt(L, v, None, 0, 0))
    print("1.1.3 (e): inverterens salgsloft over hovedsikringen = reparation (intet skrevet); eksportloftet = min(Wattlas', inverterens): OK")


asyncio.run(main())
asyncio.run(saelg_112())
asyncio.run(audit_0712())
asyncio.run(salgsstart_113())
asyncio.run(nedskru_113())
asyncio.run(salgsloft_113())
print(f'Batterisalg {KANAL} ({EF}/{CT}): alt OK')
