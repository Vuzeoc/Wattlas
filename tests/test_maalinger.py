# Omskrivningen fase 7: kanalernes 14 målinger i Python (maalinger.py) = skabelonerne i hver af de 12 kanalers emhass_maalinger.yaml fra
# før flytningen (tests/tvilling/kanaler_fase7/<kanal>.yaml). Tilfældige målekilder (kanalens egne navne, "Ingen", andre kanalers, ukendt),
# værdier (tal, tekst, unknown/unavailable, "normal"), prøvetider (friske, gamle, manglende, tekst) og ødelagte egenskaber køres gennem
# HA's egne skabeloner og Python: tilstand, egenskaber og tilgængelighed skal være ens. Kør: python tests/test_maalinger.py
import asyncio, random, re
from datetime import datetime, timedelta
import yaml
from tvillingtest import REPO, ny_hass, sammenlign
from custom_components.wattlas import maalinger as MA
from custom_components.wattlas.strompris import Laeser
from homeassistant.helpers import template as T
from homeassistant.util import dt as dt_util


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
KANALER = sorted(p.stem for p in (REPO / 'tests/tvilling/kanaler_fase7').glob('*.yaml'))
assert len(KANALER) == 12, KANALER


def skabeloner(kanal):
    d = yaml.load((REPO / f'tests/tvilling/kanaler_fase7/{kanal}.yaml').read_text(encoding='utf-8'), L_)
    return {s['unique_id']: (k, s) for b in d['template'] if 'triggers' not in b for k in ('sensor', 'binary_sensor') for s in (b.get(k) or [])
            if k == 'sensor' or s['unique_id'] == 'emhass_ui_styrekanalfejl'}  # (styrekanalen selv er stadig kanalens YAML)


async def main():
    # den installerede kanal læses fra opsætningen (installerens navne → kanalens mappe); uden opsætning ingen målekilde
    falsk = lambda *data: type('H', (), {'data': {}, 'config_entries': type('C', (), {'async_entries': lambda self, d: [type('E', (), {'data': x})() for x in data]})()})()  # noqa: E731
    assert (MA._mappe(falsk({'kanal': 'spf'})), MA._mappe(falsk({'kanal': 'deye'})), MA._mappe(falsk()), MA._mappe(falsk({'kanal': 'x'}))) == (
        'growatt_spf', 'deye_solarman', None, None)
    from custom_components.wattlas import installer
    assert {m for m, _p in installer.KANALER.values()} == set(MA.KILDER), 'hver kanal har sine målekilder'
    hass = await ny_hass()
    T.render_info = getattr(T, 'render_info', None)
    rnd = random.Random(23)
    v = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [datetime(2030, 3, 4, 10, 0, tzinfo=dt_util.get_default_time_zone())]
    dt_util.now = lambda tz=None: nu[0]
    i_alt = 0
    for kanal in KANALER:
        alle = skabeloner(kanal)
        assert sorted(alle) == sorted(b.noegle for b in MA.SENSORER), (kanal, sorted(alle))
        for b in MA.SENSORER:  # navn, enhed og klasser som skabelonen; tilgængeligheden bruger now() → genberegnes hvert minut
            g = alle[b.noegle][1]
            if b.domaene == 'binary_sensor':
                assert (b.navn, b.device_class, b.til_s, b.fra_s, b.minut) == (g['name'], g['device_class'], g['delay_on']['seconds'], g['delay_off']['seconds'], False), b
                continue
            assert (b.navn, b.ikon, b.enhed, b.device_class, b.state_class) == (g['name'], g.get('icon'), g.get('unit_of_measurement'), g.get('device_class'),
                                                                               g.get('state_class')), (kanal, b.noegle)
            assert b.minut and 'now()' in g['availability'], (kanal, b.noegle)
        egne = sorted({n for s in alle.values() for l in re.findall(r"maalekilde'\) in \[([^\]]*)\]", s[1].get('availability', '')) for n in re.findall(r"'(\w+)'", l)})
        assert sorted(MA.KILDER[kanal]) == egne, (kanal, egne)
        MA._mappe = lambda h, k=kanal: k  # (den installerede kanal)
        andre = sorted({x for l in MA.KILDER.values() for x in l} - set(egne))

        def tilfaeldig():
            nu[0] += timedelta(seconds=rnd.randint(1, 120))
            t = nu[0].timestamp()
            kilde = v(*egne, *egne, 'Ingen', 'unknown', *(andre[:1] or ['Ingen']))  # (også en anden kanals navn: ikke denne kanals måling)
            vaerdier = {k: v('1234.5', '-300', '0', '52.1', 'x', 'unknown', 'unavailable', 42, -1234.0, 'normal', 'Normal', 'Fejl', '', 'NORMAL', None)
                        for k, *_ in MA.MAAL if rnd.random() < .9}
            attr = {'values': v(vaerdier, vaerdier, vaerdier, {}, None, 'x'), 'raw_reported': v({k: t - 3 for k in vaerdier}, {}, None, {'load_w_totalpower': 'x'}),
                    'sample_time': v(t - 5, t - 24.9, t - 25.1, t + 3, t - 600, None, 'x')}
            hass.states.async_set(MA.MK, kilde, {k: x for k, x in attr.items() if x is not None or rnd.random() < .5})
            for e, x in (('switch.emhass_styring_aktiv', v('on', 'off', 'unavailable')), ('binary_sensor.emhass_styrekanal_ok', v('on', 'off', 'unavailable'))):
                hass.states.async_set(e, x) if rnd.random() < .9 else hass.states.async_remove(e)
        ens, udfald = sammenlign(hass, alle, MA.SENSORER, Laeser, tilfaeldig, 300)
        mangler = {k: sorted(u) for k, u in udfald.items() if len(u) < 2 or ('utilgængelig' not in u and k.startswith('emhass_m_'))}  # (styrekanalfejlen er altid tilgængelig)
        assert not mangler, (kanal, mangler)
        i_alt += ens
    dt_util.now = ur
    await hass.async_stop(force=True)
    print(f'Kanalernes målinger i Python = skabelonerne i alle {len(KANALER)} kanaler ({i_alt} sammenligninger): OK')



# audit 4/12 A7: "friske målinger" kræver målekildens navn i noedstop.KANALER – samme navne som maalinger.KILDER (en ny kanal skal stå begge steder)
from custom_components.wattlas import noedstop as NS, sensor as SE  # noqa: E402
assert set(NS.KANALER) == {n for v in MA.KILDER.values() for n in v}, set(NS.KANALER) ^ {n for v in MA.KILDER.values() for n in v}
# audit 4/12 A4/D6: målingernes meldetid, målekildens tal og dagslog/regnskab skrives ikke i databasen (gendannes uden den)
assert all(b.klasse == 'uden_attributter' for b in MA.SENSORER if b.noegle.startswith('emhass_m_'))
assert {'values', 'raw_reported', 'sample_time', 'dage', 'regnskab'} <= SE.HuskendeSensor._unrecorded_attributes
print('Målekildernes navne ens to steder, store egenskaber ikke i databasen: OK')

asyncio.run(main())
