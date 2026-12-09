"""Client API Engie Particuliers.

Implémente le flux OAuth2 Authorization Code + PKCE (Okta via la gateway DGP)
et les appels de données (service dvmobile-ws), tels que reversés depuis
l'application Android officielle. Pour un usage personnel.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import uuid
from typing import Any
from urllib.parse import urlencode, urlparse, parse_qs

import aiohttp

from .const import (
    API_BASE_URL,
    DEMANDEUR,
    EP_CREATION_COOKIE,
    EP_ECO_GESTES,
    EP_ESTIMATION_ELEC,
    EP_ESTIMATION_GAZ,
    EP_HISTO_ELEC_MOIS,
    EP_HISTO_GAZ_MOIS,
    EP_INFO_CONTRATS,
    EP_INFO_USERS,
    EP_SOLDE_A_PAYER,
    OAUTH_AUTHORIZE_URL,
    OAUTH_CLIENT_ID,
    OAUTH_DISCOVERY_BASE,
    OAUTH_REDIRECT_URI,
    OAUTH_SCOPES,
    OAUTH_TOKEN_URL,
    USER_AGENT,
)

_LOGGER = logging.getLogger(__name__)


class EngieAuthError(Exception):
    """Erreur d'authentification (login / refresh)."""


class EngieApiError(Exception):
    """Erreur d'appel API de données."""


class EngieConnectionError(Exception):
    """Engie injoignable (réseau, DNS, délai) : à réessayer plus tard."""


async def async_discover_endpoints(session: aiohttp.ClientSession) -> tuple[str, str]:
    """Renvoie (authorize_endpoint, token_endpoint) via la découverte OIDC.

    Le SDK Okta de l'app utilise "discovery_uri" comme issuer. Retombe sur les
    valeurs par défaut si la découverte échoue.
    """
    url = f"{OAUTH_DISCOVERY_BASE}/.well-known/openid-configuration"
    try:
        async with session.get(url, headers={"User-Agent": USER_AGENT}) as resp:
            if resp.status == 200:
                conf = await resp.json(content_type=None)
                return (
                    conf.get("authorization_endpoint", OAUTH_AUTHORIZE_URL),
                    conf.get("token_endpoint", OAUTH_TOKEN_URL),
                )
            _LOGGER.debug("Découverte OIDC HTTP %s, valeurs par défaut", resp.status)
    except (aiohttp.ClientError, ValueError) as err:
        _LOGGER.debug("Découverte OIDC impossible (%s), valeurs par défaut", err)
    return OAUTH_AUTHORIZE_URL, OAUTH_TOKEN_URL


def generate_pkce() -> tuple[str, str]:
    """Retourne (code_verifier, code_challenge) pour PKCE S256."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).rstrip(b"=").decode()
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


def build_authorize_url(
    code_challenge: str, state: str, endpoint: str = OAUTH_AUTHORIZE_URL
) -> str:
    """Construit l'URL d'autorisation (PKCE S256)."""
    params = {
        "client_id": OAUTH_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": OAUTH_REDIRECT_URI,
        "scope": OAUTH_SCOPES,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{endpoint}?{urlencode(params)}"


def extract_code(redirect_url: str) -> str | None:
    """Extrait le paramètre `code` d'une URL de callback `engie:/loginCallback?...`."""
    try:
        parsed = urlparse(redirect_url.strip())
        qs = parse_qs(parsed.query)
        if "code" in qs:
            return qs["code"][0]
        # Certaines URL collées peuvent contenir le fragment après '#'
        if parsed.fragment:
            fqs = parse_qs(parsed.fragment)
            if "code" in fqs:
                return fqs["code"][0]
    except (ValueError, AttributeError):
        return None
    return None


class EngieApiClient:
    """Client authentifié pour l'API mobile Engie Particuliers."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        refresh_token: str | None = None,
        access_token: str | None = None,
    ) -> None:
        self._session = session
        self._refresh_token = refresh_token
        self._access_token = access_token
        self._token_url: str | None = None
        # Cookies, comme l'EngieCookieJar de l'app : le back lit le jeton dans
        # le cookie "access_token", plus les cookies posés par le serveur
        # (ClientIDCookie, secureAPI*) et le contrat sélectionné (Cel_*).
        self._server_cookies: dict[str, str] = {}
        self._contract_cookies: dict[str, str] = {}
        self._client_id_ok = False

    def select_contract(self, ref_bp: str, numero_cc: str, id_personne: str | None) -> None:
        """Équivalent de la sélection du contrat dans l'app (cookies Cel_*)."""
        self._contract_cookies = {"Cel_Cc": numero_cc, "Cel_Bp": ref_bp}
        if id_personne:
            self._contract_cookies["idPersonne"] = id_personne

    @property
    def refresh_token(self) -> str | None:
        return self._refresh_token

    # ------------------------------------------------------------------ OAuth
    async def exchange_code(self, code: str, code_verifier: str) -> dict[str, Any]:
        """Échange un code d'autorisation contre des jetons (access + refresh)."""
        data = {
            "grant_type": "authorization_code",
            "client_id": OAUTH_CLIENT_ID,
            "redirect_uri": OAUTH_REDIRECT_URI,
            "code": code,
            "code_verifier": code_verifier,
        }
        return await self._token_request(data)

    async def refresh(self) -> dict[str, Any]:
        """Rafraîchit l'access token à partir du refresh token."""
        if not self._refresh_token:
            raise EngieAuthError("Aucun refresh_token disponible.")
        data = {
            "grant_type": "refresh_token",
            "client_id": OAUTH_CLIENT_ID,
            "refresh_token": self._refresh_token,
            "scope": OAUTH_SCOPES,
        }
        return await self._token_request(data)

    async def _token_request(self, data: dict[str, str]) -> dict[str, Any]:
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if self._token_url is None:
            _, self._token_url = await async_discover_endpoints(self._session)
        try:
            async with self._session.post(
                self._token_url, data=data, headers=headers
            ) as resp:
                body = await resp.text()
                if resp.status >= 500:
                    raise EngieConnectionError(f"Token endpoint HTTP {resp.status}")
                if resp.status != 200:
                    raise EngieAuthError(f"Token endpoint HTTP {resp.status}: {body[:300]}")
                payload = await _safe_json(resp, body)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise EngieConnectionError(f"Erreur réseau token: {err}") from err

        self._access_token = payload.get("access_token")
        # Okta renvoie parfois un nouveau refresh_token à chaque refresh (rotation).
        if payload.get("refresh_token"):
            self._refresh_token = payload["refresh_token"]
        if not self._access_token:
            raise EngieAuthError(f"Réponse token sans access_token: {payload}")
        return payload

    # ------------------------------------------------------------------- Data
    def _data_headers(self, path: str) -> dict[str, str]:
        demandeur = DEMANDEUR
        if "ecare4erl-ws/api/private" in path:
            demandeur = "ECARE4ERL-ANDROID"
        elif "digital-common-ws/api-management" in path:
            demandeur = "PARTICULIERS_ANDROID"
        cookies = dict(self._server_cookies)
        if self._access_token:
            cookies["access_token"] = self._access_token
        cookies.update(self._contract_cookies)
        return {
            "Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items()),
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
            "Accept": "*/*",
            "User-Agent": USER_AGENT,
            "X-Correlation-ID": str(uuid.uuid4()),
            "demandeur": demandeur,
        }

    def _store_cookies(self, resp: aiohttp.ClientResponse) -> None:
        for name, morsel in resp.cookies.items():
            if morsel.value:
                self._server_cookies[name] = morsel.value

    async def ensure_client_id(self) -> None:
        """POST creation-cookie (ClientIDCookie), fait par l'app au démarrage."""
        if self._client_id_ok:
            return
        try:
            async with self._session.post(
                f"{API_BASE_URL}{EP_CREATION_COOKIE}",
                headers=self._data_headers(EP_CREATION_COOKIE),
            ) as resp:
                self._store_cookies(resp)
                body = await resp.text()
                if resp.status >= 400:
                    _LOGGER.debug("creation-cookie HTTP %s: %s", resp.status, body[:200])
                else:
                    self._client_id_ok = True
        except (aiohttp.ClientError, TimeoutError) as err:
            raise EngieConnectionError(f"Erreur réseau creation-cookie: {err}") from err

    async def _get(
        self, path: str, params: dict[str, Any] | None = None, _retry: bool = True
    ) -> Any:
        """GET authentifié avec refresh automatique sur 401."""
        if not self._access_token:
            await self.refresh()
        await self.ensure_client_id()
        url = f"{API_BASE_URL}{path}"
        try:
            async with self._session.get(
                url, params=params, headers=self._data_headers(path)
            ) as resp:
                self._store_cookies(resp)
                body = await resp.text()
                if resp.status == 401 and _retry:
                    _LOGGER.debug("401 sur %s (%s), refresh et nouvel essai", path, body[:200])
                    await self.refresh()
                    self._client_id_ok = False
                    await self.ensure_client_id()
                    return await self._get(path, params, _retry=False)
                if resp.status in (401, 403):
                    raise EngieAuthError(f"GET {path} HTTP {resp.status}: {body[:300]}")
                if resp.status >= 500:
                    raise EngieConnectionError(f"GET {path} HTTP {resp.status}")
                if resp.status >= 400:
                    raise EngieApiError(f"GET {path} HTTP {resp.status}: {body[:300]}")
                return await _safe_json(resp, body)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise EngieConnectionError(f"Erreur réseau {path}: {err}") from err

    async def get_estimation(self, energy: str, ref_bp: str, compte_contrat: str) -> Any:
        """Estimation du mois : prixKwh par cadran (BASE / HP / HC) ou gaz."""
        path = EP_ESTIMATION_ELEC if energy == "elec" else EP_ESTIMATION_GAZ
        return await self._get(path, {"refBP": ref_bp, "compteContrat": compte_contrat})

    async def get_eco_gestes(self, ref_bp: str, compte_contrat: str, id_personne: str) -> Any:
        """Calculateur de conso : contient prixKwh (prix du kWh du contrat)."""
        return await self._get(
            EP_ECO_GESTES,
    EP_ESTIMATION_ELEC,
    EP_ESTIMATION_GAZ,
            {"refBP": ref_bp, "compteContrat": compte_contrat, "idPersonne": id_personne},
        )

    async def get_info_users(self) -> Any:
        """Infos utilisateur (bootstrap) : contient refBP et compteContrat."""
        return await self._get(EP_INFO_USERS)

    async def get_info_contrats(self, ref_bp: str, compte_contrat: str) -> Any:
        """Détail des contrats : prix du kWh, abonnement."""
        return await self._get(
            EP_INFO_CONTRATS, {"refBP": ref_bp, "compteContrat": compte_contrat}
        )

    async def get_histo_elec_mois(
        self,
        ref_bp: str,
        compte_contrat: str,
        code_postal: str,
        start_date: int | str,
        end_date: int | str,
        communicant: bool = True,
    ) -> Any:
        """Historique de consommation électrique mensuelle (+ coût, prix kWh)."""
        return await self._get(
            EP_HISTO_ELEC_MOIS,
            {
                "communicant": str(communicant).lower(),
                "refBP": ref_bp,
                "compteContrat": compte_contrat,
                "codePostal": code_postal,
                "startDate": start_date,
                "endDate": end_date,
            },
        )

    async def get_histo_gaz_mois(
        self,
        ref_bp: str,
        compte_contrat: str,
        code_postal: str,
        start_date: int | str,
        end_date: int | str,
        communicant: bool = True,
    ) -> Any:
        """Historique de consommation gaz mensuelle (+ coût, prix kWh)."""
        return await self._get(
            EP_HISTO_GAZ_MOIS,
            {
                "communicant": str(communicant).lower(),
                "refBP": ref_bp,
                "compteContrat": compte_contrat,
                "codePostal": code_postal,
                "startDate": start_date,
                "endDate": end_date,
            },
        )

    async def get_solde_a_payer(self, ref_bp: str, compte_contrat: str) -> Any:
        """Solde à payer."""
        return await self._get(
            EP_SOLDE_A_PAYER, {"refBP": ref_bp, "compteContrat": compte_contrat}
        )


async def _safe_json(resp: aiohttp.ClientResponse, body: str) -> Any:
    try:
        return await resp.json(content_type=None)
    except (aiohttp.ContentTypeError, ValueError):
        import json

        try:
            return json.loads(body)
        except ValueError as err:
            raise EngieApiError(f"Réponse non-JSON: {body[:200]}") from err
