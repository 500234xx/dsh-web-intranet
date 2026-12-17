## MODIFIED Requirements

### Requirement: Pure-Percentage Context Compaction and Window Propagation
The platform SHALL derive each logical tier's `contextWindow` from bound physical nodes (or cycle-safe `fallbackTier` chains), derive model `maxTokens` proportionally via `DSH_MODEL_MAX_OUTPUT_RATIO` (default `0.125`), hot-sync both values, configure `compaction-basic` in pure-percentage mode (`headroomTokens: 0`, proportional summary budget), and clamp oversize `max_tokens` at the Open Gateway unless overridden.

#### Scenario: Running an agent loop across small or 128K intranet models
- **WHEN** a logical tier routes to any `8K–1M` model node (such as a `32768`-token `32K` or `131072`-token `128K` intranet model)
- **THEN** the workspace receives both the derived `contextWindow` and proportionally derived `maxTokens` (`4096` for `32K`, `16384` for `128K`), `compaction-basic` scales trigger, retention, and summary output purely by window percentage (`headroomTokens: 0`), and the Open Gateway clamps oversize caller `max_tokens` down to the derived limit unless explicitly overridden by `extra_body` or `default_body`
