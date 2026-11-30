# Egenskaber for forbrugernes fasevagt (fasevagt.py) og reguleringens valg af planrække (reguler._valgt) på tilfældige tilstande:
#  fasevagt: sand ved enhver fase eller import over hovedsikringen, mens forbrugeren kører; mere last slukker den aldrig; kører forbrugeren
#            ikke, er den falsk; "over reguleringsgrænsen" kun, når sikringen er sat højere end fasegrænsen
#  planvalg: en række uden for batteriets/nettets grænser, med SOC uden for 5–100 eller i forkert halvtime bruges aldrig; to rækker for samme
#            halvtime = ingen plan; ældre end 2 t eller forkert skema = ingen plan; "Frisk" kun under 12 min og i samme halvtime
# Kør: python tests/test_egenskaber_vagter.py
import asyncio, random
from datetime import datetime
from tvillingtest import ny_hass
from custom_components.wattlas import fasevagt as FV, reguler as RG
from custom_components.wattlas.strompris import Laeser
from homeassistant.util import dt as dt_util


async def main():
    hass = await ny_hass()
    rnd = random.Random(1204)
    u, v = rnd.uniform, rnd.choice
    S = hass.states.async_set
    n = {'over': 0, 'ikke_over': 0, 'monoton': 0, 'regulering': 0, 'plan_gyldig': 0, 'plan_afvist': 0, 'frisk': 0, 'reserve': 0}
    # fasevagt
    for runde in range(20000):
        g, sik, imp = v((10, 16, 20, 25)), v((0, 0, 16, 20, 25, 35, 50)), v((0, 6000, 11000, 17000))
        kører = rnd.random() < .7
        ct, vv, net = [u(-5000, 14000) for _ in range(3)], [u(212, 248) for _ in range(3)], u(-8000, 25000)
        for k, x in ((FV.FASE, g), (FV.SIKRING, sik), (FV.IMPORT, imp), (FV.NET, net), (FV.FRISK, 'on' if kører or rnd.random() < .5 else 'off'),
                     ('switch.wattlas_forbruger1_aktiv', 'on' if kører or rnd.random() < .5 else 'off'), ('text.wattlas_forbruger1_entitet', 'switch.vp'),
                     ('switch.vp', 'on' if kører else v(('off', 'unavailable')))):
            S(k, str(x))
        for i in range(3):
            S(FV.CT[i], str(ct[i])); S(FV.V[i], str(vv[i]))
        if kører:
            S(FV.FRISK, 'on'); S('switch.wattlas_forbruger1_aktiv', 'on')
        L = Laeser(hass)
        ob, orr = FV.overbelaster(1)(L)[0], FV.over_regulering(1)(L)[0]
        s = max(sik, g)
        forventet = kører and (net > imp * (s / g) or any(ct[i] > s * vv[i] for i in range(3)))
        assert ob is forventet, (runde, ob, forventet, g, sik, imp, net, ct, vv)
        assert not orr or (sik > g and kører), (runde, 'over regulering uden højere sikring', sik, g)
        if kører and sik > g:
            assert orr is (net > imp or any(ct[i] > g * vv[i] for i in range(3))), (runde, 'over regulering')
            n['regulering'] += orr
        n['over' if ob else 'ikke_over'] += 1
        if ob:  # mere last på en fase eller på nettet slukker den aldrig
            i = rnd.randrange(3)
            S(FV.CT[i], str(ct[i] + u(0, 5000))); S(FV.NET, str(net + u(0, 5000)))
            assert FV.overbelaster(1)(Laeser(hass))[0] is True, (runde, 'monotoni')
            n['monoton'] += 1
    # en måling, der ikke kan sammenlignes (nan), tæller som over – vagten slår til
    for e, x in ((FV.FRISK, 'on'), ('switch.wattlas_forbruger1_aktiv', 'on'), ('switch.vp', 'on'), (FV.FASE, 16), (FV.SIKRING, 0), (FV.IMPORT, 11000),
                 (FV.NET, 0), *((FV.CT[i], 100) for i in range(3)), *((FV.V[i], 230) for i in range(3))):
        S(e, str(x))
    assert FV.overbelaster(1)(Laeser(hass))[0] is False
    for e in (FV.CT[1], FV.V[2], FV.NET):
        S(e, 'nan')
        assert FV.overbelaster(1)(Laeser(hass))[0] is True, e
        S(e, '100' if e != FV.V[2] else '230')
    # planvalg
    ur = dt_util.now
    for runde in range(20000):
        nu = datetime(2030, 2, 3, rnd.randint(0, 23), rnd.randint(0, 59), rnd.randint(0, 59), tzinfo=dt_util.get_default_time_zone())
        dt_util.now = lambda tz=None, n_=nu: n_
        t = nu.timestamp()
        slot = (t // 1800) * 1800
        lade, aflade, eksp, imp = v((5000, 10000)), v((5000, 10000)), v((3000, 10000)), v((6000, 11000))
        for k, x in (('number.wattlas_maks_ladeeffekt_w', lade), ('number.wattlas_maks_afladeeffekt_w', aflade),
                     ('number.wattlas_maks_eksport_w', eksp), ('number.wattlas_maks_netimport_w', imp)):
            S(k, str(x))
        alder = v((10, 300, 700, 730, 1790, 3600, 7100, 7300, -60))
        skema = v((1, 1, 1, 2, None))
        raekker = []
        for _ in range(rnd.randint(0, 4)):
            raekker.append([v((slot, slot, slot - 1800, slot + 1800, 'x')), u(-12000, 12000), u(-12000, 12000), v((u(0, 110), 5, 100, 4.9))])
        S('sensor.emhass_gemt_plan', dt_util.utc_from_timestamp(t - alder).isoformat(), {'schema': skema, 'rows': raekker})
        sel = RG._valgt(Laeser(hass))
        gyldige = [r for r in raekker if r[0] == slot and -lade <= r[1] <= aflade and -eksp <= r[2] <= imp and 5 <= r[3] <= 100]
        ventet = skema == 1 and 0 <= alder < 7200 and len(gyldige) == 1
        assert sel['valid'] is ventet, (runde, sel, ventet, alder, skema, raekker)
        if ventet:
            r = sel['row']
            assert r == gyldige[0], (runde, r)
            frisk = alder < 720 and (t - alder) // 1800 == t // 1800
            assert sel['mode'] == ('Frisk' if frisk else 'Reserve'), (runde, sel['mode'], alder)
            n['plan_gyldig'] += 1
            n['frisk' if frisk else 'reserve'] += 1
        else:
            assert sel['mode'] == 'Ingen' and sel['row'] == [], (runde, sel)
            n['plan_afvist'] += 1
    dt_util.now = ur
    assert all(x > 100 for x in n.values()), n
    await hass.async_stop(force=True)
    print(f'Fasevagtens og planvalgets egenskaber: OK ({n})')


asyncio.run(main())
