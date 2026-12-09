"""Coordinateur de données pour Engie Particuliers."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
import aiohttp

from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EngieApiClient, EngieApiError, EngieAuthError, EngieConnectionError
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


def _select_contract(info_users: Any) -> tuple[str, str, str, str] | None:
    """Choisit (refBP, numeroCC, idPersonne, codePostal) dans getInfoUsers.

    Structure (InfoUserRemote de l'app) :
    {"infosUsers": [{"refBP", "idPersonne", "listeCC": [{"numeroCC",
    "adresse": {"cp"}, "etat", "listeContrat": [{"typeEnergie", ...}]}]}]}
    On privilégie un compte contrat avec un contrat d'électricité.
    """
    if not isinstance(info_users, dict):
        return None
    candidates: list[tuple[int, tuple[str, str, str, str]]] = []
    for bp in info_users.get("infosUsers") or []:
        for cc in bp.get("listeCC") or []:
            if not bp.get("refBP") or not cc.get("numeroCC"):
                continue
            energies = {
                str(c.get("typeEnergie", "")).upper() for c in cc.get("listeContrat") or []
            }
            score = 2 if any(e.startswith("ELEC") for e in energies) else 0
            if cc.get("datefin") in (None, "", "9999-12-31"):
                score += 1
            candidates.append(
                (
                    score,
                    (
                        str(bp["refBP"]),
                        str(cc["numeroCC"]),
                        str(bp.get("idPersonne") or ""),
                        str((cc.get("adresse") or {}).get("cp") or ""),
                    ),
                )
            )
    if not candidates:
        return None
    candidates.sort(key=lambda c: c[0], reverse=True)
    return candidates[0][1]


def _last_month(histo: Any) -> dict[str, Any] | None:
    """Dernier mois réel (non prévisionnel) de historiquesElec."""
    if not isinstance(histo, dict):
        return None
    rows = [r for r in histo.get("historiquesElec") or [] if _as_float(r.get("conso"))]
    if not rows:
        return None
    rows.sort(key=lambda r: str(r.get("dateDebut") or r.get("valeurDate") or ""))
    return rows[-1]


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
        # Session dédiée sans cookie jar : les cookies sont gérés par le client.
        self.client = EngieApiClient(
            async_create_clientsession(hass, cookie_jar=aiohttp.DummyCookieJar()),
            refresh_token=entry.data[CONF_REFRESH_TOKEN],
        )

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            await self.client.refresh()
        except EngieConnectionError as err:
            raise UpdateFailed(f"Engie injoignable: {err}") from err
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
            return await self._fetch()
        except EngieConnectionError as err:
            raise UpdateFailed(f"Engie injoignable: {err}") from err
        except EngieAuthError as err:
            raise UpdateFailed(f"Accès refusé par l'API Engie: {err}") from err

    async def _fetch(self) -> dict[str, Any]:
        try:
            info_users = await self.client.get_info_users()
        except EngieApiError as err:
            raise UpdateFailed(f"getInfoUsers: {err}") from err

        data: dict[str, Any] = {}
        selected = _select_contract(info_users)
        if selected is None:
            _LOGGER.warning("Aucun compte contrat trouvé dans getInfoUsers: %s", str(info_users)[:500])
            return data
        ref_bp, compte_contrat, id_personne, code_postal = selected
        self.client.select_contract(ref_bp, compte_contrat, id_personne)

        # Prix du kWh du contrat (calculateur de conso de l'app)
        if id_personne:
            try:
                eco = await self.client.get_eco_gestes(ref_bp, compte_contrat, id_personne)
                data["prix_kwh"] = _as_float(_deep_find(eco, ("prixKwh",)))
            except EngieApiError as err:
                _LOGGER.debug("ecoGestesDynamiques a échoué: %s", err)

        # Conso électrique mensuelle (sur ~13 mois)
        end = datetime.now()
        start = end - timedelta(days=400)
        try:
            histo = await self.client.get_histo_elec_mois(
                ref_bp,
                compte_contrat,
                code_postal,
                int(start.timestamp() * 1000),
                int(end.timestamp() * 1000),
            )
        except EngieApiError as err:
            _LOGGER.warning("histoElecMois a échoué: %s", err)
            return data

        last = _last_month(histo)
        if last:
            conso = _as_float(last.get("conso"))
            conso_euro = _as_float(last.get("consoEuroTTC"))
            data["mois"] = last.get("dateDebut") or last.get("valeurDate")
            data["conso_elec_dernier_mois"] = conso
            data["cout_elec_dernier_mois"] = _as_float(
                last.get("totalPrixTTC")
            ) or conso_euro
            data["abonnement"] = _as_float(last.get("abonnementTTC"))
            if data.get("prix_kwh") is None and conso and conso_euro:
                data["prix_kwh"] = round(conso_euro / conso, 5)
        else:
            _LOGGER.warning("histoElecMois sans données exploitables: %s", str(histo)[:500])
        return data
