"""Set up the local hot-water circulation controller."""

from homeassistant.const import Platform

from .coordinator import CirculationCoordinator

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.SELECT, Platform.BUTTON]


async def async_setup(hass, config):
    from .frontend import async_setup_card

    await async_setup_card(hass)
    return True


async def async_setup_entry(hass, entry):
    coordinator = CirculationCoordinator(hass, entry)
    await coordinator.async_initialize()
    entry.runtime_data = coordinator
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        coordinator.unsubscribe()
        raise
    return True


async def async_unload_entry(hass, entry):
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    coordinator = entry.runtime_data
    await coordinator.async_shutdown()
    return True
