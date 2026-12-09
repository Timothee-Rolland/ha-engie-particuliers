# Engie Particuliers pour Home Assistant

Intégration personnalisée (custom component, compatible HACS) pour les clients
**Engie Particuliers (France)**. Elle expose dans Home Assistant le **prix du
kWh**, l'**abonnement** et la **consommation** de votre contrat, en réutilisant
l'API mobile officielle de l'application Engie.

> ⚠️ **Non officiel.** Projet personnel, non affilié à Engie. Basé sur le reverse
> de l'app Android `com.engie.particuliers` (voir [`docs/API.md`](docs/API.md)).
> Engie peut changer son API sans préavis. Utilisez-le pour votre propre compte.

## Ce que ça expose

- `sensor.prix_du_kwh` — prix du kWh (TTC) de votre offre
- `sensor.prix_du_kwh_heures_pleines` / `..._heures_creuses` (si applicable)
- `sensor.abonnement` — montant de l'abonnement
- `sensor.consommation_electrique_dernier_mois` (kWh)
- `sensor.cout_electricite_dernier_mois` (€)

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

Si Engie envoie un **code de vérification** (SMS ou e-mail), l'intégration le
demande dans une seconde étape.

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
