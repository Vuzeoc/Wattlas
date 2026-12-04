# Omskrivningen fase 7: SonnenBatterie's målinger og kommandoer i Python (sonnen.py, stubbens sonnen_kald) = REST-sensorerne og rest_command i
# kanalens YAML (tests/tvilling/kanaler_skriv/sonnen_maalinger.yaml og sonnen.yaml). Kør: python tests/test_sonnen_py.py
#  1) hver måling = REST-sensorens value_template og json_attributes på tilfældige svar (også manglende felter, tekst, -99 °C, ingen måler)
#  2) læsningen: grupperne læses med deres takt, et svar skrives (også uændret: meldetiden følger), intet svar = utilgængelig
#  3) kommandoerne mod en lille lokal server: metode, sti, Auth-Token, form-data – og en fejl (500, intet svar) rejses
import asyncio, json, random, sys
from datetime import timedelta
import yaml
from aiohttp import web
from tvillingtest import REPO, ny_hass
import custom_components.wattlas as STUB
from custom_components.wattlas import sonnen as SN
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.template import Template


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)


def norm_yaml(s):
    """REST-sensorens tilstand fra skabelonens tekst: "unavailable" = utilgængelig, tom = ukendt, ellers tal eller tekst."""
    s = str(s).strip()
    if s == 'unavailable':
        return ('utilgængelig',)
    if s in ('', 'None'):
        return (None,)
    try:
        return (float(s),)
    except ValueError:
        return (s,)


def norm_py(m):
    if not m._attr_available:
        return ('utilgængelig',)
    v = m._attr_native_value
    if isinstance(v, (int, float)):
        return (float(v),)
    return (None,) if v in (None, '') else norm_yaml(v)  # (tilstanden er tekst i HA: "12.5" er det samme som 12.5)


async def maalinger(runder):
    d = yaml.load((REPO / 'tests/tvilling/kanaler_skriv/sonnen_maalinger.yaml').read_text(encoding='utf-8'), L_)
    yaml_ = {s['unique_id']: (r['resource'].split('__SONNEN_HOST__')[1], s) for r in d['rest'] for s in r['sensor']}
    py = {m[0]: (sti, m) for sti, _s, maal in SN.MAALINGER for m in maal}
    assert {u.removeprefix('min_sonnen_') for u in yaml_} == set(py), set(yaml_) ^ set(py)
    assert {s: x for s, x, _m in SN.MAALINGER} == {r['resource'].split('__SONNEN_HOST__')[1]: r['scan_interval'] for r in d['rest']}, 'takten'
    hass = await ny_hass()
    rnd = random.Random(5)
    v = lambda *x: rnd.choice(x)  # noqa: E731
    tal = lambda: v(1500, -2400, 0, 12.5, '12.5', 'x', None, -99, -51, 25.5)  # noqa: E731
    n = 0
    for _ in range(runder):
        svar = {'/api/v2/status': {k: tal() for k in ('Production_W', 'Consumption_W', 'Pac_total_W', 'GridFeedIn_W', 'USOC', 'Uac', 'Ubat',
                                                      'OperatingMode', 'SystemStatus', 'Ekstra') if rnd.random() < .85},
                '/api/v2/powermeter': v([], [{'direction': 'production', 'w_l1': 1}],
                                        [{'direction': v('production', 'consumption'), **{f'{x}_l{i}{"_n" if x == "v" else ""}': tal() for x in ('w', 'v') for i in (1, 2, 3)}}
                                         for _ in range(v(1, 2))]),
                '/api/v2/battery': {'maximumcelltemperature': tal()} if rnd.random() < .9 else {},
                '/api/v2/inverter': {'tmax': tal()} if rnd.random() < .9 else {},
                '/api/v2/configurations': {k: tal() for k in ('IC_InverterMaxPower_w', 'EM_OperatingMode', 'EM_USOC', 'EM_ToU_Schedule') if rnd.random() < .85}}
        for uid, (sti, s) in yaml_.items():
            data = svar[sti]
            try:
                y = norm_yaml(Template(s['value_template'], hass).async_render({'value_json': data, 'value': json.dumps(data)}, parse_result=False))
            except Exception:  # noqa: BLE001 (skabelonen fejler: REST-sensoren bliver utilgængelig)
                y = ('fejl',)
            m = SN.SonnenMaaling(*py[uid.removeprefix('min_sonnen_')][1])
            m.opdater(data)
            if y == ('fejl',) and isinstance(norm_py(m)[0], float):
                continue  # (bevidst forskel: en temperatur som tekst, fx "12.5", sammenlignet med -50 – skabelonen fejler, Python læser tallet)
            y = ('utilgængelig',) if y == ('fejl',) else y
            assert norm_py(m) == y, (uid, data, norm_py(m), y)
            if y != ('utilgængelig',):
                assert m._attr_extra_state_attributes == {k: data[k] for k in s.get('json_attributes', []) if k in data}, (uid, data)
            n += 1
    # (navn, enhed og klasse som REST-sensoren; prefixet er fast)
    for uid, (sti, s) in yaml_.items():
        m = SN.SonnenMaaling(*py[uid.removeprefix('min_sonnen_')][1])
        assert (m.entity_id, m._attr_unique_id, m._attr_name, m._attr_native_unit_of_measurement, m._attr_device_class) == (
            f'sensor.{uid}', uid, s['name'], s.get('unit_of_measurement'), s.get('device_class')), uid
    await hass.async_stop(force=True)
    print(f'Sonnens målinger = REST-sensorerne ({n} sammenligninger): OK')


async def laesning():
    hass = await ny_hass()
    from custom_components.wattlas import indstilling
    indstilling.kanal_mappe = lambda h: 'sonnen'
    svar = {'/api/v2/status': {'Consumption_W': 600, 'Ubat': 52.0}}
    kaldt = []

    async def hent(h, sti):
        kaldt.append(sti)
        return svar.get(sti)
    SN.hent = hent
    from homeassistant.helpers.entity_platform import EntityPlatform
    import logging
    plat = EntityPlatform(hass=hass, logger=logging.getLogger('t'), domain='sensor', platform_name='wattlas', platform=None,
                          scan_interval=timedelta(seconds=30), entity_namespace=None)
    await plat.async_add_entities(SN.sensorer(hass))
    await hass.async_block_till_done()
    assert sorted(kaldt) == sorted(s for s, _x, _m in SN.MAALINGER), kaldt  # hver adresse én gang ved start
    s = hass.states.get('sensor.min_sonnen_status')
    assert s.state == '600.0' and s.attributes['Ubat'] == 52.0, s
    assert hass.states.get('sensor.min_sonnen_konfiguration').state == 'unavailable'  # (intet svar)
    foer = s.last_reported
    await asyncio.sleep(0.01)
    grp = next(m for m in plat.entities.values() if m._laes and m._laes[0] == '/api/v2/status')
    data = await hent(hass, '/api/v2/status')
    for x in grp._laes[2]:
        x.opdater(data)
    assert hass.states.get('sensor.min_sonnen_status').last_reported > foer, 'uændret svar: meldetiden følger læsningen (forbindelsen)'
    kf = next(m for m in plat.entities.values() if m.entity_id == 'sensor.min_sonnen_konfiguration')  # audit 4/12 A6: ét tabt svar tåles
    kf.opdater({'IC_InverterMaxPower_w': 4600}); kf.opdater(None)
    assert hass.states.get('sensor.min_sonnen_konfiguration').state == '4600', 'ét tabt svar: tallet bliver'
    kf.opdater(None)
    assert hass.states.get('sensor.min_sonnen_konfiguration').state == 'unavailable', 'to i træk: utilgængelig'
    await hass.async_stop(force=True)
    print('Sonnens læsning (takt, svar, intet svar, meldetid): OK')


async def kommandoer():
    modtaget, status = [], [200]

    async def h(req):
        modtaget.append((req.method, req.path, req.headers.get('Auth-Token'), await req.text()))
        return web.Response(status=status[0])
    app = web.Application()
    app.router.add_route('*', '/{sti:.*}', h)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '127.0.0.1', 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    hass = await ny_hass()
    import types, aiohttp
    from homeassistant.helpers import aiohttp_client
    session = aiohttp.ClientSession()
    aiohttp_client.async_get_clientsession = lambda h, verify_ssl=True: session  # (testens HA har ingen netværks-integration)
    hass.config_entries.async_entries = lambda d=None: [types.SimpleNamespace(data={'kanal': 'sonnen', 'sonnen': {'host': f'http://127.0.0.1:{port}', 'token': 'hemmelig-x'}})]
    await STUB.sonnen_kald(hass, 'PUT', '/api/v2/configurations', 'EM_OperatingMode=2')
    await STUB.sonnen_kald(hass, 'POST', '/api/v2/setpoint/charge/2080')
    assert modtaget == [('PUT', '/api/v2/configurations', 'hemmelig-x', 'EM_OperatingMode=2'), ('POST', '/api/v2/setpoint/charge/2080', 'hemmelig-x', '')], modtaget
    # fjernelse: HA har slettet opsætningen, før async_remove_entry kører – adresse og token fra kopien (Fable-review 3/12 fund 2/4)
    gl, d = hass.config_entries.async_entries, hass.config_entries.async_entries()[0].data
    hass.config_entries.async_entries = lambda d=None: []
    hass.data[STUB.OPSAETNING] = d
    assert SN._forbindelse(hass) == d['sonnen'], 'Sonnens læsning (status, driftstilstand) under fjernelsen'
    await STUB.sonnen_kald(hass, 'POST', '/api/v2/setpoint/charge/0')
    assert modtaget[-1][:2] == ('POST', '/api/v2/setpoint/charge/0'), modtaget
    del hass.data[STUB.OPSAETNING]
    hass.config_entries.async_entries = gl
    status[0] = 500
    try:
        await STUB.sonnen_kald(hass, 'POST', '/api/v2/setpoint/charge/0'); raise SystemExit('500 skal rejses')
    except HomeAssistantError:
        pass
    await runner.cleanup()
    try:  # intet svar
        await STUB.sonnen_kald(hass, 'POST', '/api/v2/setpoint/charge/0'); raise SystemExit('intet svar skal rejses')
    except HomeAssistantError:
        pass
    hass.config_entries.async_entries = lambda d=None: []
    try:
        await STUB.sonnen_kald(hass, 'POST', '/x'); raise SystemExit('uden opsætning skal rejses')
    except HomeAssistantError:
        pass
    await session.close()
    await hass.async_stop(force=True)
    print('Sonnens kommandoer (metode, sti, token, form-data, fejl): OK')


async def main():
    await maalinger(int(sys.argv[1]) if len(sys.argv) > 1 else 400)
    await laesning()
    await kommandoer()


asyncio.run(main())
