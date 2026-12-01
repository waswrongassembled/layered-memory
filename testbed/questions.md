# Acceptance questions M4 (testbed phase 7)

Ten fixed questions, answered only through the MCP tools (reader role,
project scope `project:testbed-agent`). Each answer names values and
revision IDs; `testbed/mcp_acceptance.py` checks that these match
`provenance()` (owner view).

| # | Question | Tool calls |
|---|---|---|
| 1 | How many inhabitants did Vienna have in 2025, and where does the value come from? | `query_claims(place.population, Q1741, {point_in_time: 2025})`, `get_provenance` |
| 2 | What is the population density of Paris, and what is it based on? | `query_claims(place.population_density, Q90)`, `get_provenance` |
| 3 | Which capital was the largest in 2020 according to the ranking? | `query_claims(place.population_ranking, conditions {year: 2020})`, `get_provenance` |
| 4 | How fast does Berlin grow per year, and over which period? | `query_claims(place.population_growth, Q64)`, `get_provenance` |
| 5 | How large is the area of Prague? | `query_claims(place.area, Q1085)`, `get_provenance` |
| 6 | What is the elevation of Madrid? | `query_claims(place.elevation, Q2807)`, `get_provenance` |
| 7 | Which country does Pristina belong to according to Wikidata? | `query_claims(place.country, Q25270)`, `get_provenance` |
| 8 | Who is the head of government of Lisbon (Wikidata ID)? | `query_claims(place.head_of_government, Q597)`, `get_provenance` |
| 9 | Which population figures are contested, and why? | `query_claims(place.population)`, filter `status = contested`, `get_provenance` of the first |
| 10 | How often did Berlin's population figure change in 2022? | `query_claims(place.population, Q64, {point_in_time: 2022})`, `get_history` |

Note: questions about the state of knowledge at a point in time (`as_of`) are
not meaningful in the testbed, because `recorded_at` is the replay time, not
the Wikidata time (review A6, no bitemporal query).
