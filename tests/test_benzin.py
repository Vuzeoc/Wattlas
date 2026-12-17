# Benzinprisen til en plug-in-hybrid: hentning, afvisning, til/fra og at den gamle pris bliver stående – uden netværk (svaret efterlignes).
# Kør: python tests/test_benzin.py   (kræver: pip install homeassistant)
import asyncio, json, types
from datetime import timedelta

import aiohttp
import indstillinger
from test_flow import ny_hass

PRIS = 'number.wattlas_lader_benzinpris'
HYBRID = {'bil_el': 25.0, 'bil_benzin': 7.0}


def svar(p95=13.39, n=690, **k):
    return {'items': [{'prices': [{'product_name': 'Svovlfri Diesel', 'price': 12.1}, {'product_name': 'Blyfri 95', 'price': p95, **k}]} for _ in range(n)]}


class Svar:
    """Efterligner aiohttp: status og indhold, eller en fejl. Husker kaldene."""

    def __init__(self, data=None, status=200, fejl=None, under=None):
        self.data, self.status, self.fejl, self.under, self.kald = data, status, fejl, under, []

    def get(self, *a, **k):
        self.kald.append((a, k))
        return self

    async def __aenter__(self):
        if self.fejl:
            raise self.fejl
        return self

    async def __aexit__(self, *a):
        return False

    def raise_for_status(self):
        if self.status >= 400:
            raise aiohttp.ClientResponseError(None, (), status=self.status)

    async def json(self, content_type=None):
        if self.under:
            self.under()
        return json.loads(self.data) if isinstance(self.data, str) else self.data


async def main():
    hass, _ = await ny_hass('')
    await indstillinger.opret(hass)
    await hass.async_block_till_done()
    from custom_components.wattlas import benzin as B
    entry = types.SimpleNamespace(entry_id='x', data={'lader': dict(HYBRID)})
    hass.config_entries.async_get_entry = lambda i: entry if i == 'x' else None

    def net(**k):
        s = Svar(**k)
        B.async_get_clientsession = lambda _h: s
        return s

    def pris():
        return float(hass.states.get(PRIS).state)

    s = net(data=svar())
    assert B.status(hass, entry.data['lader']) == 'gammel', 'ikke hentet endnu'
    await B.opdater(hass, entry)
    assert pris() == 13.39 and B.status(hass, entry.data['lader']) == 'ok', hass.states.get(PRIS)
    assert s.kald[0][0] == (B.URL,) and set(s.kald[0][1]) == {'timeout'} and B.URL.startswith('https://'), ('intet om huset eller bilen sendes', s.kald)
    # én dyr station ændrer ikke prisen
    d = svar(); d['items'][0]['prices'][1]['price'] = 15.0; net(data=d); await B.opdater(hass, entry)
    assert pris() == 13.39
    # fejl og skæve svar: den seneste pris bliver stående
    for k in ({'status': 429}, {'status': 500}, {'fejl': aiohttp.ClientError()}, {'fejl': TimeoutError()}, {'data': '<html>'}, {'data': []}, {'data': None}, {'data': {}},
              {'data': {'items': None}}, {'data': {'items': [None]}}, {'data': svar(n=49)}, {'data': svar(0)}, {'data': svar(1339)}, {'data': svar(None)}, {'data': svar('x')}, {'data': svar(float('nan'))}):
        net(**k); await B.opdater(hass, entry)
        assert pris() == 13.39 and await B.hent(hass) is None, k
    net(data=svar(13.79)); await B.opdater(hass, entry)
    assert pris() == 13.79, 'den nye pris'
    # ældre end et døgn: kortet siger det
    hass.data[B.HENTET] -= timedelta(hours=25)
    assert B.status(hass, entry.data['lader']) == 'gammel'
    # slået fra, eller ikke en hybrid: intet kald, og brugerens egen pris røres ikke
    for lader in ({**HYBRID, 'bil_benzin_auto': False}, {}, None):
        entry.data = {'lader': lader}; s = net(data=svar(14.5)); await B.opdater(hass, entry)
        assert not s.kald and pris() == 13.79 and B.status(hass, lader or {}) is None, lader
    # … også når det sker, mens der hentes
    entry.data = {'lader': dict(HYBRID)}
    net(data=svar(14.5), under=lambda: entry.data['lader'].update(bil_benzin_auto=False)); await B.opdater(hass, entry)
    assert pris() == 13.79, 'slået fra undervejs'
    entry.data = {'lader': dict(HYBRID)}
    net(data=svar(14.5), under=lambda: setattr(hass.config_entries, 'async_get_entry', lambda i: None)); await B.opdater(hass, entry)
    assert pris() == 13.79, 'Wattlas fjernet undervejs'
    await hass.async_stop(force=True)
    print('Benzinprisen: hentes, skæve svar afvises, kan slås fra: OK')


asyncio.run(main())
