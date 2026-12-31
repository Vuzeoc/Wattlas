# 1.1.3: falske Growatt-invertere til testene (ikke en test): SPH (enfaset GEN3, tidsvinduer) og GEN4 (VPP) bag solax_modbus' navne.
# De håndhæver udstyrets regler, som de står i solax_modbus' kode (2026.11.04) og Growatts protokol (tredjeparts dokumentation) – og det, der er
# ANTAGET (designnoten wattlas-src/port/KANAL_GROWATT_SPH.md): Battery First aflader ikke; Grid First aflader med raten til stop-SOC'en og sender
# ud; et vindue gælder kun, mens inverterens EGET ur er mellem start og slut; negativ VPP Power aflader, VPP Time tæller ned.
# Den måler selv sin effekt og kan: vende fortegn (vend), svare langsomt (svartid), miste hukommelsen (glem()), sige ok uden at udføre (doev),
# gå forkert (ur_s). 1.1.11 GEN4-kanalen: gen3=True = trefaset GEN3 med VPP (solax_modbus' GEN3-navne, intet "VPP AC Charge Max Power 2"), pn =
# mærkeeffekten, nul_w = det, en GEN4 aflader ved VPP Power 0 % (1.1.17: 370–430 W hos en ejer af en MOD 10KTL3-XH), hvil_kw = det loft, 1 % kræver for at
# holde batteriet stille (0,2 kW målt af en anden ejer, MOD 8KTL3-XH + APX), streng=True = fjernstyringen starter først, når VPP Time skrives, MENS VPP Remote Control står på Enabled (den forsigtige antagelse).
import asyncio
import types
from datetime import datetime, timedelta

from tvillingtest import ny_hass
from homeassistant import config_entries
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

PN = 6000.0      # mærkeeffekt (W) – 100 % i raterne og VPP Power (antaget = din maks. effekt i testene)
KAP_WH = 10000.0
SPH_P, GW_P = 'sph5k', 'mod10k'


class Verden:
    """Uret, inverteren og loggen (kald til inverteren: (tjeneste, navn uden prefix, værdi))."""

    def __init__(self, hass, kanal, **f):
        self.hass, self.kanal, self.log = hass, kanal, []
        self.p = SPH_P if kanal == 'growatt_sph' else GW_P
        self.nu = datetime(2030, 1, 15, 22, 0, 10, tzinfo=dt_util.get_default_time_zone())
        self.f = dict(soc=60.0, hus=500.0, pv=0.0, doev=False, vend=False, svartid=0.0, ur_s=0, frys=False, gen3=False, streng=False, pn=PN, nul_w=400.0, hvil_kw=0.2)
        self.f.update(f)
        self.reg = {}
        self.batt = self.net = self.ud = 0.0  # sandheden: batt + = ladning; net + = køb; ud = inverterens AC (+ = ud af inverteren)
        self.vpp_til = 0.0
        self.glem()

    def glem(self):
        """Fabriksværdier – også det, en inverter, der har mistet hukommelsen, viser."""
        if self.kanal == 'growatt_sph':
            self.reg = {'battery_first_time_1': 'Disabled', 'grid_first_time_1': 'Disabled', 'battery_first_charge_from_grid': 'Disabled',
                        'battery_first_charge_rate': 100.0, 'battery_first_maximum_soc': 100.0, 'grid_first_discharge_rate': 100.0,
                        'grid_first_battery_minimum_soc': 10.0, 'limit_grid_export': 'Meter 1', 'grid_export_limit': 100.0,
                        **{f'{m}_first_time_{i}': 'Disabled' for m in ('battery', 'grid') for i in range(2, 7)},
                        **{f'{m}_first_time_1_{x}': '00:00:00' for m in ('battery', 'grid') for x in ('begin', 'end')}}
        else:
            self.reg = {'vpp_status': 'Enabled', 'vpp_remote_control': 'Disabled', 'vpp_allow_ac_charging': 'Disabled', 'vpp_power': 0.0,
                        'vpp_time': 0.0, 'vpp_ac_charge_max_power_2': 0.0, 'limit_grid_export': 'Meter 1', 'grid_export_limit': 100.0}
            if self.f['gen3']:
                del self.reg['vpp_ac_charge_max_power_2']
        self.vis()

    def S(self, e, x, a=None):
        s = self.hass.states.get(e)
        self.hass.states.async_set(e, str(x), a if a is not None else (dict(s.attributes) if s else {}), timestamp=self.nu.timestamp())

    def st(self, e):
        s = self.hass.states.get(e)
        return s.state if s else 'unknown'

    def ur(self):
        return self.nu + timedelta(seconds=self.f['ur_s'])

    def vis(self):
        """Registrene som solax_modbus' entiteter (kun det, der er ændret – ellers flytter last_changed sig)."""
        for k, v in self.reg.items():
            dom = 'time' if k.endswith(('_begin', '_end')) else 'number' if isinstance(v, float) else 'select'
            e = f'{dom}.{self.p}_{k}'
            if self.st(e) != (str(v)):
                self.S(e, v, {'min': -100, 'max': 100, 'step': 1} if dom == 'number' else
                       {'options': ['Disabled', 'Enabled'] if 'time' in k or 'grid' in k or 'charge_from' in k or 'vpp' in k else ['Disabled', 'Meter 1']}
                       if dom == 'select' else {})

    # ---- fysikken ----
    def _i(self, hhmmss):
        h, m = (int(x) for x in hhmmss.split(':')[:2])
        return h * 60 + m

    def tilstand(self):
        """Hvad inverteren gør efter sine egne regler: grid/battery/load (SPH) eller vpp/selv (GEN4)."""
        if self.f['doev']:
            return 'load' if self.kanal == 'growatt_sph' else 'selv'
        if self.kanal != 'growatt_sph':
            return 'vpp' if (self.reg['vpp_remote_control'] == 'Enabled' and self.reg['vpp_status'] == 'Enabled'
                             and self.nu.timestamp() < self.vpp_til) else 'selv'
        u = self.ur()
        n = u.hour * 60 + u.minute
        for m in ('grid', 'battery'):  # (Grid First vinder – rækkefølgen er antaget; Wattlas slår aldrig begge til)
            if self.reg[f'{m}_first_time_1'] == 'Enabled' and self._i(self.reg[f'{m}_first_time_1_begin']) <= n <= self._i(self.reg[f'{m}_first_time_1_end']):
                return m
        return 'load'

    def fysik(self, dt=0.0):
        f = self.f
        if f['frys']:
            return
        t = self.tilstand()
        pv, hus, soc = f['pv'], f['hus'], f['soc']
        if t == 'grid':  # Grid First: batteriet aflader med raten, til stop-SOC'en (antaget), solen og batteriet sender ud
            b = -self.reg['grid_first_discharge_rate'] / 100 * PN if soc > self.reg['grid_first_battery_minimum_soc'] else 0.0
        elif t == 'battery':  # Battery First: lader med solen (og nettet, hvis AC charge) op til raten og maks. SOC – aflader aldrig (antaget)
            loft = self.reg['battery_first_charge_rate'] / 100 * PN if soc < self.reg['battery_first_maximum_soc'] else 0.0
            b = min(loft, max(0.0, pv - hus) + (loft if self.reg['battery_first_charge_from_grid'] == 'Enabled' else 0.0))
        elif t == 'vpp':  # VPP Power i % af PN: + lader (AC charge kun med Allow), − aflader (protokollen, ikke målt)
            b = self.reg['vpp_power'] / 100 * f['pn']
            if b > 0 and self.reg['vpp_allow_ac_charging'] != 'Enabled':
                b = min(b, max(0.0, pv - hus))
            hviler = 0 <= self.reg['vpp_power'] < 5
            loft = self.reg.get('vpp_ac_charge_max_power_2', 0) or (self.loft_sand if f.get('loft_nul') else 0)
            if hviler and not f['gen3']:  # (målt af ejere: 0 % aflader og sælger; 1 % holder kun med lov til at lade fra nettet og loft nok)
                if self.reg['vpp_power'] == 0:
                    b = -f['nul_w']
                elif self.reg['vpp_allow_ac_charging'] == 'Enabled' and loft >= f['hvil_kw']:
                    b = min(185.0, max(10.0, pv - hus))
                    if loft > 1:  # (uden et lavt loft lader den fra nettet: bess-manager#887)
                        b = max(b, 330.0)
                else:
                    b = -80.0
            if b < 0 and soc <= 10:
                b = 0.0
            if hviler and f.get('ulydig'):  # (solen lader alligevel)
                b = max(0.0, pv - hus)
            if hviler and f.get('aflader'):  # (tolker ordren som noget andet)
                b = -3000.0
            if hviler and f.get('lukker'):  # (lukker ned for solen i stedet for at sende den ud)
                pv = min(pv, hus)
        else:  # selvforbrug
            b = max(-3000.0, min(3000.0, pv - hus)) if (pv >= hus or soc > 10) else 0.0
        if soc >= 100 and b > 0:
            b = 0.0
        self.batt = b
        self.ud = pv - b
        self.net = hus - self.ud
        f['soc'] = max(0.0, min(100.0, soc + b * dt / 3600 / KAP_WH * 100))
        imp, exp = max(0.0, self.net), max(0.0, -self.net)
        if f['vend']:
            imp, exp = exp, imp
        p = self.p
        if self.kanal == 'growatt_sph':
            maal = {'ac_power_to_user_total': imp, 'ac_power_to_grid_total': exp, 'total_house_load': hus, 'output_power': self.ud,
                    'grid_voltage': 230, 'machine_status': 'Normal Mode', 'rtc': self.ur().replace(tzinfo=None).isoformat(sep=' ', timespec='seconds')}
        else:
            maal = {'total_import_power': imp, 'total_export_power': exp, 'total_load_power': hus, 'machine_status': 'Normal',
                    **{f'grid_voltage_l{i}': 230 for i in (1, 2, 3)}}
            if f['gen3']:
                maal |= {'machine_status': 'PV Bat Online' if pv else 'Bat Online', 'ac_power_to_user_total': maal.pop('total_import_power'),
                         'ac_power_to_grid_total': maal.pop('total_export_power'), 'total_house_load': maal.pop('total_load_power')}
        maal |= {'battery_charge_power': max(0.0, b), 'battery_discharge_power': max(0.0, -b), 'battery_soc': round(f['soc'], 1), 'pv_power_total': pv,
                 'inverter_temperature': 30, 'battery_temperature': 20}
        for k, v in maal.items():
            self.S(f'sensor.{p}_{k}', round(v) if isinstance(v, float) else v)
        # kernens normaliserede målinger (som målekilden giver dem – batterisalget læser dem)
        self.S('sensor.emhass_m_grid_out_total_power', round(imp - exp)); self.S('sensor.emhass_m_battery_output_w_power', round(-b))
        self.S('sensor.emhass_solproduktion_samlet', pv); self.S('sensor.emhass_m_battery_soc', round(f['soc'], 1))

    loft_sand = 0.0

    def frem(self, s):
        self.nu += timedelta(seconds=s)
        if s and self.f.get('loft_nul') and 'vpp_ac_charge_max_power_2' in self.reg:  # 1.1.18: loftet læses tilbage som 0 (målt hos en ejer af en MOD 10KTL3-XH)
            self.loft_sand = self.reg['vpp_ac_charge_max_power_2'] or self.loft_sand  # (at det virker alligevel, er antaget)
            self.reg['vpp_ac_charge_max_power_2'] = 0.0; self.vis()
        self.fysik(s)


async def gen3_register(hass, uden=(), med=()):
    """solax_modbus' registreringer for en trefaset GEN3 (Wattlas kender den på dem). Før tilstandene – ellers får de "_2"."""
    ce = config_entries.ConfigEntry(version=1, minor_version=1, domain='solax_modbus', title='Growatt', data={}, options={}, source='user',
                                    unique_id='gw', discovery_keys={}, subentries_data=None)
    await hass.config_entries.async_add(ce)
    reg = er.async_get(hass)
    for k in ('battery_soc', 'total_house_load', 'ac_power_to_user_total', 'ac_power_to_grid_total', *med):
        if k not in uden:
            reg.async_get_or_create('sensor', 'solax_modbus', f'Growatt_{k}', config_entry=ce, suggested_object_id=f'{GW_P}_{k}')
    return ce


async def ny(kanal, **f):
    """En Home Assistant med kanalens hukommelse (integrationens entiteter som tilstande), den falske inverter og kanalens styring (løberen)."""
    hass = await ny_hass()
    if f.get('gen3'):
        await gen3_register(hass)
    V = Verden(hass, kanal, **f)
    dt_util.now = lambda tz=None: V.nu
    from custom_components.wattlas import indstilling, kanalstyring as KS
    from custom_components.wattlas.hjaelpere import KANAL_HJAELPERE
    indstilling.kanal_mappe = lambda h: kanal
    KS.async_track_time_change = lambda *a, **k: (lambda: None)
    hass.data['wattlas_opsaetning'] = {'kanal': kanal, 'prefix': V.p}
    for h in KANAL_HJAELPERE[kanal]:
        V.S(h.entity_id, {'switch': 'off', 'number': str(float(h.standard if h.standard is not None else h.min)), 'text': '',
                          'select': h.valg[0] if h.valg else ''}.get(h.domaene, '2030-01-15'), {'options': list(h.valg)} if h.domaene == 'select' else None)
    # (overtaget fra: testen sætter inverterens og dine værdier først og slår den så til – ellers overtager kanalen ved start)
    for e, x in (('switch.emhass_styring_aktiv', 'on'), ('switch.emhass_har_overtaget', 'off'), ('switch.wattlas_skygge', 'off'),
                 ('number.wattlas_maks_ladeeffekt_w', PN), ('number.wattlas_maks_afladeeffekt_w', PN), ('number.wattlas_fase_graense_a', 25)):
        V.S(e, x)

    async def inverter(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        v = call.data.get('value', call.data.get('option', call.data.get('time', call.data.get('date'))))
        if call.domain == 'switch':
            v = 'on' if call.service == 'turn_on' else 'off'
        if not e.split('.', 1)[1].startswith(f'{V.p}_'):  # (Wattlas' egne: hukommelsen, mellemleddene og kernens – logget som 'w')
            V.log.append(('w', e.split('.', 1)[1], v))
            if e in V.f.get('doev_tal', ()):
                return
            V.S(e, str(float(v)) if call.domain == 'number' else str(v))
            m = e.split('.', 1)[1]
            if m.startswith('wattlas_program_'):  # (mellemleddet: programmet er kanalens hukommelse – som KanalTal)
                i, x = m.removeprefix('wattlas_program_').split('_', 1)
                V.S(f'number.wattlas_{"sph" if kanal == "growatt_sph" else "growatt"}_p{i}_{x}', float(v))
            return
        navn = e.split('.', 1)[1].removeprefix(f'{V.p}_')
        V.log.append((call.service, navn, v))
        await asyncio.sleep(V.f['svartid'])
        if navn in V.f.get('fejler', ()):  # (… og dette melder fejl)
            raise HomeAssistantError(f'{navn} afvist')
        if navn in V.f.get('afvis', ()):  # (dette register tager ikke imod – solax_modbus melder ingen fejl)
            return
        if navn not in V.reg:
            raise ValueError(f'ukendt entitet {e}')
        V.reg[navn] = float(v) if call.domain == 'number' else str(v)
        if navn == 'vpp_remote_control' and v != 'Enabled' and V.f['streng']:
            V.vpp_til = 0.0
        if navn == 'vpp_time' and not (V.f['streng'] and V.reg['vpp_remote_control'] != 'Enabled'):
            V.vpp_til = V.nu.timestamp() + 60 * float(v) if float(v) > 0 else float('inf')
        V.vis(); V.fysik()
    for dom, tj in (('number', 'set_value'), ('select', 'select_option'), ('time', 'set_value'), ('switch', 'turn_on'), ('switch', 'turn_off'),
                    ('date', 'set_value'), ('text', 'set_value')):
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


def program(V, soc=None, power=None, net=None, alle=True):
    """Kanalens programmer (alle seks ens, så testene ikke afhænger af klokken)."""
    k = 'sph' if V.kanal == 'growatt_sph' else 'growatt'
    for i in range(1, 7):
        if soc is not None:
            V.S(f'number.wattlas_{k}_p{i}_soc', float(soc))
        if power is not None:
            V.S(f'number.wattlas_{k}_p{i}_power', float(power))
        if net is not None:
            V.S(f'switch.wattlas_{k}_p{i}', 'on' if net else 'off')


async def koer(hass, V, s=0):
    """En kørsel af kanalens styring (som minuttets), så tiden frem."""
    k = 'sph' if V.kanal == 'growatt_sph' else 'growatt'
    hass.data['wattlas_kanalstyring'][f'wattlas_{k}_styring']()
    await hass.async_block_till_done()
    if s:
        V.frem(s)
