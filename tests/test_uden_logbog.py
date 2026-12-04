# Audit 4/12 B8: en Home Assistant uden logbogen (ingen default_config) – driftsbeskeden når alligevel frem (meddelelse og telefon).
# Kør: python tests/test_uden_logbog.py
import asyncio
from tvillingtest import ny_hass
from custom_components.wattlas import tjenester as TJ


async def main():
    hass = await ny_hass()
    kald = []

    async def falsk(call):
        kald.append(f"{call.domain}.{call.service}")
    for d, t in (("text", "set_value"), ("persistent_notification", "create"), ("wattlas", "besked")):
        hass.services.async_register(d, t, falsk)
    hass.states.async_set("switch.emhass_ui_push", "on")
    assert not hass.services.has_service("logbook", "log")
    await TJ.send_besked(hass, "Kontrollér: EMHASS mangler friske målinger", "Målekontrollen afviser data …", "emhass_ui_datafejl")
    assert "persistent_notification.create" in kald and "wattlas.besked" in kald, kald
    hass.services.async_register("logbook", "log", falsk)
    await TJ.send_besked(hass, "Normal igen", "…", "emhass_ui_datafejl")
    assert "logbook.log" in kald, ('med logbogen skrives der stadig i den', kald)
    print("Uden logbogen: driftsbeskeden når frem (meddelelse og telefon); med logbogen skrives den dér også: OK")
    await hass.async_stop(force=True)

asyncio.run(main())
