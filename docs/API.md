# API mobile Engie Particuliers — notes de reverse

> Issu de la décompilation (jadx) de l'application Android officielle
> **`com.engie.particuliers` v10.32.0** (décembre 2026), pour un usage
> personnel. Rien ici n'est garanti stable : Engie peut changer ces routes.

## Authentification — OAuth2 Authorization Code + PKCE (Okta via gateway DGP)

L'app utilise le SDK **Okta OIDC** contre la gateway DGP d'Engie.

| Paramètre | Valeur (prod) |
|---|---|
| `client_id` | `5xpLtGiEUhB5tkv8hjPASrfodOyAPOGJ` (client **public**, pas de secret) |
| authorize | `https://api.dgp.engie.fr/oauth/v1/authorize` |
| token | `https://api.dgp.engie.fr/oauth/v1/token` *(inféré, sibling de authorize)* |
| `redirect_uri` | `engie:/loginCallback` |
| `scope` | `openid profile offline_access idb2c apihour:read apihour:write` |
| Tenant Okta | `https://identite-prd.engie.fr` |

- `code_challenge_method` = **S256** (PKCE).
- `offline_access` → un **refresh_token** est délivré : on se connecte une fois,
  puis on rafraîchit l'access token (rotation possible du refresh_token).
- Un `TokenRefreshManager` gère l'expiration ; un 401 déclenche le refresh.

Source : `res/raw/config_prod.json`, `presentation/debug/ProdEnvironment`,
`data/remote/token/TokenRefreshManager`, `data/remote/OktaManager`.

## Connexion native (e-mail + mot de passe)

L'app n'ouvre pas de navigateur pour le login classique : `OktaManager.loginUser`
utilise le SDK **Okta Authentication** (`AuthenticationClients.builder().setOrgUrl(oktaUrl)`).

1. `POST https://identite-prd.engie.fr/api/v1/authn` `{"username","password"}`
   → `SUCCESS` + `sessionToken`, ou `MFA_REQUIRED` (facteurs SMS/e-mail) / `MFA_ENROLL` (skip possible).
2. MFA : `POST <factor.verify>` `{stateToken}` envoie le code, puis `{stateToken, passCode}` → `sessionToken`.
3. `AuthClient.signIn(sessionToken)` : `GET authorize?…&prompt=none&sessionToken=…` + PKCE,
   redirections suivies jusqu'à `engie:/loginCallback?code=…`.
4. Échange du code sur le `token_endpoint` (lu via
   `https://api.dgp.engie.fr/oauth/v1/authorize/.well-known/openid-configuration`, le SDK utilisant
   `discovery_uri` comme issuer).

## API de données — host `https://particuliers.engie.fr`

Base URL prod = `ProdEnvironment` (scheme `https`, host `particuliers.engie.fr`).
Le service **`dvmobile-ws`** est le back de l'Espace Client.

### En-têtes ajoutés à chaque appel (`AuthInterceptor`)

```
Authorization: Bearer <access_token>
Content-Type:  application/json
Accept:        */*
User-Agent:    Mozilla/10.32.0 (Linux; Android <ver>; <model> Build/<id>)
X-Correlation-ID: <uuid v4>
demandeur:     MOBILE_ANDROID      # ECARE4ERL-ANDROID pour ecare4erl-ws,
                                   # PARTICULIERS_ANDROID pour digital-common-ws
```

Un cookie « client-id » est posé via
`POST /digital-common-ws/api-management/creation-cookie` (nécessaire pour
certaines routes). Les appels `creation-cookie` et `getInfoUsers` sont exemptés
du pré-contrôle d'expiration du token.

### Routes utiles (prix + consommation)

| Méthode | Route | Paramètres | Renvoie |
|---|---|---|---|
| GET | `/dvmobile-ws/api/private/espaceClient/v2/getInfoUsers` | — | identifiants : `refBP`, `compteContrat`, `codePostal` |
| GET | `/dvmobile-ws/api/private/espaceClient/v2/getInfoContrats` | `refBP`, `compteContrat` | contrat, prix, abonnement |
| GET | `/dvmobile-ws/api/private/maConso/v7/histoElecMois` | `communicant`, `refBP`, `compteContrat`, `codePostal`, `startDate`, `endDate` | conso mensuelle élec + coût + `prixKwh`/`prixKwhHP`/`prixKwhHC` |
| GET | `/dvmobile-ws/api/private/maConso/v7/histoGazMois` | idem | conso mensuelle gaz |
| GET | `/dvmobile-ws/api/private/maConso/v3/histoElecJours` | `refBP`, `compteContrat`, `codePostal`, `startDate`, `endDate` | conso journalière élec |
| GET | `/dvmobile-ws/api/private/maConso/v4/histoElecHeures` | — | conso horaire élec |
| GET | `/dvmobile-ws/api/private/releve/recupererDonneesReleveV2` | — | relevés compteur |
| GET | `/dvmobile-ws/api/private/facture/soldeApayerV2` | `refBP`, `compteContrat` | solde à payer |
| GET | `/dvmobile-ws/api/private/espaceClient/getConsumptionVariation` | `refBP`, `compteContrat`, `typeEnergie`, `linky`, `gazpar`, `CP` | variation de conso |

`startDate`/`endDate` sont des timestamps **en millisecondes**.

> **Le prix du kWh** (`prixKwh`, `prixKwhHP`, `prixKwhHC`) est porté par les
> réponses de consommation (classe `ConsumptionCalculatorRemote`). Il n'y a pas,
> côté mobile, de route `/historiquePrix` dédiée comme sur le web (`mbe-back-ws`).

### À valider sur une vraie réponse

Les **structures JSON exactes** des réponses n'ont pas été observées en direct
(pas de connexion au compte faite par l'outil). L'intégration fait donc une
recherche souple des clés (`prixKwh`, `abonnement`, `montant`, `consommation`…)
et expose les réponses brutes. Une capture (mitmproxy/Burp) depuis l'app ou
l'Espace Client permet de fiabiliser le parsing — et de confirmer le chemin
exact du token endpoint.

### Catalogue complet des routes

Voir la liste exhaustive des `@GET/@POST/@PUT/@DELETE` extraite de `classes5.dex`
(services `dvmobile-ws`, `ecare4erl-ws`, `engagement-ws`, `auth-ws`,
`mobselfcare-ws`, `api/apiset`…) dans l'historique de développement.
