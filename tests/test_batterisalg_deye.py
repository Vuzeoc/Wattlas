# 1.1.0: salg fra batteriet i styringen – Deye via Solarman (eksperimentel, standard fra). Kontrakten (invarianter 1–8): wattlas-src/port/
# KONTRAKT_batterisalg_deye.md. Reguleringens runde (reguler.koer) kører mod en falsk Deye efter måleprøven i december 2026: i "Export First" sælger
# batteriet det AKTIVE programs effekt (Deyes eget ur – kan afvige fra Wattlas'), ned til programmets SOC (ANTAGET, ikke målt), og "Zero Export
# To CT" stopper det. Den falske Deye kan: tage imod uden at udføre (døv), afvise tilstanden, lyve om tilstanden og læse effekten som afladning
# i stedet for eksport (b). Vagten `inv1` ser hver skrivning: mens tilstanden er Export First, har højst ét program effekt > 0, og aldrig
# Wattlas' standardværdi. Kør: python tests/test_batterisalg_deye.py
import asyncio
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
WM, EF, CT, LOAD = f'select.{P}_work_mode', 'Export First', 'Zero Export To CT', 'Zero Export To Load'
STD_W = 17000  # Wattlas' egen afladegrænse i programmerne (selvforbrug) – må aldrig stå i Export First
K.VENT_S = BS.VENT_S = 0.05  # (de falske tjenester svarer straks; en døv/afvisende enhed skal ikke koste 15 s pr. skrivning)


class Verden:
    def __init__(self, hass):
        self.hass, self.log, self.brud = hass, [], []
        self.f = dict(per=None, doev=False, afvis=False, lyver=False, afladning=False, hus=1500, pv=0, soc=60, net_ekstra=0)
        self.nu = datetime(2030, 1, 15, 22, 0, 10, tzinfo=dt_util.get_default_time_zone())

    def S(self, e, x, a=None):
        s = self.hass.states.get(e)
        self.hass.states.async_set(e, str(x), a if a is not None else (dict(s.attributes) if s else {}), timestamp=self.nu.timestamp())

    def st(self, e):
        s = self.hass.states.get(e)
        return s.state if s else 'unknown'

    def prog(self, i):
        return float(self.st(f'number.wattlas_program_{i}_soc')), float(self.st(f'number.wattlas_program_{i}_power'))

    def fysik(self):
        """Deye efter måleprøven: i Export First sælger det aktive program (Deyes ur) sin effekt ned til programmets SOC (antaget)."""
        f = self.f
        per = f['per'] or RG.periode(self.nu.hour)
        s_soc, w = self.prog(per)
        saelger = (self.st(WM) == EF or f['lyver']) and not f['doev'] and f['soc'] > s_soc and w > 0
        if saelger:
            batt, net = (w, -(w - f['hus'])) if f['afladning'] else (w * 1.087, -w * 0.96)  # (b: effekt = afladning / = eksport som målt)
        else:
            batt, net = f['hus'], 0  # Zero Export To CT: batteriet dækker huset
        self.S(BS.BATT, round(batt)); self.S(BS.NET, round(net - f['pv'] + f['net_ekstra'])); self.S(BS.PV, f['pv'])
        self.S(BS.SOC, f['soc']); self.S('sensor.emhass_m_load_w_totalpower', 50 if saelger else f['hus'])  # (målt: huset 46–69 W under salg)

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
    hass.data['wattlas_opsaetning'] = {'kanal': 'deye', 'prefix': P}
    for e, x in (('binary_sensor.wattlas_konfigureret', 'on'), ('switch.emhass_har_overtaget', 'on'), ('switch.emhass_styring_aktiv', 'on'),
                 ('switch.wattlas_skygge', 'off'), ('binary_sensor.wattlas_solsalg_stoppet', 'off'), ('sensor.wattlas_aktiv_regel', 'ingen'),
                 ('sensor.emhass_ui_salgspris', 1.5), ('number.wattlas_reserve', 15), ('number.wattlas_maks_eksport_w', 10000),
                 ('number.wattlas_maks_afladeeffekt_w', 8000), ('number.wattlas_fase_graense_a', 25), ('sensor.emhass_ui_afladegraense_w', STD_W),
                 (BS.INDSTILLING, 'on'), (BS.AKTIV, 'off'), (BS.BRUGERENS, 'unknown'), ('switch.wattlas_netladning', 'off'), ('switch.wattlas_solsalg', 'on'),
                 ('switch.emhass_plan_gyldig', 'on'), ('number.emhass_plan_batteri_w', 0), ('number.emhass_plan_net_w', 0), ('number.emhass_plan_soc', 0)):
        V.S(e, x)
    V.S(WM, CT, {'options': [EF, LOAD, CT]})
    for i in range(1, 7):
        V.S(f'switch.emhass_netladning_p{i}', 'off')
        V.S(f'number.wattlas_program_{i}_soc', 15, {'min': 0, 'max': 100, 'step': 1})
        V.S(f'number.wattlas_program_{i}_power', STD_W, {'min': 0, 'max': 20000, 'step': 1})
    for i in (1, 2, 3):
        V.S(f'sensor.emhass_m_grid_current_v_l{i}', 230); V.S(f'sensor.emhass_m_external_ct_w_l{i}', 300)

    async def tal(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        V.log.append(('tal', e, float(call.data['value'])))
        if e in V.f.get('doev_tal', ()):  # (dette tal tager ikke imod)
            return
        V.S(e, float(call.data['value']))
        if e.startswith('number.wattlas_program_'):  # (planens tal ændrer intet i inverteren)
            V.inv1(('tal', e, call.data['value']))
            V.fysik()

    async def valg(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        V.log.append(('valg', e, call.data['option']))
        if not V.f['afvis']:
            V.S(e, call.data['option'])
        V.inv1(('valg', e, call.data['option']))
        V.fysik()

    async def kontakt(call):
        e = call.data['entity_id']
        for x in (e if isinstance(e, list) else [e]):
            V.log.append(('kontakt', x, call.service))
            V.S(x, 'on' if call.service == 'turn_on' else 'off')

    async def tekst(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        V.log.append(('tekst', e, call.data['value'])); V.S(e, call.data['value'])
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
    return [x for x in V.log[fra:] if x[0] == 'valg' or x[0] == 'tal' and x[1].startswith(('number.wattlas_program_', f'number.{P}_program_'))]


async def ind(hass, V, **k):
    """Fra normal drift ind i salget og bekræftet (to runder)."""
    await runde(hass, V, **k)
    await runde(hass, V, **k)
    assert V.st(WM) == EF and V.st(BS.AKTIV) == 'on' and BS._d(hass).get('bekraeftet'), (V.st(WM), V.log[-6:])


async def main():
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
    assert g and g[-1][1] == ['select', 'select_option', {'entity_id': WM, 'option': LOAD}] and V.log.index(g[-1]) < V.log.index(('valg', WM, EF)), \
        ('inv. 2: nødstoppets plan gemt med tilstanden først, før Export First', g)
    assert V.log.index(('kontakt', BS.AKTIV, 'turn_on')) < V.log.index(('lager',)) < V.log.index(('valg', WM, EF)), 'flaget før skrivningen – og gemt'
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
    for _ in range(4):
        await runde(hass, V)
    assert V.st(WM) == CT and V.st(BS.AKTIV) == 'off' and issue(hass, BS.IND), ('inv. 4: intet salg målt → ud + reparation', V.st(WM))
    hass, V = await ny()
    await ind(hass, V)
    V.f['afvis'] = True  # tilstanden kan ikke sættes tilbage
    n = len(V.log)
    await runde(hass, V, p_batt=0, p_net=500)
    assert V.st(WM) == EF and V.st(BS.AKTIV) == 'on' and issue(hass, BS.UD), 'inv. 4: står stadig i Export First'
    assert all(V.prog(i)[1] == 0 for i in range(1, 7)) and not V.brud, ('alle programmer sikre, ingen standardværdier', [V.prog(i) for i in range(1, 7)], V.brud)
    await K.kald(hass, 'emhass_selvforbrug')
    assert all(V.prog(i)[1] == 0 for i in range(1, 7)) and not K._givet_tilbage(hass) and not V.brud, 'selvforbruget skriver ikke reserven/afladegrænsen'
    V.f['afvis'] = False
    await runde(hass, V, p_batt=0, p_net=500)
    assert V.st(WM) == CT and V.st(BS.AKTIV) == 'off' and not issue(hass, BS.UD), 'ud, når den tager imod igen'
    hass, V = await ny()
    await ind(hass, V)
    V.f['lyver'] = True  # tilstanden siger ude, men batteriet sælger videre
    n = len(V.log)
    for _ in range(4):
        await runde(hass, V, p_batt=0, p_net=500)
    assert V.st(BS.AKTIV) == 'on' and issue(hass, BS.UD) and all(V.prog(i)[1] == 0 for i in range(1, 7)), ('inv. 4: ud bekræftes på målt effekt', V.st(BS.AKTIV))
    assert V.log[n:].count(('valg', WM, CT)) == 2, ('inv. 6: tilstanden kun skrevet ved ud og ved det nye forsøg', skriv(V, n))
    assert not K._givet_tilbage(hass)
    V.f['lyver'] = False
    await runde(hass, V, p_batt=0, p_net=500)
    assert V.st(BS.AKTIV) == 'off' and not issue(hass, BS.UD)
    for doev in ('number.wattlas_program_1_power', 'number.wattlas_program_2_soc', 'number.wattlas_program_6_power'):  # (6 = det aktive kl. 22)
        hass, V = await ny(doev_tal={doev})  # et program tager ikke imod: ingen Export First
        for _ in range(3):
            await runde(hass, V)
        assert ('valg', WM, EF) not in V.log and V.st(BS.AKTIV) == 'off' and not V.brud, (doev, 'inv. 1/2: et program ikke læst tilbage → ingen Export First')
        assert doev.endswith('6_power') or sum(1 for x in V.log if x[:2] == ('tal', doev)) == 1, (doev, 'inv. 6: et mislykket forsøg giver hvile')
    hass, V = await ny()  # brugeren skifter selv tilstand under salget: den er det nye valg, og Wattlas skriver ikke den gamle tilbage
    await ind(hass, V)
    n = len(V.log)
    V.S(WM, LOAD); V.fysik()
    for _ in range(9):  # (planen sælger stadig: ingen Export First oven i brugerens valg – først efter hvilen)
        await runde(hass, V)
    assert V.st(BS.BRUGERENS) == LOAD and V.st(BS.AKTIV) == 'off' and not any(x[0] == 'valg' for x in V.log[n:]), V.log[n:]
    hass, V = await ny()  # solen sender ud, når salget er slut: ud er bekræftet (eksporten er solens, ikke batteriets)
    await ind(hass, V)
    V.f['pv'] = 3000; V.fysik()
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
            ('måling ukendt', {BS.NET: 'unavailable'}, {}), ('pv ukendt', {BS.PV: 'unknown'}, {}), ('eksportloft', {'number.wattlas_maks_eksport_w': 2000}, {}),
            ('fasegrænse', {'sensor.emhass_m_external_ct_w_l2': 6000}, {}), ('fase ukendt', {'sensor.emhass_m_grid_current_v_l3': 'unknown'}, {}),
            ('tilsidesat', {}, {'ts': 'brug'}), ('storm', {}, {'storm': {'paa': True, 'r': 80, 'lad': False}}), ('elbil', {}, {'elbil': True}),
            ('fuldladning', {}, {'fuld_aktiv': True}), ('styrekanal/data', {}, {'drift_ok': False}), ('import', {}, {})]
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
    V.S(WM, EF); V.S(BS.AKTIV, 'on'); V.fysik()  # … og reguleringen selv: ud før noget andet, også når planen stadig sælger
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
            assert NP.lav(hass, 'deye_solarman', M.for_opsaetning(hass.data['wattlas_opsaetning']))['inverter'][0][:3] ==                 ['select', 'select_option', {'entity_id': WM, 'option': CT}]
            continue
        w = skriv(V, n)
        assert w[0] == ('valg', WM, CT) and V.st(WM) == CT and not V.brud, (vej, 'flaget væk: tilstanden ud før programmerne', w[:3], V.brud)
    print('Inv. 2: nedlukning (tilstanden; ved_stop) og genstart (ud først, hvile), flaget væk (EF + husket = vores): OK')

    # ---- inv. 2 + 3: stubbens nødstop (død kerne) afspiller tilstanden først; programmer kun når den er ude; tjekket kræver brugerens ------
    hass, V = await ny()
    d = hass.data['wattlas_opsaetning']
    prox = M.for_opsaetning(d)
    for i in range(1, 7):
        V.S(f'select.{P}_program_{i}_charging', 'Disabled')
        V.S(f'number.{P}_program_{i}_soc', 30, {'min': 0, 'max': 100}); V.S(f'number.{P}_program_{i}_power', 3000 if i == 6 else 0, {'min': 0, 'max': 20000})
    V.S(f'switch.{P}_battery_grid_charging', 'off'); V.S(f'switch.{P}_export_surplus', 'on'); V.S('switch.emhass_styring_aktiv', 'unavailable')
    ingen = NP.lav(hass, 'deye_solarman', prox)
    assert not any(k[0] == 'select' and k[2]['entity_id'] == WM for k in ingen['inverter']) and WM not in ingen['tjek'], 'uden salg: planen som før'
    V.S(WM, EF); V.S(BS.AKTIV, 'unavailable')  # død kerne: Wattlas' egne entiteter er utilgængelige – gemt i Wattlas' lager
    hass.data[indstilling.LAGER] = (None, {BS.AKTIV: ['on', V.nu.isoformat()], BS.BRUGERENS: [LOAD, V.nu.isoformat()]})
    plan = NP.lav(hass, 'deye_solarman', prox)
    assert plan['inverter'][0][:3] == ['select', 'select_option', {'entity_id': WM, 'option': LOAD}], plan['inverter'][0]
    assert all(f"not is_state('{WM}', 'Export First')" in k[3] for k in plan['inverter'] if k[1] == 'set_value')
    V.S(BS.BRUGERENS, EF); hass.data[indstilling.LAGER][1][BS.BRUGERENS] = [EF, V.nu.isoformat()]
    assert BS.i_plan(hass) == (WM, CT), 'aldrig Export First som brugerens i planen'
    hass.data[indstilling.LAGER][1][BS.BRUGERENS] = [LOAD, V.nu.isoformat()]; V.S(BS.BRUGERENS, 'unavailable')
    assert f"is_state('{WM}', '{LOAD}')" in plan['tjek'] and f"is_state('{WM}', '{LOAD}')" in plan['tjek_mild']
    ns = Noedstop(hass, types.SimpleNamespace(async_save=lambda p: asyncio.sleep(0)), plan)
    V.f['afvis'] = True; n = len(V.log)
    await ns._afspil('inverter')
    assert not any(x[0] == 'tal' for x in V.log[n:]) and not ns._tjek(), ('stub: står den i Export First, skrives ingen programmer', V.log[n:])
    V.f['afvis'] = False; n = len(V.log)
    await ns._afspil('inverter')
    w = skriv(V, n)
    assert w[0] == ('valg', WM, LOAD) and any(x[0] == 'tal' for x in w[1:]) and ns._tjek(), ('stub: tilstanden først, så programmerne', w)
    hass.data[indstilling.LAGER] = (None, {})
    assert not any(k[2].get('entity_id') == WM for k in NP.egen_plan(hass, d)['inverter']), 'intet husket: ingen tilstand i planen'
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
    for kanal, kan in (('deye', True), ('deye_parallel', False), ('deye_esphome', False), ('sunmate', False), ('growatt', False)):
        hass, V = await ny()
        hass.data['wattlas_opsaetning'] = {'kanal': kanal, 'prefix': P}
        assert (BS.entitet(hass) is not None) == kan and BS.tilladt(Laeser(hass)) == kan, kanal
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
    V.S(WM, CT, {'options': [LOAD, CT]})
    assert BE.basis(Laeser(hass), p, 50, 100, 5000, 5000)['set_nodischarge_to_grid'] is True, 'en inverter uden Export First: låst'
    V.S(WM, CT, {'options': [EF, LOAD, CT]})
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
    print('Inv. 8: indstilling, kanal (kun Deye via Solarman), planens salg og den låste plan: OK')

    # ---- de rene dele: effekten og målet ----
    hass, V = await ny()
    L = Laeser(hass)
    assert BS.maal_soc(L, {'maal': 22}) == 25 and BS.maal_soc(L, {'maal': 5}) == 15, 'målet rundes op og er mindst reserven'
    v = v_(V, p_batt=9000, p_net=-8000)
    assert BS.effekt(L, v, None, 0, 0) == 8000, 'højst afladeeffekten'
    V.S('number.wattlas_maks_eksport_w', 4000)
    assert BS.effekt(L, v, None, 0, 0) == 4000 and BS.effekt(L, v, 6000, 0, 10) == 4000, 'højst eksportloftet – også en tidligere højere'
    V.S(BS.NET, -3000); assert BS.effekt(L, v_(V, p_batt=3000, p_net=-2000), 3000, 0, 100) == 2000, 'for meget ud: ned'
    assert BS.effekt(L, v_(V, p_batt=3000, p_net=-2000), 3000, 50, 100) == 3000, 'højst hvert minut'
    print('Effekt og mål: OK')


asyncio.run(main())
