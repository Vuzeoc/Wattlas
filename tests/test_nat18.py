# Natten 17.–18/12: bilen i ét stræk (lader_logik), bilen kun fra elnettet mens batteriet stadig dækker huset (reguler), og bilen som én blok i planen
import asyncio
from tvillingtest import ny_hass
from custom_components.wattlas import bestilling as BE, lader_logik as LL, reguler as RG
from custom_components.wattlas import OPSAETNING
from custom_components.wattlas.strompris import Laeser
from homeassistant.util import dt as dt_util


def logik():
    i = LL.Ind(nu=0, tilstand="klar", tilsluttet=True, maks_a=16, plads_a=30)
    assert LL._oensket(i) == 0, "Auto uden plan og nød: venter"
    i.i_gang = True
    assert LL._oensket(i) == 16, "i gang: fuld strøm uden plan og nød (ny plan, nød-grænsen eller fristen stopper den ikke)"
    i.faerdig = True
    assert LL._oensket(i) == 0, "målet nået: stop"
    i.faerdig, i.tilsluttet = False, False
    assert LL._oensket(i) == 0, "stikket ud: stop"
    i.tilsluttet, i.tilstand = True, "stop"
    assert LL._oensket(i) == 0, "Stop vinder"
    print("Bilen i ét stræk (lader_logik): OK")


async def reguler():
    hass = await ny_hass()
    nu = dt_util.now().replace(hour=4, minute=10, second=5, microsecond=0)
    ur, dt_util.now = dt_util.now, lambda tz=None: nu
    t = nu.timestamp()
    slot = (t // 1800) * 1800

    def S(e, x, a=None):
        hass.states.async_set(e, str(x), a or {}, timestamp=t - 5)

    def tilstand(p_batt, p_net, hold, last, bil, soc=60, maal=20, kanal="deye", forrige=None):
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        hass.data[OPSAETNING] = {"kanal": kanal}  # (Fable-review 1.1.13 #3: kun kanaler med programmets effekt som afladeloft)
        if forrige != "behold":  # forrige runde: batteriet dækkede huset (True) eller ej (False/None = frisk start)
            hass.data[RG.HUS_INDE] = bool(forrige)
        S("sensor.emhass_gemt_plan", dt_util.utc_from_timestamp(t - 60).isoformat(), {"schema": 1, "rows": [[slot, p_batt, p_net, maal]]})
        for e, x in (("binary_sensor.wattlas_konfigureret", "on"), ("input_boolean.emhass_har_overtaget", "on"), ("switch.emhass_styring_aktiv", "on"),
                     ("switch.wattlas_skygge", "off"), ("binary_sensor.emhass_ui_data_frisk", "on"), ("binary_sensor.emhass_styrekanal_ok", "on"),
                     ("binary_sensor.wattlas_pv_maaling_ok", "on"), ("number.wattlas_maks_ladeeffekt_w", 10000), ("number.wattlas_maks_afladeeffekt_w", 10000),
                     ("number.wattlas_maks_eksport_w", 10000), ("number.wattlas_maks_netimport_w", 17000), ("sensor.emhass_m_battery_soc", soc),
                     ("switch.emhass_fuld_opladning", "off"), ("number.wattlas_batteri_kwh", 30), ("number.wattlas_maks_netladeeffekt_w", 10000),
                     ("binary_sensor.wattlas_tilsidesaettelse_aktiv", "off"), ("number.wattlas_reserve", 15), ("number.wattlas_maks_soc", 100),
                     ("sensor.emhass_m_load_w_totalpower", last), ("sensor.wattlas_elbil_effekt", bil), ("number.wattlas_import_graense_w", 17000),
                     ("number.wattlas_fase_graense_a", 25), ("sensor.emhass_ui_afladegraense_w", 9000), ("binary_sensor.wattlas_elbil_hold", "on" if hold else "off"),
                     ("sensor.emhass_m_battery_output_w_power", 0), ("sensor.emhass_solproduktion_samlet", 0), ("sensor.emhass_m_battery_voltage", 52),
                     ("number.wattlas_maks_ladestroem_a", 100), ("sensor.wattlas_maks_ladestroem", 100), ("sensor.emhass_m_grid_out_total_power", last),
                     ("number.wattlas_maks_netladestroem_a", 100), ("sensor.wattlas_aktiv_regel", "ingen"), ("switch.wattlas_netladning", "off"),
                     ("number.wattlas_netladestroem", 0)):
            S(e, x)
        S("input_datetime.emhass_plan_tid", dt_util.utc_from_timestamp(t - 60).isoformat())
        for i in (1, 2, 3):
            S(f"sensor.emhass_m_grid_current_v_l{i}", 230); S(f"sensor.emhass_m_external_ct_w_l{i}", last / 3 if isinstance(last, (int, float)) else 1500)
        return RG.beslut(Laeser(hass))

    try:
        # planen bruger batteriet til huset (2,5 kW), og bilen lader 3,6 kW: batteriet dækker huset (1,9 kW → 1500 W i hele 500 W), bilen købes
        v = tilstand(2500, 0, True, 1900 + 3600, 3600)
        assert v["p_batt"] == 1500 and v["elbil_hus_w"] == 1500, v
        # programmet: effekten (Deyes afladningsloft) = husets del, ikke afladegrænsen; målet (SOC-bunden) er planens, ikke hævet
        from custom_components.wattlas import batterisalg as BS, indstilling as IS, kontrol as KO
        skrevet, orden, gamle = {}, [], (KO.kald, IS.saet, BS.styr)

        async def kald(hass_, navn, **k):
            if navn == "emhass_skriv_tal":
                skrevet[k["entitet"]] = k["vaerdi"]
                orden.append(k["entitet"].rsplit("_", 1)[1])

        async def saet(*a, **k):
            return None

        async def styr(*a, **k):
            return False
        KO.kald, IS.saet, BS.styr = kald, saet, styr
        try:
            await RG.koer(hass, v)
            per = v["periode"]
            PW = f"number.wattlas_program_{per}_power"
            assert skrevet[PW] == 1500 and skrevet[f"number.wattlas_program_{per}_soc"] == 20 and orden == ["power", "soc"], (skrevet, orden, "effekten før SOC-bunden")
            # ned straks, op først ved 1000 W mere (færre skrivninger til Deye)
            for nu_w, hus, ventet in ((1500, 2400, 1500), (1500, 3000, 3000), (1500, 1200, 1000), (9000, 2400, 2000), (0, 2400, 2000)):
                v = tilstand(5000, 0, True, hus + 3600, 3600)
                S(PW, nu_w)
                await RG.koer(hass, v)
                assert skrevet[PW] == ventet, (nu_w, hus, skrevet[PW])
        finally:
            KO.kald, IS.saet, BS.styr = gamle
        v = tilstand(1000, 0, True, 1900 + 3600, 3600)
        assert v["p_batt"] == 1000, ("højst planens afladning", v)
        # som før: uden hold, uden kendt bil- eller husmåling, et hus under 500 W, en plan, der lader fra nettet
        assert tilstand(2500, 0, False, 5500, 3600)["p_batt"] == 2500
        for last, bil in ((5500, "unknown"), ("x", 3600), (3900, 3600)):
            v = tilstand(2500, 0, True, last, bil)
            assert v["p_batt"] == 0 and v["elbil_hus_w"] is None, (last, bil, v)
        v = tilstand(300, 0, True, 5500, 3600)
        assert v["p_batt"] == 0 and v["elbil_hus_w"] is None, ("under 500 W: aldrig 0 W i programmet (Deye lukker for solen) – som før", v)
        v = tilstand(2500, 3600, True, 5500, 3600)
        assert v["p_batt"] == 1500 and v["elbil_hus_w"] == 1500, ("Auto: planen køber bilen fra nettet og bruger batteriet til huset – det gælder stadig", v)
        v = tilstand(-5000, 6000, True, 5500, 3600, maal=80)
        assert v["p_batt"] == -5000 and v["elbil_hus_w"] is None, ("netladningen fortsætter", v)
        # (#3) Growatt, SolaX, Sofar, Solis, SPF, SunMate: programmets effekt er ikke et afladeloft – som før (batteriet holdes helt)
        for k in ("growatt", "growatt_sph", "solax", "sofar", "solis", "spf", "sunmate", "sonnen"):
            v = tilstand(2500, 0, True, 1900 + 3600, 3600, kanal=k)
            assert v["p_batt"] == 0 and v["elbil_hus_w"] is None and v["maal"] >= 60, (k, v)
        for k in ("deye_parallel", "deye_esphome", "huawei", "huawei_emma"):
            v = tilstand(2500, 0, True, 1900 + 3600, 3600, kanal=k)
            assert v["p_batt"] == 1500 and v["elbil_hus_w"] == 1500, (k, v)
        # (#5) hysterese: ind ved 1000 W, ud under 500 W – huset ved ca. 500–999 W skifter ikke frem og tilbage
        v = tilstand(2500, 0, True, 700 + 3600, 3600, forrige=False)
        assert v["p_batt"] == 0 and v["elbil_hus_w"] is None, ("holdt i forrige runde: 500 W er ikke nok til at gå ind", v)
        S("number.emhass_plan_batteri_w", 2500)  # (Fable-audit #3) en ny plan skriver planens batteri – det er ikke "forrige runde i grenen"
        v = tilstand(2500, 0, True, 700 + 3600, 3600, forrige="behold")
        assert v["p_batt"] == 0 and v["elbil_hus_w"] is None, ("en ny plan nulstiller ikke hysteresen", v)
        v = tilstand(2500, 0, True, 1000 + 3600, 3600, forrige="behold")
        assert v["p_batt"] == 1000 and v["elbil_hus_w"] == 1000, v
        v = tilstand(2500, 0, True, 700 + 3600, 3600, forrige="behold")
        assert v["p_batt"] == 500 and v["elbil_hus_w"] == 500, ("i grenen i forrige runde: bliver ned til 500 W", v)
        v = tilstand(2500, 0, True, 450 + 3600, 3600, forrige="behold")
        assert v["p_batt"] == 0 and v["elbil_hus_w"] is None, ("under 500 W: ud", v)
        v = tilstand(2500, 0, True, 700 + 3600, 3600, forrige="behold")
        assert v["p_batt"] == 0 and v["elbil_hus_w"] is None, ("ude igen: kræver 1000 W", v)
        # (Fable-audit 1.1.15 #10) kun uden tilsidesættelse/regel, der selv bestemmer batteriet: en lad-regel holder batteriet som før
        tilstand(2500, 0, True, 1900 + 3600, 3600)
        S("sensor.wattlas_aktiv_regel", "lad", {"soc": 50})  # (lad-regel over sit mål: planens batteri, men ikke husets del)
        v = RG.beslut(Laeser(hass))
        assert v["ts"] == "lad" and v["elbil_hus_w"] is None and v["p_batt"] <= 0, ("regel lad: ikke husets del", v)
        # (Fable-review 1.1.15 #4a) stopper reguleringen ved sine første betingelser, bliver flaget ikke hængende (beskeden bruger det)
        tilstand(2500, 0, True, 1900 + 3600, 3600)
        assert hass.data[RG.HUS_INDE] is True
        S("switch.emhass_styring_aktiv", "off")
        assert RG.beslut(Laeser(hass)) is None and not hass.data.get(RG.HUS_INDE), hass.data.get(RG.HUS_INDE)
        print("Bilen kun fra elnettet, batteriet dækker stadig huset (reguler): OK")
        # planen: bilen i ét stræk, og lader den allerede, fra nu af
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        S("select.wattlas_lader_tilstand", "klar")
        prog, hus, basis = {"intervaller": 48, "pv": [0.0] * 48, "koeb": [2.0] * 48, "salg": [0.5] * 48}, {"ok": True, "liste": [500.0]}, {"maximum_power_from_grid": 17000}
        for i_gang, ef in ((False, None), (True, 0)):
            S("sensor.wattlas_lader", "lader", {"tilsluttet": True, "rest_kwh": 7.3, "p_maks_w": 3600, "klar": "12:00", "i_gang": i_gang})
            fb = BE.fb_ekstra(Laeser(hass), None, prog, hus, basis)
            assert fb["set_deferrable_load_single_constant"] == [True] and fb["operating_hours_of_each_deferrable_load"] == [2.5], fb
            if ef is not None:
                assert fb["start_timesteps_of_each_deferrable_load"] == [0] and fb["end_timesteps_of_each_deferrable_load"] == [5], ("i gang: fra nu", fb)
            else:
                assert fb["end_timesteps_of_each_deferrable_load"][0] > 5, fb
        # plug-in-hybrid: dens billige halve timer bestemmer, også når den lader
        S("sensor.wattlas_lader", "lader", {"tilsluttet": True, "rest_kwh": 7.3, "p_maks_w": 3600, "klar": "12:00", "i_gang": True, "maks_kr": 1.0})
        prog["koeb"] = [2.0] * 4 + [0.5] * 44
        fb = BE.fb_ekstra(Laeser(hass), None, prog, hus, basis)
        assert fb["start_timesteps_of_each_deferrable_load"][0] >= 4, ("hybrid: ikke fra nu i dyre timer", fb)
        assert fb["set_deferrable_load_single_constant"] == [True], ("de billige halve timer i ét stykke: én blok", fb)
        prog["koeb"] = [0.5] * 48  # (Fable-audit #5) hybrid, der lader, og de billige halve timer hænger sammen fra nu: fra nu, i ét stræk
        fb = BE.fb_ekstra(Laeser(hass), None, prog, hus, basis)
        assert fb["start_timesteps_of_each_deferrable_load"] == [0] and fb["end_timesteps_of_each_deferrable_load"] == [5], fb
        prog["koeb"] = [0.5] * 2 + [2.0] * 4 + [0.5] * 42  # (#7) billige timer i to stykker: ingen tvungen blok hen over de dyre
        fb = BE.fb_ekstra(Laeser(hass), None, prog, hus, basis)
        assert fb["set_deferrable_load_single_constant"] == [False], fb
        # (Fable-audit 1.1.13 #11) under skønnet er bilens egen rest 0, men planen får resten af skønnet (plan_kwh). Uden plan_kwh: rest_kwh som før
        prog["koeb"] = [2.0] * 48
        S("sensor.wattlas_lader", "lader", {"tilsluttet": True, "rest_kwh": 0, "plan_kwh": 1.8, "p_maks_w": 3600, "klar": "12:00", "i_gang": True})
        fb = BE.fb_ekstra(Laeser(hass), None, prog, hus, basis)
        assert fb["operating_hours_of_each_deferrable_load"] == [0.5] and fb["start_timesteps_of_each_deferrable_load"] == [0], ("skønnet: 1,8 kWh ved 3,6 kW = en halv time fra nu", fb)
        S("sensor.wattlas_lader", "lader", {"tilsluttet": True, "rest_kwh": 0, "p_maks_w": 3600, "klar": "12:00", "i_gang": True})
        assert BE.fb_ekstra(Laeser(hass), None, prog, hus, basis) == {}, "uden plan_kwh: rest_kwh som før"
        print("Bilen som én blok i planen, fra nu når den lader: OK")
    finally:
        dt_util.now = ur


if __name__ == "__main__":
    logik()
    asyncio.run(reguler())
