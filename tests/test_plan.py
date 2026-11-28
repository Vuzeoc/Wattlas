# Omskrivningen fase 3: planens gyldighed i Python (plan.py) = skabelonerne fra 0.9.0 (tests/tvilling/emhass_reserveplan.yaml) på tilfældige
# tilstande: rækken skal dække den aktuelle halvtime, planen højst være to timer gammel. Kør: python tests/test_plan.py
import asyncio, random
from tvillingtest import beskrivelser, ny_hass, sammenlign, skabeloner
from custom_components.wattlas import plan as PL


async def main():
    hass = await ny_hass()
    S = hass.states.async_set
    alle = skabeloner('emhass_reserveplan')
    beskrivelser(PL.SENSORER, alle)
    rnd = random.Random(11)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    from homeassistant.util import dt as dt_util

    def tilfaeldig():
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        t = dt_util.now().timestamp()
        slot = (t // 1800) * 1800
        raekke = vaelg([slot, -1000, 0, 50], [slot, -1000, 0, 50], [slot - 1800, 1, 2, 3], [slot, 1, 2], [str(int(slot)), 1, 2, 3], [None, 1, 2, 3],
                       {'a': 1, 'b': 2, 'c': 3, 'd': 4}, 'abcd', None, [slot + 0.0, 'x', 'y', 'z'])
        S(PL.PLANVALG, vaelg('Frisk', 'Reserve', 'Frisk', 'Ingen', 'unknown'),
          {'row': raekke, 'generated': vaelg(t - rnd.uniform(-60, 8000), t - 100, str(t - 50), None, 'x', t - 7199, t - 7201)})
        for e in (PL.BRUGBAR, PL.STYRING, PL.KLAR, PL.FRISK, PL.KANAL):
            S(e, vaelg('on', 'on', 'on', 'off', 'unavailable'))

    ens, udfald = sammenlign(hass, alle, PL.SENSORER, PL.Laeser, tilfaeldig, 2000)
    assert ens > 3500 and all({'True', 'False'} <= udfald[b.noegle] for b in PL.SENSORER), (ens, udfald)
    print(f'Planens gyldighed i Python = skabelonerne fra 0.9.0 ({ens} sammenligninger): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
