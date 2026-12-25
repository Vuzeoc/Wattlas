# 1.1.16: Growatt kender ikke faserne og melder den værste fase (hele huset på én fase, inverteren ligeligt på tre). En elbil, som laderen selv
# har målt på tre faser, regnes nu ligeligt på tre i stedet for på én. Set hos en bruger: en bil på 10,7 kW gav et skøn på ca. 12 kW pr. fase,
# så batteriet ikke kunne lade fra nettet samtidig (25 A). Alt, der ikke er sikkert (gammel melding, én fase, manglende/hængende tal), = som før.
# Kør: python tests/test_bil_trefaset.py
import asyncio
from datetime import timedelta

from falsk_growatt import ny
from custom_components.wattlas import maalekilde as MK
from custom_components.wattlas.strompris import Laeser

HUS, BIL = 12000.0, 10700.0  # husets forbrug med bilen (Growatts total_load_power), nettet = huset (batteriet står stille)


def fase(hass, V):
    L = Laeser(hass)
    L.nu = lambda: V.nu
    _, a, _ = MK.growatt(L)
    v = a['values']
    assert v['external_ct_w_l1'] == v['external_ct_w_l2'] == v['external_ct_w_l3'], v
    return v['external_ct_w_l1']


async def main():
    hass, V = await ny('growatt', hus=HUS, soc=10.0)  # (batteriet tomt: står stille, nettet = huset)
    V.fysik()
    foer = round((2 * HUS + HUS) / 3)

    def lader(faser=3, alder=10, effekt=BIL, bil=BIL, inde=True):
        V.S('sensor.wattlas_lader', 'klar', {'faser_maalt': faser, 'effekt_w': effekt, 'inde': inde, 'tid': (V.nu - timedelta(seconds=alder)).isoformat()})
        V.S('sensor.wattlas_elbil_effekt', bil)

    assert fase(hass, V) == foer == 12000, 'uden lader: som før'
    lader()
    assert fase(hass, V) == round((3 * HUS - 2 * BIL) / 3) == 4867, fase(hass, V)
    for navn, kw, ventet in (('én fase', dict(faser=1), foer), ('ingen fasemåling', dict(faser=''), foer), ('melding 121 s gammel', dict(alder=121), foer),
                             ('melding fra fremtiden', dict(alder=-5), foer), ('bilens måling mangler', dict(bil='unknown'), foer),
                             ('laderens effekt mangler', dict(effekt=''), foer), ('laderen melder mindre', dict(effekt=2000), round((3 * HUS - 4000) / 3)),
                             ('bilens måling mindre', dict(bil=3000), round((3 * HUS - 6000) / 3)), ('over husets forbrug', dict(bil=20000, effekt=20000), round(HUS / 3)),
                             ('negativ', dict(bil=-5000), foer), ('uden for husets måling', dict(inde=False), foer), ('ukendt om inde', dict(inde=None), foer),
                             ('120 s gammel', dict(alder=120), 4867)):
        lader(**kw)
        assert fase(hass, V) == ventet, (navn, fase(hass, V), ventet)
    # (Fable-review #2) bilen holder op, men laderen melder først om et minut: dens tal hænger, mens husets forbrug allerede er faldet.
    # Faldet er bilen – ellers regnes en del af huset ligeligt på tre faser, og den værste fase undervurderes
    lader(bil=BIL); fase(hass, V)
    V.f['hus'] = HUS - BIL; V.fysik()
    assert fase(hass, V) == round(2 * (HUS - BIL) / 3 + (HUS - BIL) / 3) == 1300, ('bilen holdt op, laderens tal hænger', fase(hass, V))
    V.f['hus'] = HUS - 4000; V.fysik()
    # (Fable-audit #2) meldingen kommer igen hvert minut med laderens sidste tal – et par watt anderledes, men fra før bilen holdt op: faldet gælder stadig
    lader(effekt=BIL + 3); assert fase(hass, V) == round(2 * (HUS - 4000) / 3 + (HUS - 4000) / 3 - 2 * (HUS - 4000 - 4000) / 3), ('gammelt tal meldt igen efter faldet', fase(hass, V))
    lader(bil=BIL - 4000, effekt=BIL - 4000)  # laderen melder igen (et nyt tal): faldet tæller stadig fra toppen før (til den sikre side)
    lader(bil=BIL - 4000, effekt=BIL - 4001)  # og efter endnu en melding gælder fradraget helt
    assert fase(hass, V) == round((3 * (HUS - 4000) - 2 * (BIL - 4001)) / 3), ('to meldinger efter faldet', fase(hass, V))
    # toppen følger husets forbrug op, mens laderens tal står stille (bilen kommer op i strøm), og et delvist fald trækkes fra
    V.f['hus'] = HUS - 3000; V.fysik(); lader(effekt=BIL - 1); fase(hass, V)
    V.f['hus'] = HUS; V.fysik(); fase(hass, V)
    V.f['hus'] = HUS - 4000; V.fysik()
    assert fase(hass, V) == round((3 * (HUS - 4000) - 2 * (HUS - 4000 - 4000)) / 3), ('delvist fald fra toppen', fase(hass, V))
    lader(effekt=BIL - 2)  # laderens gamle tal meldt igen efter faldet: toppen fra før meldingen gælder stadig
    assert fase(hass, V) == round((3 * (HUS - 4000) - 2 * (HUS - 4000 - 4000)) / 3), ('gammelt tal igen efter et delvist fald', fase(hass, V))
    V.f['hus'] = HUS; V.fysik(); lader()
    V.S('sensor.wattlas_lader', 'klar', {'faser_maalt': 3, 'effekt_w': BIL, 'inde': True, 'tid': V.nu.replace(tzinfo=None).isoformat()})
    assert fase(hass, V) == foer, 'tid uden tidszone'
    hass.states.async_remove('sensor.wattlas_lader')
    assert fase(hass, V) == foer, 'laderen findes ikke'
    await hass.async_stop(force=True)
    print('Growatt: en bil målt på tre faser regnes ligeligt på tre, alt usikkert som før: OK')


if __name__ == '__main__':
    asyncio.run(main())
