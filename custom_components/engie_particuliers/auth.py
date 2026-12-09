"""Connexion native Engie : e-mail + mot de passe (+ code MFA éventuel).

Reproduit le parcours de l'app Android (OktaManager) :
1. POST {OKTA_ORG_URL}/api/v1/authn {username, password}
   -> SUCCESS (sessionToken) ou MFA_REQUIRED / MFA_ENROLL (stateToken).
2. Si MFA : envoi du code (SMS ou e-mail) puis vérification du code saisi.
3. GET authorize avec sessionToken + prompt=none + PKCE, sans navigateur :
   on suit les redirections jusqu'à engie:/loginCallback?code=...
4. Échange du code contre access_token + refresh_token.

Le mot de passe n'est jamais stocké : seul le refresh_token est conservé.
"""
from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin

import aiohttp

from .api import (
    EngieAuthError,
    async_discover_endpoints,
    build_authorize_url,
    extract_code,
    generate_pkce,
)
from .const import OAUTH_CLIENT_ID, OAUTH_REDIRECT_URI, OKTA_ORG_URL, USER_AGENT

_LOGGER = logging.getLogger(__name__)

_JSON_HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json",
    "User-Agent": USER_AGENT,
}


class EngieMfaRequired(Exception):
    """Un code de vérification a été envoyé ; il faut le saisir."""

    def __init__(self, state: "LoginState", destination: str | None) -> None:
        super().__init__("MFA requis")
        self.state = state
        self.destination = destination


@dataclass
class MfaFactor:
    """Facteur de vérification proposé par Engie (SMS, e-mail...)."""

    factor_type: str
    verify_url: str
    destination: str | None


class EngieFactorChoice(Exception):
    """Plusieurs moyens de recevoir le code : l'utilisateur doit choisir."""

    def __init__(self, state_token: str, factors: list[MfaFactor]) -> None:
        super().__init__("Choix du facteur MFA")
        self.state_token = state_token
        self.factors = factors


@dataclass
class LoginState:
    """État intermédiaire d'une connexion en cours (entre deux étapes du flow)."""

    state_token: str
    verify_url: str
    factor_type: str
    extra: dict[str, Any] = field(default_factory=dict)


async def async_authn(
    session: aiohttp.ClientSession, email: str, password: str
) -> str:
    """Étape 1. Renvoie un sessionToken, ou lève EngieMfaRequired."""
    payload = {"username": email, "password": password}
    data = await _post(session, f"{OKTA_ORG_URL}/api/v1/authn", payload)
    return await _handle_authn_response(session, data)


async def async_verify_mfa(
    session: aiohttp.ClientSession, state: LoginState, code: str
) -> str:
    """Étape 2. Vérifie le code MFA saisi et renvoie un sessionToken."""
    data = await _post(
        session,
        state.verify_url,
        {"stateToken": state.state_token, "passCode": code.strip()},
    )
    return await _handle_authn_response(session, data)


async def _handle_authn_response(
    session: aiohttp.ClientSession, data: dict[str, Any]
) -> str:
    status = data.get("status")
    if status == "SUCCESS" and data.get("sessionToken"):
        return data["sessionToken"]

    state_token = data.get("stateToken")
    links = data.get("_links", {})

    # Proposition d'enrôler un facteur MFA : l'app permet de passer (skipFactor).
    if status == "MFA_ENROLL" and "skip" in links:
        skipped = await _post(session, links["skip"]["href"], {"stateToken": state_token})
        return await _handle_authn_response(session, skipped)

    if status == "MFA_REQUIRED":
        factors = _usable_factors(data.get("_embedded", {}).get("factors", []))
        if not factors:
            raise EngieAuthError(
                "Code de vérification requis, mais aucun facteur SMS/e-mail disponible."
            )
        if len(factors) > 1:
            raise EngieFactorChoice(state_token, factors)
        await async_send_code(session, state_token, factors[0])

    if status == "MFA_CHALLENGE":
        # Code envoyé mais pas encore validé (ou code faux) : on redemande.
        verify_url = links.get("next", {}).get("href")
        if verify_url:
            raise EngieMfaRequired(LoginState(state_token, verify_url, ""), None)

    if status == "LOCKED_OUT":
        raise EngieAuthError("Compte Engie verrouillé (trop d'essais).")
    if status == "PASSWORD_EXPIRED":
        raise EngieAuthError("Mot de passe expiré : changez-le sur le site Engie.")
    raise EngieAuthError(f"Statut de connexion inattendu: {status}")


async def async_send_code(
    session: aiohttp.ClientSession, state_token: str, factor: MfaFactor
) -> None:
    """Demande à Engie d'envoyer le code via le facteur choisi.

    Lève toujours EngieMfaRequired (le code doit ensuite être saisi).
    """
    challenge = await _post(session, factor.verify_url, {"stateToken": state_token})
    raise EngieMfaRequired(
        LoginState(
            challenge.get("stateToken", state_token),
            factor.verify_url,
            factor.factor_type,
        ),
        factor.destination,
    )


def _usable_factors(factors: list[dict[str, Any]]) -> list[MfaFactor]:
    """Facteurs utilisables, dans l'ordre SMS, e-mail, appel."""
    result: list[MfaFactor] = []
    for wanted in ("sms", "email", "call"):
        for factor in factors:
            verify = factor.get("_links", {}).get("verify", {}).get("href")
            if factor.get("factorType") == wanted and verify:
                profile = factor.get("profile", {})
                result.append(
                    MfaFactor(
                        wanted,
                        verify,
                        profile.get("phoneNumber") or profile.get("email"),
                    )
                )
    return result


async def async_exchange_session_token(
    session: aiohttp.ClientSession, session_token: str
) -> dict[str, Any]:
    """Étapes 3+4 : sessionToken -> code (sans navigateur) -> jetons."""
    authorize_endpoint, token_endpoint = await async_discover_endpoints(session)
    verifier, challenge = generate_pkce()
    url = build_authorize_url(challenge, secrets.token_urlsafe(16), authorize_endpoint)
    url += f"&prompt=none&sessionToken={session_token}"

    code = None
    for _ in range(10):  # suit les redirections à la main
        async with session.get(
            url, allow_redirects=False, headers={"User-Agent": USER_AGENT}
        ) as resp:
            location = resp.headers.get("Location")
            if resp.status not in (301, 302, 303, 307, 308) or not location:
                body = await resp.text()
                raise EngieAuthError(
                    f"Autorisation sans redirection (HTTP {resp.status}): {body[:200]}"
                )
        if location.startswith(OAUTH_REDIRECT_URI.split(":")[0] + ":"):
            if "error=" in location:
                raise EngieAuthError(f"Autorisation refusée: {location}")
            code = extract_code(location)
            break
        url = urljoin(url, location)

    if not code:
        raise EngieAuthError("Aucun code d'autorisation obtenu.")

    form = {
        "grant_type": "authorization_code",
        "client_id": OAUTH_CLIENT_ID,
        "redirect_uri": OAUTH_REDIRECT_URI,
        "code": code,
        "code_verifier": verifier,
    }
    async with session.post(
        token_endpoint,
        data=form,
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    ) as resp:
        body = await resp.text()
        if resp.status != 200:
            raise EngieAuthError(f"Token endpoint HTTP {resp.status}: {body[:300]}")
        tokens = await resp.json(content_type=None)
    if not tokens.get("refresh_token"):
        raise EngieAuthError("Pas de refresh_token dans la réponse token.")
    return tokens


async def _post(
    session: aiohttp.ClientSession, url: str, payload: dict[str, Any]
) -> dict[str, Any]:
    try:
        async with session.post(url, json=payload, headers=_JSON_HEADERS) as resp:
            data = await resp.json(content_type=None)
            if resp.status == 401:
                raise EngieAuthError("E-mail ou mot de passe incorrect.")
            if resp.status == 403 and data.get("errorCode") == "E0000068":
                raise EngieAuthError("Code de vérification incorrect.")
            if resp.status >= 400:
                raise EngieAuthError(
                    data.get("errorSummary") or f"HTTP {resp.status} sur {url}"
                )
            return data
    except (aiohttp.ClientError, ValueError) as err:
        raise EngieAuthError(f"Erreur réseau: {err}") from err
