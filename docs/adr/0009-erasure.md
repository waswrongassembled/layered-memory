# ADR-0009: Erasability in the immutable log

Status: proposed. Check legal details per application.

## Decision
- Observations with personal content (mainly episodes) store the content
  encrypted with their own data key (`data_key_id`).
  The key lives in the keystore, not in the database.
- Erasing = destroy the key (crypto-shredding) + set dependent versions to
  `retracted` via the graph + rebuild caches.
- Personal data never belongs in the `public` scope and never in weights.
- Public measurements and sources may be stored unencrypted.
