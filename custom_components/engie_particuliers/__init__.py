"""Intégration Engie Particuliers (France) pour Home Assistant."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import EngieCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]

type EngieConfigEntry = ConfigEntry[EngieCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: EngieConfigEntry) -> bool:
    """Configure l'intégration à partir d'une entrée de configuration."""
    coordinator = EngieCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EngieConfigEntry) -> bool:
    """Décharge une entrée de configuration."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
