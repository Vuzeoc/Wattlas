# Fase 8: stubben (__init__.py) overlever, når resten (kerne.py) ikke kan indlæses eller sættes op – Home Assistant beholder integrationen,
# og nødstoppet kan give inverteren tilbage. Når kernen virker, sendes alt videre uændret.
import asyncio, pathlib, sys, types
REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'tests'))
from tvillingtest import ny_hass  # noqa: E402
import custom_components.wattlas as STUB  # noqa: E402


def kerne(**svar):
    kald = []

    async def setup(hass, config):
        kald.append('setup'); return svar.get('setup', True)

    async def setup_entry(hass, entry):
        kald.append('setup_entry')
        if svar.get('entry') == 'fejl':
            raise RuntimeError('prøve')
        return svar.get('entry', True)

    async def unload(hass, entry):
        kald.append('unload'); return True

    async def remove(hass, entry):
        kald.append('remove')
    return types.SimpleNamespace(async_setup=setup, async_setup_entry=setup_entry, async_unload_entry=unload, async_remove_entry=remove), kald


async def main():
    hass = await ny_hass()
    entry = types.SimpleNamespace(data={})
    ur = STUB._indlaes_kerne
    try:
        # kernen virker: alt sendes videre
        k, kald = kerne()
        STUB._indlaes_kerne = lambda: k
        hass.data.pop(STUB._KERNE, None)
        assert await STUB.async_setup(hass, {}) and await STUB.async_setup_entry(hass, entry)
        assert await STUB.async_unload_entry(hass, entry)
        await STUB.async_remove_entry(hass, entry)
        assert kald == ['setup', 'setup_entry', 'unload', 'remove'], kald
        # kernen kan ikke indlæses (importfejl efter en opdatering): stubben bliver stående, intet sendes videre
        def boom():
            raise ImportError('prøve: integrationen kan ikke indlæses')
        STUB._indlaes_kerne = boom
        hass.data.pop(STUB._KERNE, None)
        assert await STUB.async_setup(hass, {}) is True and await STUB.async_setup_entry(hass, entry) is True
        assert await STUB.async_unload_entry(hass, entry) is True and STUB._KERNE not in hass.data
        await STUB.async_remove_entry(hass, entry)
        # kernens opsætning svarer nej, eller opsætningen af posten fejler/svarer nej: stubben bliver stående
        for svar, forventet in (({'setup': False}, ['setup']), ({'entry': 'fejl'}, ['setup', 'setup_entry']), ({'entry': False}, ['setup', 'setup_entry'])):
            k, kald = kerne(**svar)
            STUB._indlaes_kerne = lambda k=k: k
            hass.data.pop(STUB._KERNE, None)
            assert await STUB.async_setup(hass, {}) is True and await STUB.async_setup_entry(hass, entry) is True, svar
            assert kald == forventet, (svar, kald)
        # stubben importerer intet fra resten af integrationen (fejler den, er der intet nødstop)
        kilde = (REPO / 'custom_components/wattlas/__init__.py').read_text(encoding='utf-8')
        assert 'from .' not in kilde and 'import custom_components' not in kilde
    finally:
        STUB._indlaes_kerne = ur
    await hass.async_stop(force=True)
    print('Stubben overlever en kerne, der ikke kan indlæses eller sættes op, og sender ellers alt videre: OK')


asyncio.run(main())
