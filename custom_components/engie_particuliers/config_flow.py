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

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import EngieAuthError
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .auth import (
    EngieFactorChoice,
    EngieMfaRequired,
    LoginState,
    MfaFactor,
    async_authn,
    async_exchange_session_token,
    async_send_code,
    async_verify_mfa,
)
from .const import (
    CONF_ENERGIES,
    CONF_REFRESH_TOKEN,
    DEFAULT_ENERGIES,
    DOMAIN,
    ENERGY_ELEC,
    ENERGY_GAZ,
)

_LOGGER = logging.getLogger(__name__)

LOGIN_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): TextSelector(
            TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
        ),
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.PASSWORD, autocomplete="current-password"
            )
        ),
    }
)
CODE_SCHEMA = vol.Schema({vol.Required("code"): str})

ENERGIES_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=[ENERGY_ELEC, ENERGY_GAZ],
        multiple=True,
        mode=SelectSelectorMode.LIST,
        translation_key="energies",
    )
)
USER_SCHEMA = LOGIN_SCHEMA.extend(
    {vol.Required(CONF_ENERGIES, default=DEFAULT_ENERGIES): ENERGIES_SELECTOR}
)


class EngieConfigFlow(ConfigFlow, domain=DOMAIN):
    """Gère la configuration d'Engie Particuliers."""

    VERSION = 1

    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None
        self._login_state: LoginState | None = None
        self._email: str | None = None
        self._state_token: str | None = None
        self._factors: list[MfaFactor] = []
        self._destination: str | None = None
        self._energies: list[str] = list(DEFAULT_ENERGIES)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return EngieOptionsFlow()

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
            if CONF_ENERGIES in user_input:
                self._energies = list(user_input[CONF_ENERGIES])
            if not self._energies:
                errors["base"] = "no_energy"
        if user_input is not None and not errors:
            try:
                session_token = await async_authn(
                    self._login_session(), self._email, user_input[CONF_PASSWORD]
                )
                return await self._finish(session_token)
            except EngieFactorChoice as choice:
                self._state_token = choice.state_token
                self._factors = choice.factors
                return await self.async_step_factor()
            except EngieMfaRequired as mfa:
                self._login_state = mfa.state
                self._destination = mfa.destination
                return await self.async_step_code()
            except EngieAuthError as err:
                _LOGGER.warning("Connexion Engie refusée: %s", err)
                errors["base"] = _error_key(err)

        reauth = self.source == SOURCE_REAUTH
        return self.async_show_form(
            step_id="reauth_confirm" if reauth else "user",
            data_schema=self.add_suggested_values_to_schema(
                LOGIN_SCHEMA if reauth else USER_SCHEMA,
                {CONF_EMAIL: self._email or "", CONF_ENERGIES: self._energies},
            ),
            errors=errors,
        )

    async def async_step_factor(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choix du moyen de recevoir le code : SMS ou e-mail."""
        errors: dict[str, str] = {}
        if user_input is not None and self._state_token:
            factor = next(
                (f for f in self._factors if f.factor_type == user_input["factor"]),
                self._factors[0],
            )
            try:
                await async_send_code(self._login_session(), self._state_token, factor)
            except EngieMfaRequired as mfa:
                self._login_state = mfa.state
                self._destination = mfa.destination
                return await self.async_step_code()
            except EngieAuthError as err:
                _LOGGER.warning("Envoi du code Engie impossible: %s", err)
                errors["base"] = _error_key(err)

        labels = {"sms": "SMS", "email": "E-mail", "call": "Appel vocal"}
        options = [
            {
                "value": f.factor_type,
                "label": labels.get(f.factor_type, f.factor_type)
                + (f" ({f.destination})" if f.destination else ""),
            }
            for f in self._factors
        ]
        schema = vol.Schema(
            {
                vol.Required("factor", default=options[0]["value"]): SelectSelector(
                    SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
                )
            }
        )
        return self.async_show_form(step_id="factor", data_schema=schema, errors=errors)

    async def async_step_code(
        self, user_input: dict[str, Any] | None = None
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
            except EngieFactorChoice as choice:
                self._state_token = choice.state_token
                self._factors = choice.factors
                return await self.async_step_factor()
            except EngieAuthError as err:
                _LOGGER.warning("Code Engie refusé: %s", err)
                errors["base"] = "invalid_code"

        return self.async_show_form(
            step_id="code",
            data_schema=CODE_SCHEMA,
            description_placeholders={
                "destination": self._destination or "votre téléphone ou e-mail"
            },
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
        return self.async_create_entry(
            title=self._email or "Engie",
            data=data,
            options={CONF_ENERGIES: self._energies},
        )


class EngieOptionsFlow(OptionsFlow):
    """Choix des énergies suivies (électricité et/ou gaz)."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get(CONF_ENERGIES):
                return self.async_create_entry(data=user_input)
            errors["base"] = "no_energy"
        current = self.config_entry.options.get(CONF_ENERGIES, DEFAULT_ENERGIES)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {vol.Required(CONF_ENERGIES, default=current): ENERGIES_SELECTOR}
            ),
            errors=errors,
        )


def _error_key(err: EngieAuthError) -> str:
    msg = str(err).lower()
    if "incorrect" in msg:
        return "invalid_auth"
    if "verrouillé" in msg:
        return "locked_out"
    if "réseau" in msg:
        return "cannot_connect"
    return "unknown"
