# Fælles for testene: Wattlas' indstillinger (number/switch/text/time) oprettes som i en rigtig HA (integrationens async_setup).
# De står ikke længere i pakkernes YAML (omskrivningen fase 1). Brug: await opret(hass) efter async_load_base_functionality.
import pathlib, shutil, sys

REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO))


async def opret(hass):
    cc = pathlib.Path(hass.config.config_dir) / 'custom_components'
    if not (cc / 'wattlas').exists():
        shutil.copytree(REPO / 'custom_components', cc, dirs_exist_ok=True)
    hass.config.components.add('repairs')  # integrationens afhængighed (kræver http, som testene ikke har)
    from custom_components.wattlas import indstilling
    await indstilling.opret(hass, {})
    await hass.async_block_till_done()
