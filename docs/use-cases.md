# Possible pilot domains

Criteria: good raw data available, a feedback loop against reality,
a manageable ontology, own interest.

| Domain | Raw data | Feedback loop | Remark |
|---|---|---|---|
| Agent memory for software work | Episodes, tests, code, tickets | Tests, build, deployment | Usable immediately, own data, formally easy to check |
| Infrastructure/operations | Metrics, logs, incidents, configurations | Monitoring shows whether a claim holds | Close to the weather pattern: measurement series, layers, live query |
| Materials research | Public materials databases | Experiments, simulations | Example in `examples/`; needs a domain partner |
| Structural biology | Protein Data Bank | Structure determination | Excellent data, very domain-specific |
| Climate/earth observation | Copernicus, NOAA | Follow-up measurements | Pattern known, domain knowledge missing |

Recommendation for discussion: start with agent memory or
infrastructure/operations. Both have their own raw data and a hard
feedback loop, and need no external domain partner. Scientific domains
after that.
