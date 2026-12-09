"""Coordinateur de données pour Engie Particuliers."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EngieApiClient, EngieApiError, EngieAuthError
from .const import CONF_REFRESH_TOKEN, DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)


def _deep_find(obj: Any, keys: tuple[str, ...]) -> Any:
    """Cherche récursivement la première valeur dont la clé (insensible à la
    casse) figure dans `keys`. Les réponses JSON n'ayant pas été observées en
    direct, cette recherche souple évite de coder en dur une structure exacte.
    """
    wanted = {k.lower() for k in keys}
    stack: list[Any] = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                if isinstance(k, str) and k.lower() in wanted and isinstance(
                    v, (int, float, str)
                ):
                    return v
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return None


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(str(value).replace(",", "."))
    except (ValueError, TypeError):
        return None


class EngieCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Récupère et met en forme les données Engie."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=DEFAULT_SCAN_INTERVAL,
        )
        self.entry = entry
        self.client = EngieApiClient(
            async_get_clientsession(hass),
            refresh_token=entry.data[CONF_REFRESH_TOKEN],
        )

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            await self.client.refresh()
        except EngieAuthError as err:
            # refresh_token expiré/révoqué : HA proposera de se reconnecter.
            raise ConfigEntryAuthFailed(f"Authentification Engie expirée: {err}") from err

        # Le refresh_token peut avoir été renouvelé (rotation Okta) : on persiste.
        if self.client.refresh_token and self.client.refresh_token != self.entry.data.get(
            CONF_REFRESH_TOKEN
        ):
            self.hass.config_entries.async_update_entry(
                self.entry,
                data={**self.entry.data, CONF_REFRESH_TOKEN: self.client.refresh_token},
            )

        try:
            info_users = await self.client.get_info_users()
        except EngieApiError as err:
            raise UpdateFailed(f"getInfoUsers: {err}") from err

        ref_bp = _deep_find(info_users, ("refBP", "referenceBP", "idPersonne", "numeroBP"))
        compte_contrat = _deep_find(
            info_users, ("compteContrat", "numeroCompteContrat", "idCompteClient")
        )
        code_postal = _deep_find(info_users, ("codePostal", "cp", "CP")) or ""

        data: dict[str, Any] = {
            "ref_bp": ref_bp,
            "compte_contrat": compte_contrat,
            "code_postal": code_postal,
            "raw": {"info_users": info_users},
        }

        if not ref_bp or not compte_contrat:
            _LOGGER.warning(
                "refBP/compteContrat introuvables dans getInfoUsers ; "
                "vérifier la structure de la réponse (attributs du capteur)."
            )
            return data

        ref_bp = str(ref_bp)
        compte_contrat = str(compte_contrat)

        # Détail contrat : prix / abonnement
        try:
            contrats = await self.client.get_info_contrats(ref_bp, compte_contrat)
            data["raw"]["info_contrats"] = contrats
            data["prix_kwh"] = _as_float(
                _deep_find(contrats, ("prixKwh", "prixUnitaireKwh", "prixKwhTTC"))
            )
            data["prix_kwh_hp"] = _as_float(_deep_find(contrats, ("prixKwhHP",)))
            data["prix_kwh_hc"] = _as_float(_deep_find(contrats, ("prixKwhHC",)))
            data["abonnement"] = _as_float(
                _deep_find(contrats, ("abonnement", "montantAbonnement", "prixAbonnement"))
            )
        except EngieApiError as err:
            _LOGGER.warning("getInfoContrats a échoué: %s", err)

        # Conso électrique mensuelle (sur ~13 mois)
        end = datetime.now()
        start = end - timedelta(days=400)
        try:
            histo = await self.client.get_histo_elec_mois(
                ref_bp,
                compte_contrat,
                str(code_postal),
                int(start.timestamp() * 1000),
                int(end.timestamp() * 1000),
            )
            data["raw"]["histo_elec_mois"] = histo
            data["conso_elec_dernier_mois"] = _as_float(
                _deep_find(histo, ("consommation", "valeur", "conso", "quantite"))
            )
            data["cout_elec_dernier_mois"] = _as_float(
                _deep_find(histo, ("montant", "cout", "coutTTC", "montantTTC"))
            )
            if data.get("prix_kwh") is None:
                data["prix_kwh"] = _as_float(_deep_find(histo, ("prixKwh",)))
        except EngieApiError as err:
            _LOGGER.warning("histoElecMois a échoué: %s", err)

        return data
