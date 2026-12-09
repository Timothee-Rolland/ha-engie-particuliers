"""Config flow pour Engie Particuliers.

Deux méthodes de connexion :
- "login" : ouvrir l'URL d'autorisation dans un navigateur, se connecter sur
  Engie, puis coller l'URL de redirection `engie:/loginCallback?code=...`.
- "token" : coller directement un refresh_token obtenu par ailleurs
  (p.ex. capturé avec mitmproxy depuis l'app).
"""
from __future__ import annotations

import logging
import secrets
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    EngieApiClient,
    EngieAuthError,
    build_authorize_url,
    extract_code,
    generate_pkce,
)
from .const import CONF_REFRESH_TOKEN, DOMAIN

_LOGGER = logging.getLogger(__name__)


class EngieConfigFlow(ConfigFlow, domain=DOMAIN):
    """Gère la configuration d'Engie Particuliers."""

    VERSION = 1

    def __init__(self) -> None:
        self._code_verifier: str | None = None
        self._state: str | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choix de la méthode de connexion."""
        return self.async_show_menu(
            step_id="user",
            menu_options=["login", "token"],
        )

    async def async_step_login(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Connexion via navigateur + collage de l'URL de redirection."""
        errors: dict[str, str] = {}

        if self._code_verifier is None:
            self._code_verifier, challenge = generate_pkce()
            self._state = secrets.token_urlsafe(16)
            self._authorize_url = build_authorize_url(challenge, self._state)

        if user_input is not None:
            redirect_url = user_input["redirect_url"]
            code = extract_code(redirect_url)
            if not code:
                errors["base"] = "no_code"
            else:
                client = EngieApiClient(async_get_clientsession(self.hass))
                try:
                    await client.exchange_code(code, self._code_verifier)
                except EngieAuthError as err:
                    _LOGGER.error("Échec de l'échange du code: %s", err)
                    errors["base"] = "auth_failed"
                else:
                    return await self._create_entry(client.refresh_token)

        return self.async_show_form(
            step_id="login",
            data_schema=vol.Schema({vol.Required("redirect_url"): str}),
            description_placeholders={"authorize_url": self._authorize_url},
            errors=errors,
        )

    async def async_step_token(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Connexion par collage d'un refresh_token."""
        errors: dict[str, str] = {}
        if user_input is not None:
            client = EngieApiClient(
                async_get_clientsession(self.hass),
                refresh_token=user_input[CONF_REFRESH_TOKEN].strip(),
            )
            try:
                await client.refresh()
            except EngieAuthError as err:
                _LOGGER.error("refresh_token invalide: %s", err)
                errors["base"] = "auth_failed"
            else:
                return await self._create_entry(client.refresh_token)

        return self.async_show_form(
            step_id="token",
            data_schema=vol.Schema({vol.Required(CONF_REFRESH_TOKEN): str}),
            errors=errors,
        )

    async def _create_entry(self, refresh_token: str | None) -> ConfigFlowResult:
        if not refresh_token:
            return self.async_abort(reason="no_refresh_token")
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title="Engie Particuliers",
            data={CONF_REFRESH_TOKEN: refresh_token},
        )
