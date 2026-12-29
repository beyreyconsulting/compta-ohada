# Journal des versions

## 0.3.1 — 2026-12-29

- **Règlements bien plus rapides sur une grosse base.** Le temps ne grandit
  plus avec le nombre d'écritures. Le noyau ne relit plus tous les lettrages,
  toutes les lignes d'un compte ni toutes les écritures à chaque règlement,
  avoir, annulation ou contre-passation. Mêmes lettrages, mêmes empreintes.
- Aucune migration : les index existants suffisent, avec ou sans `ANALYZE`.

## 0.3.0 — 2026-10-21

- `comptabiliser_avoir_client(AvoirClient)` : avoir sur vente — retour
  (ventes de marchandises au débit) ou remise après coup (7019), TVA
  collectée contre-passée, client crédité ; remboursements en trésorerie
  rattachés à la vente. Idempotent et contre-passable.
- Le lettrage d'une vente considère ses acomptes, avoirs et remboursements
  (`TYPES_DOCUMENT_VENTE`) : un ticket soldé en partie par avoir est lettré.

## 0.2.0 — 2026-10-13

- **Devises** : factures et règlements en devise, cours par date (parité EUR
  installée d'office), écarts de change réalisés 656/756, réévaluation des
  créances, dettes et trésoreries en devise (478/479, 676/776), provision pour
  perte de change (194, 697/797), réévaluation automatique à la clôture,
  à-nouveaux par tiers ET par devise, extourne des écarts de conversion.
- **Immobilisations** : fiches, plans linéaire et dégressif, dotations
  automatiques idempotentes, cession, mise au rebut, reprise d'existant,
  tableau des immobilisations, alerte de dotations oubliées à la clôture.
- **Système minimal de trésorerie** : seuils art. 13 AUDCIF, bilan et compte
  de résultat SMT, livre des recettes et dépenses.
- **Analytique** : sections par axe, résultat analytique.
- **Exports** Excel et PDF de tous les états.
- Règlement d'une facture en devise refusé s'il est saisi dans une autre
  devise (évite un écart de change fictif à la clôture).
- Migration Alembic `compta_0002` ; empreintes 0.1.0 inchangées.

## 0.1.0 — 2026-10-12

Première version : plan SYSCOHADA révisé, grand livre en partie double
append-only, journaux, brouillard, numérotation par poste, chaîne d'empreintes,
contre-passation, lettrage, verrouillage, événements métier (vente, achat,
règlements, dépense, recette, virement, écart de caisse, acompte, paie,
inventaire), TVA, états (balance, grand livre, journaux, tiers, balance âgée),
bilan, compte de résultat, tableau des flux de trésorerie, clôture et
affectation du résultat, intégration synchronisation, migration Alembic.
