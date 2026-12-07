# Fuzz af kanalernes målelag (fase 7): alle 12 kanaler får vilkårligt affald i alt, de læser (tomme, nan, inf, 1e400, komma-tal, bool- og
# None-egenskaber, manglende entiteter, gamle/fremtidige tider) og en ødelagt hukommelse (sensorens egne egenskaber). Reglerne:
#  1. målekilden, de 14 målinger og styrekanalen giver aldrig en undtagelse
#  2. er der en kilde, er sikkerhedstallene (net, batteri, SOC, faser, spænding) endelige tal
#  3. en tilgængelig måling er et endeligt tal (de 13 talmålinger)
#  4. styrekanalen er kun "klar", når målekilden har en kilde – for kanaler, hvis styrekanal kræver målekildens godkendelse (<kanal>_ok).
#     (Deye-familiens styrekanal ser kun skrivevejens livstegn – som skabelonen; friske data er et eget led i failsafe-kæden.)
# Kør: python tests/test_fuzz_kanal.py
import asyncio, math, random, re
from datetime import datetime, timedelta
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import kanaldata, maalekilde as MK, maalinger as MA, styrekanal as SK
from custom_components.wattlas.strompris import Laeser
from homeassistant.util import dt as dt_util

SIKRE = ('grid_out_total_power', 'battery_output_w_power', 'battery_soc', 'external_ct_w_l1', 'external_ct_w_l2', 'external_ct_w_l3',
         'grid_current_v_l1', 'grid_current_v_l2', 'grid_current_v_l3')
AFFALD = ('', ' ', 'nan', 'NaN', 'inf', '-inf', '1e400', '-1e400', '5,5', ' 7 ', '0x10', 'None', 'true', 'on', 'off', 'unknown', 'unavailable',
          '−5', '١٢', '1_000', '9' * 250, 'Normal', 'OnGrid', 'Grid-connected', 'maximise_self_consumption', 'Enabled', 'Disabled')
TAL = ('0', '-0', '0.0', '5', '-5', '230', '231.5', '52.4', '100', '60', '-3000', '4500', '9999999', '-9999999', '1e-300', '0.001')


def _endeligt(x) -> bool:
    try:
        return not isinstance(x, bool) and math.isfinite(float(x))
    except (TypeError, ValueError, OverflowError):
        return False


async def main():
    hass = await ny_hass()
    rnd = random.Random(1202)
    v = rnd.choice
    ur, nu = dt_util.now, [datetime(2030, 6, 1, 12, 0, tzinfo=dt_util.get_default_time_zone())]
    dt_util.now = lambda tz=None: nu[0]
    n = {k: {'kilde': 0, 'ingen': 0, 'klar': 0} for k in MK.BEREGN}
    for kanal in MK.BEREGN:
        MA._mappe = lambda h, k=kanal: k
        f = REPO / f'tests/tvilling/kanaler_fase7/{kanal}.yaml'
        facit = f.read_text(encoding='utf-8') if f.exists() else ''  # (1.1.3 SPH har aldrig haft YAML: kun dens egne navne)
        navne = set(re.findall(r"\b(?:sensor|binary_sensor|switch|number|select|button|input_boolean|input_number|input_text)\.[a-z0-9_]*[a-z0-9]", facit))
        navne |= set(kanaldata.LAESER[kanal]) | set(SK._kilder(Laeser(hass))) | {MK.DEYE + s for s in kanaldata.MAPPING.values()}
        navne = sorted(navne - {MK.MK, 'binary_sensor.emhass_styrekanal_ok'})
        for runde in range(1500):
            nu[0] += timedelta(seconds=v((10, 10, 30, 70, 600)))
            t = nu[0].timestamp()
            pæn = rnd.random() < .5  # (halvdelen af gangene mest gyldige tal, så kilden også vælges)
            for e in navne:
                if rnd.random() < (.02 if pæn else .15):
                    hass.states.async_remove(e); continue
                x = v(TAL) if pæn and rnd.random() < .9 else v(AFFALD + TAL)
                if pæn and e.endswith(('_status', '_state', 'run_mode', 'tilstand', '_mode')):
                    x = v(('Normal', 'On-grid', 'Grid-connected', 'Normal Mode', 'Normal Running', 'OnGrid', x))
                attr = {}
                if rnd.random() < .5:
                    attr = {a: v((v(TAL), float(v(TAL)), True, False, None, 'x', float('nan'), float('inf'), [], {})) for a in
                            ('GridFeedIn_W', 'Pac_total_W', 'USOC', 'Ubat', 'SystemStatus', 'OperatingMode', 'max')}
                if pæn and e.endswith('sonnen_status') and rnd.random() < .8:  # (Sonnens tal står i egenskaberne)
                    attr = {'GridFeedIn_W': float(v(TAL)), 'Pac_total_W': float(v(TAL)), 'USOC': 55, 'Ubat': 51.2, 'SystemStatus': 'OnGrid', 'OperatingMode': '2'}
                alder = v((1, 5, 30, 85, 95, 600, -5, -3600)) if not pæn else v((1, 5, 30))
                hass.states.async_set(e, x, attr, timestamp=t - alder)
            hass.states.async_set('sensor.wattlas_huawei_husforbrug', v(TAL + AFFALD))
            gl = hass.states.get(MK.MK)
            forrige = dict(gl.attributes) if gl and rnd.random() < .9 else v((None, {}, {'deye_siden': 'x', 'balance_fejl_siden': float('nan'),
                                                                                    'spaerret_til': 1e300, 'fortegn_fejl_siden': '1e400', 'values': 'x'}))
            L = Laeser(hass, forrige, gl.state if gl else None)
            L.start = rnd.random() < .1
            kilde, attr, tilg = MK._beregn(L)  # 1
            assert tilg is True and isinstance(attr, dict), (kanal, runde, kilde)
            vals = attr.get('values')
            assert isinstance(vals, dict) and isinstance(attr.get('raw_reported'), dict), (kanal, runde, kilde, attr)  # (målingerne læser dem)
            if kilde != 'Ingen':
                ikke = {k: vals.get(k) for k in SIKRE if not _endeligt(vals.get(k))}
                assert not ikke, (kanal, runde, kilde, ikke)  # 2
                n[kanal]['kilde'] += 1
            else:
                n[kanal]['ingen'] += 1
            hass.states.async_set(MK.MK, kilde, attr)
            for b in MA.SENSORER:  # 1 + 3
                if b.domaene != 'sensor':
                    continue
                tilstand, _a, ok = b.beregn(Laeser(hass))
                if ok and b.noegle != 'emhass_m_inverter_status':
                    assert _endeligt(tilstand), (kanal, runde, b.noegle, tilstand)
            klar, _a, _ok = SK._beregn(Laeser(hass))  # 1
            assert not klar or kilde != 'Ingen' or SK.KANALER[kanal].kilde_ok is None, (kanal, runde, 'styrekanal klar uden kilde')  # 4
            n[kanal]['klar'] += bool(klar)
        assert n[kanal]['kilde'] > 20 and n[kanal]['ingen'] > 20, (kanal, n[kanal])
    dt_util.now = ur
    await hass.async_stop(force=True)
    print(f'Fuzz af målekilde, målinger og styrekanal for alle 12 kanaler: OK ({n})')


asyncio.run(main())
