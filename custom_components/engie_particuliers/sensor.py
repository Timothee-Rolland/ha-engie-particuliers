"""Capteurs Engie Particuliers."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import EngieConfigEntry
from .const import DOMAIN, ENERGY_ELEC, ENERGY_GAZ
from .coordinator import EngieCoordinator


@dataclass(frozen=True, kw_only=True)
class EngieSensorDescription(SensorEntityDescription):
    """Décrit un capteur Engie."""

    energy: str
    value_fn: Callable[[dict[str, Any]], Any]


def _descriptions(energy: str, suffix: str, conso_key: str, cout_key: str):
    """Les 4 capteurs d'une énergie (prix, abonnement, conso, coût).

    Les clés de l'électricité gardent leurs noms d'origine (unique_id stables).
    """
    return (
        EngieSensorDescription(
            key=f"prix_kwh{suffix}",
            translation_key=f"prix_kwh{suffix}",
            energy=energy,
            native_unit_of_measurement="EUR/kWh",
            icon="mdi:cash",
            suggested_display_precision=5,
            value_fn=lambda d: d.get(f"{energy}_prix_kwh"),
        ),
        EngieSensorDescription(
            key=f"abonnement{suffix}",
            translation_key=f"abonnement{suffix}",
            energy=energy,
            native_unit_of_measurement="EUR",
            device_class=SensorDeviceClass.MONETARY,
            icon="mdi:calendar-clock",
            suggested_display_precision=2,
            value_fn=lambda d: d.get(f"{energy}_abonnement"),
        ),
        EngieSensorDescription(
            key=conso_key,
            translation_key=conso_key,
            energy=energy,
            native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
            device_class=SensorDeviceClass.ENERGY,
            state_class=SensorStateClass.TOTAL,
            value_fn=lambda d: d.get(f"{energy}_conso"),
        ),
        EngieSensorDescription(
            key=cout_key,
            translation_key=cout_key,
            energy=energy,
            native_unit_of_measurement="EUR",
            device_class=SensorDeviceClass.MONETARY,
            suggested_display_precision=2,
            value_fn=lambda d: d.get(f"{energy}_cout"),
        ),
    )


SENSORS: tuple[EngieSensorDescription, ...] = (
    *_descriptions(ENERGY_ELEC, "", "conso_elec_dernier_mois", "cout_elec_dernier_mois"),
    *_descriptions(ENERGY_GAZ, "_gaz", "conso_gaz_dernier_mois", "cout_gaz_dernier_mois"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EngieConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Met en place les capteurs."""
    coordinator = entry.runtime_data
    async_add_entities(
        EngieSensor(coordinator, entry, description)
        for description in SENSORS
        if description.energy in coordinator.energies
    )


class EngieSensor(CoordinatorEntity[EngieCoordinator], SensorEntity):
    """Capteur générique Engie."""

    entity_description: EngieSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: EngieCoordinator,
        entry: EngieConfigEntry,
        description: EngieSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Engie Particuliers",
            manufacturer="Engie",
            model="Espace Client (API mobile)",
        )

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        # Détail des sources de prix (vérification du prix TTC).
        if self.entity_description.key.startswith("prix_kwh"):
            return self.coordinator.data.get(f"{self.entity_description.energy}_details")
        return None

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.entity_description.value_fn(self.coordinator.data) is not None
        )
