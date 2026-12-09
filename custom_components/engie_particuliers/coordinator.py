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
from .const import (
    CONF_ENERGIES,
    CONF_REFRESH_TOKEN,
    DEFAULT_ENERGIES,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    ENERGY_ELEC,
    ENERGY_GAZ,
)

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


def _select_contract(info_users: Any, energy: str) -> tuple[str, str, str, str] | None:
    """Choisit (refBP, numeroCC, idPersonne, codePostal) pour une énergie.

    Structure (InfoUserRemote de l'app) :
    {"infosUsers": [{"refBP", "idPersonne", "listeCC": [{"numeroCC",
    "adresse": {"cp"}, "datefin", "listeContrat": [{"typeEnergie": "ELEC"|"GAZ"}]}]}]}
    Renvoie None si aucun compte contrat ne porte un contrat de cette énergie.
    """
    if not isinstance(info_users, dict):
        return None
    wanted = "ELEC" if energy == ENERGY_ELEC else "GAZ"
    candidates: list[tuple[int, tuple[str, str, str, str]]] = []
    for bp in info_users.get("infosUsers") or []:
        for cc in bp.get("listeCC") or []:
            if not bp.get("refBP") or not cc.get("numeroCC"):
                continue
            energies = {
                str(c.get("typeEnergie", "")).upper() for c in cc.get("listeContrat") or []
            }
            if not any(e.startswith(wanted) for e in energies):
                continue
            score = 1 if cc.get("datefin") in (None, "", "9999-12-31") else 0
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


def _rows_desc(histo: Any, key: str) -> list[dict[str, Any]]:
    """Lignes mensuelles avec conso, de la plus récente à la plus ancienne."""
    if not isinstance(histo, dict):
        return []
    rows = [r for r in histo.get(key) or [] if _as_float(r.get("conso"))]
    rows.sort(key=lambda r: str(r.get("dateDebut") or r.get("valeurDate") or ""), reverse=True)
    return rows


def _last_month(histo: Any, key: str) -> dict[str, Any] | None:
    """Dernier mois TERMINÉ (le mois en cours, partiel, est ignoré).

    Le mois en cours a une dateFin au dernier relevé (ex. "2026-12-07"), donc
    on compare le mois de dateDebut au mois courant.
    """
    current = datetime.now().strftime("%Y-%m")
    for row in _rows_desc(histo, key):
        debut = str(row.get("dateDebut") or "")[:7]
        if debut and debut < current:
            return row
    return None


def _strip_estimation(est: Any) -> Any:
    """Garde seulement les champs de prix de l'estimation (pas d'index compteur)."""
    if not isinstance(est, dict):
        return None
    if "cadrans" in est:
        cadrans = {}
        for item in est.get("cadrans") or []:
            for name, cadran in (item or {}).items():
                if isinstance(cadran, dict):
                    cadrans[name] = {
                        "prixKwh": cadran.get("prixKwh"),
                        "prixMois": cadran.get("prixMois"),
                    }
        return {"typeCadrans": est.get("typeCadrans"), "cadrans": cadrans}
    return {"prixKwh": est.get("prixKwh"), "prixMois": est.get("prixMois")}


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

    @property
    def energies(self) -> list[str]:
        return list(self.entry.options.get(CONF_ENERGIES, DEFAULT_ENERGIES))

    async def _fetch(self) -> dict[str, Any]:
        try:
            info_users = await self.client.get_info_users()
        except EngieApiError as err:
            raise UpdateFailed(f"getInfoUsers: {err}") from err

        data: dict[str, Any] = {}
        for energy in self.energies:
            selected = _select_contract(info_users, energy)
            if selected is None:
                _LOGGER.info("Aucun contrat %s trouvé sur ce compte Engie", energy)
                continue
            data.update(await self._fetch_energy(energy, *selected))
        return data

    async def _fetch_energy(
        self,
        energy: str,
        ref_bp: str,
        compte_contrat: str,
        id_personne: str,
        code_postal: str,
    ) -> dict[str, Any]:
        """Prix, abonnement et conso du dernier mois pour une énergie.

        Clés renvoyées : "<energie>_prix_kwh", "<energie>_abonnement",
        "<energie>_conso", "<energie>_cout", "<energie>_mois".
        """
        self.client.select_contract(ref_bp, compte_contrat, id_personne)
        out: dict[str, Any] = {}
        details: dict[str, Any] = {}
        out[f"{energy}_details"] = details

        # Prix du kWh électrique : calculateur de conso de l'app.
        if energy == ENERGY_ELEC and id_personne:
            try:
                eco = await self.client.get_eco_gestes(ref_bp, compte_contrat, id_personne)
                # Ce prix est hors taxes (comparé aux factures) : simple info.
                details["prix_kwh_ht_contrat"] = _as_float(_deep_find(eco, ("prixKwh",)))
            except EngieApiError as err:
                _LOGGER.debug("ecoGestesDynamiques a échoué: %s", err)

        end = datetime.now()
        start = end - timedelta(days=400)
        fetch = (
            self.client.get_histo_elec_mois
            if energy == ENERGY_ELEC
            else self.client.get_histo_gaz_mois
        )
        try:
            histo = await fetch(
                ref_bp,
                compte_contrat,
                code_postal,
                int(start.timestamp() * 1000),
                int(end.timestamp() * 1000),
            )
        except EngieApiError as err:
            _LOGGER.warning("Historique %s a échoué: %s", energy, err)
            return out

        key = "historiquesElec" if energy == ENERGY_ELEC else "historiquesGaz"
        last = _last_month(histo, key)
        if not last:
            _LOGGER.warning("Historique %s sans données exploitables: %s", energy, str(histo)[:500])
            return out
        details["mois"] = [
            {
                k: r.get(k)
                for k in (
                    "dateDebut", "dateFin", "conso", "consoEuroHT", "consoEuroTTC",
                    "abonnementHT", "abonnementTTC", "totalPrixHT", "totalPrixTTC",
                )
            }
            for r in _rows_desc(histo, key)[:4]
        ]
        conso = _as_float(last.get("conso"))
        conso_euro = _as_float(last.get("consoEuroTTC"))
        out[f"{energy}_mois"] = last.get("dateDebut") or last.get("valeurDate")
        out[f"{energy}_conso"] = conso
        out[f"{energy}_cout"] = _as_float(last.get("totalPrixTTC")) or conso_euro
        out[f"{energy}_abonnement"] = _as_float(last.get("abonnementTTC"))
        if conso and conso_euro:
            # Prix TTC du kWh (taxes comprises) sur le dernier mois terminé.
            out[f"{energy}_prix_kwh"] = round(conso_euro / conso, 5)
        return out
