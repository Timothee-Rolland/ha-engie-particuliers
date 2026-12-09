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
from .const import DOMAIN
from .coordinator import EngieCoordinator


@dataclass(frozen=True, kw_only=True)
class EngieSensorDescription(SensorEntityDescription):
    """Décrit un capteur Engie."""

    value_fn: Callable[[dict[str, Any]], Any]


SENSORS: tuple[EngieSensorDescription, ...] = (
    EngieSensorDescription(
        key="prix_kwh",
        translation_key="prix_kwh",
        native_unit_of_measurement="€/kWh",
        icon="mdi:cash",
        suggested_display_precision=5,
        value_fn=lambda d: d.get("prix_kwh"),
    ),
    EngieSensorDescription(
        key="prix_kwh_hp",
        translation_key="prix_kwh_hp",
        native_unit_of_measurement="€/kWh",
        icon="mdi:cash",
        suggested_display_precision=5,
        value_fn=lambda d: d.get("prix_kwh_hp"),
    ),
    EngieSensorDescription(
        key="prix_kwh_hc",
        translation_key="prix_kwh_hc",
        native_unit_of_measurement="€/kWh",
        icon="mdi:cash",
        suggested_display_precision=5,
        value_fn=lambda d: d.get("prix_kwh_hc"),
    ),
    EngieSensorDescription(
        key="abonnement",
        translation_key="abonnement",
        native_unit_of_measurement="€",
        icon="mdi:calendar-clock",
        suggested_display_precision=2,
        value_fn=lambda d: d.get("abonnement"),
    ),
    EngieSensorDescription(
        key="conso_elec_dernier_mois",
        translation_key="conso_elec_dernier_mois",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: d.get("conso_elec_dernier_mois"),
    ),
    EngieSensorDescription(
        key="cout_elec_dernier_mois",
        translation_key="cout_elec_dernier_mois",
        native_unit_of_measurement="€",
        icon="mdi:cash",
        suggested_display_precision=2,
        value_fn=lambda d: d.get("cout_elec_dernier_mois"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EngieConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Met en place les capteurs."""
    coordinator = entry.runtime_data
    async_add_entities(
        EngieSensor(coordinator, entry, description) for description in SENSORS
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
    def available(self) -> bool:
        return (
            super().available
            and self.entity_description.value_fn(self.coordinator.data) is not None
        )
