"""Config flow pour Engie Particuliers.

Connexion avec l'e-mail et le mot de passe du compte Engie, comme dans l'app.
Si Engie envoie un code de vérification (SMS ou e-mail), une seconde étape le
demande. Le mot de passe n'est pas stocké : seul le refresh_token l'est.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import SOURCE_REAUTH, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import EngieAuthError
from .auth import (
    EngieMfaRequired,
    LoginState,
    async_authn,
    async_exchange_session_token,
    async_verify_mfa,
)
from .const import CONF_REFRESH_TOKEN, DOMAIN

_LOGGER = logging.getLogger(__name__)

LOGIN_SCHEMA = vol.Schema(
    {vol.Required(CONF_EMAIL): str, vol.Required(CONF_PASSWORD): str}
)
CODE_SCHEMA = vol.Schema({vol.Required("code"): str})


class EngieConfigFlow(ConfigFlow, domain=DOMAIN):
    """Gère la configuration d'Engie Particuliers."""

    VERSION = 1

    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None
        self._login_state: LoginState | None = None
        self._email: str | None = None

    def _login_session(self) -> aiohttp.ClientSession:
        # Session dédiée avec son propre cookie jar (redirections Okta).
        if self._session is None:
            self._session = async_create_clientsession(self.hass)
        return self._session

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Saisie de l'e-mail et du mot de passe."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._email = user_input[CONF_EMAIL].strip()
            try:
                session_token = await async_authn(
                    self._login_session(), self._email, user_input[CONF_PASSWORD]
                )
                return await self._finish(session_token)
            except EngieMfaRequired as mfa:
                self._login_state = mfa.state
                return await self.async_step_code(
                    destination=mfa.destination
                )
            except EngieAuthError as err:
                _LOGGER.warning("Connexion Engie refusée: %s", err)
                errors["base"] = _error_key(err)

        return self.async_show_form(
            step_id="user"
            if self.source != SOURCE_REAUTH
            else "reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(
                LOGIN_SCHEMA, {CONF_EMAIL: self._email or ""}
            ),
            errors=errors,
        )

    async def async_step_code(
        self,
        user_input: dict[str, Any] | None = None,
        destination: str | None = None,
    ) -> ConfigFlowResult:
        """Saisie du code de vérification envoyé par Engie."""
        errors: dict[str, str] = {}
        if user_input is not None and self._login_state is not None:
            try:
                session_token = await async_verify_mfa(
                    self._login_session(), self._login_state, user_input["code"]
                )
                return await self._finish(session_token)
            except EngieMfaRequired as mfa:
                self._login_state = mfa.state
                errors["base"] = "invalid_code"
            except EngieAuthError as err:
                _LOGGER.warning("Code Engie refusé: %s", err)
                errors["base"] = "invalid_code"

        return self.async_show_form(
            step_id="code",
            data_schema=CODE_SCHEMA,
            description_placeholders={"destination": destination or "votre téléphone ou e-mail"},
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Le refresh_token a expiré : on redemande les identifiants."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self.async_step_user(user_input)

    async def _finish(self, session_token: str) -> ConfigFlowResult:
        try:
            tokens = await async_exchange_session_token(
                self._login_session(), session_token
            )
        except EngieAuthError as err:
            _LOGGER.error("Échange du jeton Engie impossible: %s", err)
            return self.async_abort(reason="token_failed")

        data = {CONF_REFRESH_TOKEN: tokens["refresh_token"]}
        await self.async_set_unique_id((self._email or DOMAIN).lower())
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data=data
            )
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=self._email or "Engie", data=data)


def _error_key(err: EngieAuthError) -> str:
    msg = str(err).lower()
    if "incorrect" in msg:
        return "invalid_auth"
    if "verrouillé" in msg:
        return "locked_out"
    if "réseau" in msg:
        return "cannot_connect"
    return "unknown"
