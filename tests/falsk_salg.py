# 1.1.5: falske SolaX-, Sofar-, Solis- og Huawei-invertere til testene af salg fra batteriet (ikke en test). Navnene er integrationernes
# (solax_modbus 2026.11.04, huawei_solar) med et eget prefix. De håndhæver det, der står i integrationernes kode, og det, der er ANTAGET
# (designnoten wattlas-src/port/BATTERISALG_ANDRE_MAERKER.md): SolaX' "Enabled Battery Control" = batteriets effekt (negativ = afladning) i
# autorepeat-varigheden; Sofars Passive Mode klemmer batteriet mellem mindste og største effekt, til timeouten; Solis' "Battery Charge" med
# negativ effekt aflader ned til Dispatch SOC Minimum, til failsafe; Huaweis tvungne afladning i "duration" minutter, højst afladeeffekten.
# Den måler selv sin effekt og kan: sige ok uden at udføre (doev) og læse salgseffekten som EKSPORT i stedet for afladning (som_eksport).
import asyncio
import types
from datetime import datetime, timedelta

from tvillingtest import ny_hass
from homeassistant.util import dt as dt_util

PN = 6000.0      # maks. afladeeffekt (W) – opsætningens og inverterens
KAP_WH = 10000.0
PREFIX = {'solax': 'sx1', 'sofar': 'sf1', 'solis': 'sl1', 'huawei': 'min_huawei', 'huawei_emma': 'min_huawei'}
K = {'solax': 'solax', 'sofar': 'sofar', 'solis': 'solis', 'huawei': 'huawei', 'huawei_emma': 'huawei'}  # (hukommelsens navn)


class Verden:
    """Uret, inverteren og loggen (kald til inverteren: (tjeneste, navn uden prefix, værdi))."""

    def __init__(self, hass, kanal):
        self.hass, self.kanal, self.log = hass, kanal, []
        self.p = PREFIX[kanal]
        self.nu = datetime(2030, 1, 15, 22, 0, 10, tzinfo=dt_util.get_default_time_zone())
        self.f = dict(soc=60.0, hus=500.0, pv=0.0, doev=False, som_eksport=False)
        self.batt = self.net = 0.0  # sandheden: batt + = ladning; net + = køb
        self.ordre = None  # (art, effekt, udløber, soc-bund) – det, inverteren kører på
        self.reg = {}
        self.glem()

    def glem(self):
        k, p = self.kanal, self.p
        if k == 'solax':
            self.reg = {f'select.{p}_remotecontrol_power_control_mode_1': 'Disabled', f'number.{p}_remotecontrol_active_power_mode_1': 0.0,
                        f'number.{p}_remotecontrol_autorepeat_duration_mode_1_9': 0.0, f'number.{p}_export_control_user_limit': 10000.0,
                        f'number.{p}_remotecontrol_duration_mode_1_8': 600.0,  # (din egen: SolaX holder kommandoen 10 min)
                        f'button.{p}_remotecontrol_trigger_mode_1_7': 'unknown'}
        elif k == 'sofar':
            self.reg = {f'select.{p}_energy_storage_mode': 'Self Use', f'number.{p}_passive_maximum_battery_power': 0.0,
                        f'number.{p}_passive_minimum_battery_power': 0.0, f'number.{p}_passive_desired_grid_power': 0.0,
                        f'select.{p}_passive_timeout': 'Disabled', f'select.{p}_passive_timeout_action': 'Force Standby',
                        f'button.{p}_passive_update_battery_charge_discharge': 'unknown', f'button.{p}_passive_update_timeout': 'unknown',
                        f'number.{p}_feedin_maximum_power': 10000.0, f'select.{p}_feedin_limitation_mode': 'Enabled'}
        elif k == 'solis':
            self.reg = {f'select.{p}_dispatch_control_mode': 'Battery Hold', f'number.{p}_dispatch_power': 0.0,
                        f'number.{p}_dispatch_failsafe_interval': 5.0, f'select.{p}_dispatch_grid_charging': 'Allow',
                        f'number.{p}_dispatch_soc_minimum': 0.0, f'number.{p}_dispatch_soc_maximum': 100.0,
                        f'button.{p}_prepare_remote_dispatch': 'unknown', f'button.{p}_apply_remote_dispatch': 'unknown',
                        f'button.{p}_disable_remote_dispatch': 'unknown', f'number.{p}_backflow_power': 9900.0,
                        f'select.{p}_backflow_power_switch': 'On (Meter)'}
        else:
            self.reg = {'switch.min_luna_charge_from_grid': 'off', 'number.min_luna_maximum_discharging_power': PN,
                        'number.min_luna_maximum_charging_power': PN}
        self.ordre = None
        self.vis()

    def S(self, e, x, a=None):
        s = self.hass.states.get(e)
        self.hass.states.async_set(e, str(x), a if a is not None else (dict(s.attributes) if s else {}), timestamp=self.nu.timestamp())

    def st(self, e):
        s = self.hass.states.get(e)
        return s.state if s else 'unknown'

    def vis(self):
        for e, v in self.reg.items():
            if self.hass.states.get(e) is None or self.st(e) != str(v):
                a = {}
                if e.startswith('number.'):
                    a = {'min': -30000, 'max': PN if 'luna' in e else 30000, 'step': 1}
                elif e.startswith('select.'):
                    a = {'options': ['Disabled', 'Enabled Power Control', 'Enabled Battery Control', 'Enabled No Discharge', 'Enabled Feedin Priority', 'Self Use',
                                     'Passive Mode', 'Battery Hold', 'Battery Charge', 'Allow', 'Disallow', '10 Minutes',
                                     'Return to Previous Mode', 'Force Standby', 'Enabled', 'On (Meter)']}
                self.S(e, v, a)

    # ---- fysikken ----
    def salg_w(self):
        """Den afladning, inverteren er beordret (W, > 0), og om ordren er et salg – eller None."""
        o = self.ordre
        if o is None or self.f['doev'] or self.nu.timestamp() > o[2]:
            return None
        return o

    def fysik(self, dt=0.0):
        f = self.f
        pv, hus, soc = f['pv'], f['hus'], f['soc']
        o = self.salg_w()
        if o is None:
            b = max(-3000.0, min(3000.0, pv - hus)) if (pv >= hus or soc > 10) else 0.0  # (selvforbrug)
        elif o[0] == 'aflad':
            d = o[1] + (hus - pv if f['som_eksport'] else 0.0)  # (som eksport: huset kommer oveni)
            if self.kanal.startswith('huawei'):  # (antaget: batteriets højeste afladeeffekt klemmer også den tvungne afladning)
                d = min(d, float(self.reg['number.min_luna_maximum_discharging_power']))
            b = -max(0.0, min(d, PN)) if soc > o[3] else 0.0
        elif o[0] == 'lad':
            b = min(o[1], PN)
        elif o[0] == 'klem':  # (Sofar: batteriet mellem mindste og største)
            b = max(o[1][0], min(o[1][1], pv - hus))
            if b < 0 and f['som_eksport']:
                b = max(-PN, b - (hus - pv))
        elif o[0] == 'solud' and not f.get('ulydig'):  # solen ud: SolaX Feedin Priority (mangler huset strøm, dækker batteriet), Solis Battery Hold
            b = 0.0 if pv >= hus or self.kanal == 'solis' else max(-3000.0, pv - hus)
            if f.get('aflader'):  # (tolker ordren som noget andet)
                b = -3000.0
            if f.get('lukker'):  # (lukker ned for solen i stedet for at sende den ud)
                pv = min(pv, hus)
        else:  # hold: aflader ikke
            b = max(0.0, pv - hus)
        if (soc >= 100 and b > 0) or (soc <= 5 and b < 0):
            b = 0.0
        self.batt = b
        self.net = hus - (pv - b)
        f['soc'] = max(0.0, min(100.0, soc + b * dt / 3600 / KAP_WH * 100))
        p, k = self.p, self.kanal
        soc_navn = {'solax': f'sensor.{p}_battery_capacity', 'sofar': f'sensor.{p}_battery_capacity_total', 'solis': f'sensor.{p}_battery_soc'}
        self.S(soc_navn.get(k, 'sensor.min_luna_state_of_capacity'), round(f['soc'], 1))
        self.S(f'sensor.{p}_pv_power_total', pv); self.S(f'sensor.{p}_house_load', hus); self.S(f'sensor.{p}_pv_total_power', pv)
        self.S('sensor.wattlas_solis_husforbrug', hus); self.S('sensor.min_luna_charge_discharge_power', round(b))
        self.S(f'sensor.{p}_remote_dispatch_function_version', 1)
        # kernens normaliserede målinger (som målekilden giver dem – batterisalget læser dem)
        self.S('sensor.emhass_m_grid_out_total_power', round(self.net)); self.S('sensor.emhass_m_battery_output_w_power', round(-b))
        self.S('sensor.emhass_solproduktion_samlet', pv); self.S('sensor.emhass_m_battery_soc', round(f['soc'], 1))

    def frem(self, s):
        self.nu += timedelta(seconds=s)
        self.fysik(s)

    def saelger(self):
        return self.batt < -100 and self.net < -100

    # ---- udstyrets regler, når der skrives ----
    def skriv(self, e, v):
        """En skrivning til inverteren (solax_modbus' lokale tal/valg, en knap, eller Huawei Solars kontakt/tal)."""
        p, t = self.p, self.nu.timestamp()
        if e.startswith('button.'):
            v = self.nu.isoformat()
        self.reg[e] = v
        r = self.reg
        if e == f'button.{p}_remotecontrol_trigger_mode_1_7':  # SolaX: valget og effekten sendes; autorepeat i varigheden
            valg, w, sek = r[f'select.{p}_remotecontrol_power_control_mode_1'], float(r[f'number.{p}_remotecontrol_active_power_mode_1']), \
                float(r[f'number.{p}_remotecontrol_autorepeat_duration_mode_1_9'])
            if valg == 'Disabled' or sek <= 0:
                self.ordre = None
            elif valg == 'Enabled Battery Control':
                self.ordre = ('aflad', -w, t + sek, 10) if w < 0 else ('lad', w, t + sek, 0)
            elif valg == 'Enabled Power Control':
                self.ordre = ('lad', w, t + sek, 0)
            else:
                self.ordre = ('solud' if valg == 'Enabled Feedin Priority' else 'hold', 0, t + sek, 0)
        elif e == f'button.{p}_passive_update_battery_charge_discharge':  # Sofar: de tre tal sendes (timeouten fornyes)
            lo, hi = float(r[f'number.{p}_passive_minimum_battery_power']), float(r[f'number.{p}_passive_maximum_battery_power'])
            self.sendt = (lo, hi)
            if r[f'select.{p}_energy_storage_mode'] == 'Passive Mode':
                self.ordre = ('klem', (lo, hi), t + 600, 0)
        elif e == f'select.{p}_energy_storage_mode':
            self.ordre = ('klem', getattr(self, 'sendt', (0.0, 0.0)), t + 600, 0) if v == 'Passive Mode' else None
        elif e == f'button.{p}_apply_remote_dispatch':  # Solis: tallene sendes (failsafe 5 min)
            valg, w, bund = r[f'select.{p}_dispatch_control_mode'], float(r[f'number.{p}_dispatch_power']), float(r[f'number.{p}_dispatch_soc_minimum'])
            til = t + 60 * float(r[f'number.{p}_dispatch_failsafe_interval'])
            self.ordre = (('aflad', -w, til, bund) if w < 0 else ('lad', w, til, 0)) if valg == 'Battery Charge' else ('solud', 0, til, 0)
        elif e == f'button.{p}_disable_remote_dispatch':
            self.ordre = None
        self.vis(); self.fysik()

    def huawei(self, tj, data):
        t = self.nu.timestamp()
        if tj == 'forcible_discharge':
            self.ordre = ('aflad', float(data['power']), t + 60 * data['duration'], 5)  # (afladeeffekten klemmer løbende – fysik())
        elif tj == 'forcible_charge':
            self.ordre = ('lad', float(data['power']), t + 60 * data['duration'], 0)
        elif tj == 'stop_forcible_charge':
            self.ordre = None
        self.fysik()


async def ny(kanal, **f):
    """En Home Assistant med kanalens hukommelse (integrationens entiteter som tilstande), den falske inverter og kanalens styring (løberen)."""
    hass = await ny_hass()
    V = Verden(hass, kanal)
    V.f.update(f)
    dt_util.now = lambda tz=None: V.nu
    from custom_components.wattlas import indstilling, kanalstyring as KS
    from custom_components.wattlas.hjaelpere import KANAL_HJAELPERE
    indstilling.kanal_mappe = lambda h: kanal
    KS.async_track_time_change = lambda *a, **k: (lambda: None)
    KS.Solis.PAUSE = 0
    hass.data['wattlas_opsaetning'] = {'kanal': kanal, 'prefix': V.p}
    for h in KANAL_HJAELPERE[kanal]:
        V.S(h.entity_id, {'switch': 'off', 'number': str(float(h.standard if h.standard is not None else h.min)), 'text': '',
                          'select': h.valg[0] if h.valg else ''}.get(h.domaene, '2030-01-15'), {'options': list(h.valg)} if h.domaene == 'select' else None)
    for e, x in (('switch.emhass_styring_aktiv', 'on'), ('switch.emhass_har_overtaget', 'off'), ('switch.wattlas_skygge', 'off'),
                 ('number.wattlas_maks_ladeeffekt_w', PN), ('number.wattlas_maks_afladeeffekt_w', PN), ('number.wattlas_fase_graense_a', 25)):
        V.S(e, x)
    if kanal.startswith('huawei'):  # Huawei Solars tjenester tager batteriets enhed (device_id)
        from homeassistant import config_entries
        from homeassistant.helpers import device_registry as dr, entity_registry as er
        ce = config_entries.ConfigEntry(version=1, minor_version=1, domain='falsk_huawei', title='x', data={}, options={}, source='user',
                                        unique_id='x', discovery_keys={}, subentries_data=None)
        await hass.config_entries.async_add(ce)
        dev = dr.async_get(hass).async_get_or_create(config_entry_id=ce.entry_id, identifiers={('falsk', 'luna')})
        er.async_get(hass).async_get_or_create('sensor', 'falsk', 'soc', device_id=dev.id, suggested_object_id='min_luna_state_of_capacity')
        V.enhed = dev.id

        async def huawei(call):
            V.log.append((call.service, 'huawei_solar', dict(call.data)))
            if call.service == 'stop_forcible_charge' and V.f.get('stop_fejler'):
                from homeassistant.exceptions import HomeAssistantError
                raise HomeAssistantError('Modbus svarer ikke')
            assert call.data['device_id'] == V.enhed, call.data
            if not V.f['doev']:
                V.huawei(call.service, call.data)
        for tj in ('forcible_charge', 'forcible_discharge', 'stop_forcible_charge', 'set_maximum_feed_grid_power'):
            hass.services.async_register('huawei_solar', tj, huawei)

    async def inverter(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        v = call.data.get('value', call.data.get('option'))
        if call.domain == 'switch':
            v = 'on' if call.service == 'turn_on' else 'off'
        if e.split('.', 1)[1].startswith('wattlas_') or e.startswith('switch.emhass_') or e.startswith('number.emhass_'):
            V.log.append(('w', e.split('.', 1)[1], v))
            V.S(e, str(float(v)) if call.domain == 'number' else str(v))
            m = e.split('.', 1)[1]
            if m.startswith('wattlas_program_'):  # (mellemleddet: programmet er kanalens hukommelse – som KanalTal)
                i, x = m.removeprefix('wattlas_program_').split('_', 1)
                V.S(f'number.wattlas_{K[kanal]}_p{i}_{x}', float(v))
            return
        V.log.append((call.service, e.split('.', 1)[1], v))
        if e not in V.reg:
            raise ValueError(f'ukendt entitet {e}')
        V.skriv(e, float(v) if call.domain == 'number' else v)
    for dom, tj in (('number', 'set_value'), ('select', 'select_option'), ('switch', 'turn_on'), ('switch', 'turn_off'), ('button', 'press'),
                    ('text', 'set_value')):
        hass.services.async_register(dom, tj, inverter)
    ns = hass.data['wattlas_noedstop'] = types.SimpleNamespace(doed=False, plan={}, runde=lambda: None)

    async def gem(plan):  # (stubbens gem)
        ns.plan = plan
        V.log.append(('gem', None, None))
    ns.gem = gem
    V.fysik()
    KS.opret(hass)
    await hass.async_block_till_done()
    return hass, V


def program(V, soc=None, power=None, net=None):
    """Kanalens programmer (alle seks ens, så testene ikke afhænger af klokken)."""
    k = K[V.kanal]
    for i in range(1, 7):
        if soc is not None:
            V.S(f'number.wattlas_{k}_p{i}_soc', float(soc))
        if power is not None:
            V.S(f'number.wattlas_{k}_p{i}_power', float(power))
        if net is not None:
            V.S(f'switch.wattlas_{k}_p{i}', 'on' if net else 'off')


async def koer(hass, V, s=0):
    """En kørsel af kanalens styring (som minuttets), så tiden frem."""
    from custom_components.wattlas import kanalstyring as KS
    for navn, *_ in KS.kanal(hass).automationer():
        hass.data['wattlas_kanalstyring'][navn]()
    await hass.async_block_till_done()
    if s:
        V.frem(s)
