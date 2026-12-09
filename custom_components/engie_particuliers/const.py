"""Constantes de l'intégration Engie Particuliers (France).

Valeurs issues du reverse de l'application Android officielle
`com.engie.particuliers` v10.32.0 (décembre 2026), pour un usage personnel.
Voir docs/API.md pour le détail.
"""
from __future__ import annotations

from datetime import timedelta

DOMAIN = "engie_particuliers"

# --- OAuth2 (Authorization Code + PKCE, Okta via la gateway DGP) ------------
# Client public de l'app mobile (aucun secret).
OAUTH_CLIENT_ID = "5xpLtGiEUhB5tkv8hjPASrfodOyAPOGJ"
OAUTH_AUTHORIZE_URL = "https://api.dgp.engie.fr/oauth/v1/authorize"
# Endpoint token inféré (sibling de authorize). À confirmer sur une capture réseau
# si l'échange échoue (le user dispose de mitmproxy/Burp).
OAUTH_TOKEN_URL = "https://api.dgp.engie.fr/oauth/v1/token"
OAUTH_REDIRECT_URI = "engie:/loginCallback"
# Le SDK Okta de l'app utilise "discovery_uri" comme issuer : la config OIDC
# réelle est lue sur {OAUTH_DISCOVERY_BASE}/.well-known/openid-configuration.
OAUTH_DISCOVERY_BASE = "https://api.dgp.engie.fr/oauth/v1/authorize"
# Org Okta (Authentication API /api/v1/authn : login e-mail + mot de passe natif).
OKTA_ORG_URL = "https://identite-prd.engie.fr"
OAUTH_SCOPES = "openid profile offline_access idb2c apihour:read apihour:write"

# --- API de données ---------------------------------------------------------
# Host prod (ProdEnvironment), service dvmobile-ws = back de l'Espace Client.
API_BASE_URL = "https://particuliers.engie.fr"

APP_VERSION = "10.32.0"
# User-Agent du même format que l'app (AuthInterceptor).
USER_AGENT = f"Mozilla/{APP_VERSION} (Linux; Android 14; HomeAssistant Build/EngieHA)"
# En-tête "demandeur" par défaut pour les routes dvmobile-ws.
DEMANDEUR = "MOBILE_ANDROID"

# Routes (relatives à API_BASE_URL)
EP_INFO_USERS = "/dvmobile-ws/api/private/espaceClient/v2/getInfoUsers"
EP_INFO_CONTRATS = "/dvmobile-ws/api/private/espaceClient/v2/getInfoContrats"
EP_HISTO_ELEC_MOIS = "/dvmobile-ws/api/private/maConso/v7/histoElecMois"
EP_HISTO_GAZ_MOIS = "/dvmobile-ws/api/private/maConso/v7/histoGazMois"
EP_HISTO_ELEC_JOURS = "/dvmobile-ws/api/private/maConso/v3/histoElecJours"
EP_HISTO_GAZ_JOURS = "/dvmobile-ws/api/private/maConso/v3/histoGazJours"
EP_SOLDE_A_PAYER = "/dvmobile-ws/api/private/facture/soldeApayerV2"
EP_CREATION_COOKIE = "/digital-common-ws/api-management/creation-cookie"
EP_ESTIMATION_ELEC = "/dvmobile-ws/api/private/maConso/v2/estimationConsoElecMois"
EP_ESTIMATION_GAZ = "/dvmobile-ws/api/private/maConso/v2/estimationConsoGazMois"
EP_ECO_GESTES = "/dvmobile-ws/api/private/maConso/v2/ecoGestesDynamiques"

# --- Config entry -----------------------------------------------------------
CONF_REFRESH_TOKEN = "refresh_token"
# Énergies suivies (options de l'entrée) : "elec" et/ou "gaz".
CONF_ENERGIES = "energies"
ENERGY_ELEC = "elec"
ENERGY_GAZ = "gaz"
DEFAULT_ENERGIES = [ENERGY_ELEC, ENERGY_GAZ]

# Les prix/abonnement bougent rarement : une fois par jour suffit.
DEFAULT_SCAN_INTERVAL = timedelta(hours=12)
