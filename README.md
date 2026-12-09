# ENGIE Particuliers pour Home Assistant

_Intégration Home Assistant **non officielle** pour ENGIE Particuliers (France)._

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/release/Timothee-Rolland/ha-engie-particuliers.svg)](https://github.com/Timothee-Rolland/ha-engie-particuliers/releases)
[![License](https://img.shields.io/github/license/Timothee-Rolland/ha-engie-particuliers.svg)](LICENSE)
[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20A%20Coffee-support-yellow.svg?logo=buy-me-a-coffee)](https://buymeacoffee.com/trolent)

Intégration personnalisée (custom component, compatible HACS) pour les clients
**Engie Particuliers (France)**. Elle expose dans Home Assistant le **prix du
kWh**, l'**abonnement** et la **consommation** de votre contrat, en réutilisant
l'API mobile officielle de l'application Engie.

> ⚠️ **Non officiel.** Projet personnel, non affilié à Engie. Basé sur le reverse
> de l'app Android `com.engie.particuliers` (voir [`docs/API.md`](docs/API.md)).
> Engie peut changer son API sans préavis. Utilisez-le pour votre propre compte.

## Ce que ça expose

Pour chaque énergie choisie (**électricité** et/ou **gaz**, au moment de la
configuration ou ensuite via **Configurer** sur l'intégration) :

- prix du kWh TTC (électricité : prix du contrat ; gaz : prix moyen du dernier mois facturé)
- abonnement TTC du dernier mois
- consommation du dernier mois (kWh)
- coût TTC du dernier mois (€)

Le prix peut ensuite servir dans le **tableau de bord Énergie** de HA.

## Installation

### Via HACS (dépôt personnalisé)

1. HACS → Intégrations → menu ⋮ → **Dépôts personnalisés**.
2. URL : `https://github.com/Timothee-Rolland/ha-engie-particuliers`, catégorie
   **Integration**.
3. Installez « Engie Particuliers », puis redémarrez Home Assistant.

### Manuelle

Copiez `custom_components/engie_particuliers/` dans le dossier
`config/custom_components/` de Home Assistant, puis redémarrez.

## Configuration

**Paramètres → Appareils et services → Ajouter une intégration → Engie
Particuliers**, puis saisissez l'**e-mail** et le **mot de passe** de votre
Espace Client Engie (les mêmes que dans l'application).

Si Engie demande un **code de vérification**, vous choisissez de le recevoir
par **SMS ou par e-mail**, puis vous le saisissez dans l'étape suivante.

Le mot de passe n'est **pas** conservé : l'intégration garde uniquement le
`refresh_token` OAuth et rafraîchit l'accès toute seule. Si la session finit
par expirer, Home Assistant affiche une notification « Reconnexion requise ».

Comment ça marche : même parcours que l'app (API d'authentification Okta
`/api/v1/authn`, puis autorisation OAuth2 PKCE sans navigateur). Voir
[`docs/API.md`](docs/API.md).

## Statut

Version `0.2.0` (connexion e-mail + mot de passe). Le flux d'authentification et les routes sont
confirmés par le reverse de l'app ; **la forme exacte des réponses JSON reste à
valider** sur un vrai compte (le parsing est volontairement souple et les
réponses brutes sont accessibles pour ajuster). Retours bienvenus.

## Sécurité

Aucun identifiant n'est stocké en clair : seul le `refresh_token` OAuth est
conservé par Home Assistant. Ne committez jamais de jetons ou de données
personnelles dans ce dépôt.

## Licence

MIT — voir [`LICENSE`](LICENSE).

## Soutenir le projet

Si l'intégration vous est utile, vous pouvez m'offrir un café :

[![Buy Me A Coffee](https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png)](https://buymeacoffee.com/trolent)
