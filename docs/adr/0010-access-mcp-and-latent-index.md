# ADR-0010: Access via MCP, latent index as a per-model cache

Status: proposed

## Context
The goal was to get rid of the text detour at retrieval. A standardised
vector space for all models does not exist; latent representations are
model-specific and hard to inspect.

## Decision
- The readable, structured layer (L0…Ln) is canonical.
- Stage 1: access via MCP with typed queries (term, conditions, point in
  time) and structured answers. This is model-independent, usable right away
  and removes most of the interpretation errors.
- Stage 2: one latent index per model (`latent_index`), computed from the
  canonical layer, with a fingerprint. On a model change, rebuild it, learn
  nothing anew.
- Stage 3 (research): access from within the model's layers. Requires
  training the model, does not change the schema.
