"""LLM router: providers, task names, token/batch limits, classify fallbacks, venue extraction, newsletter extraction."""

# LLM
LLM_MAX_PROMPT_CHARS = 1200  # cap on event text passed to classification prompt
IMPORTANT_INFO_MAX_CHARS = 1200  # cap on Piletilevi "important info" text in the prompt
PRICE_CONTEXT_MAX_CHARS = 700  # cap on the price-lines digest passed to the prompt
# Cap on each raw text scanned for price lines — bounds request-path work on a
# 30k-char organizer description (OWASP audit M-4).
PRICE_CONTEXT_INPUT_MAX_CHARS = 20_000

LLM_DEDUP_CONFIDENCE_THRESHOLD: float = (
    0.7  # minimum confidence to accept LLM same=true verdict
)
LLM_CLASSIFY_BATCH_SIZE = 30  # max events processed per classify_pending run
LLM_REQUEST_TIMEOUT_SECONDS: float = 30.0
# OpenAI-compatible ``finish_reason`` for a completion cut off at max_tokens.
LLM_FINISH_REASON_LENGTH = "length"
# Groq's error code in JSON mode, and how its `failed_generation` starts when max_tokens
# cut the answer off. It is empty when the reasoning alone used them all.
GROQ_ERROR_NO_JSON = "json_validate_failed"
GROQ_CUT_OFF_PREFIX = "max completion tokens reached"
# llm_calls.failure_reason values.
LLM_FAILURE_RATE_LIMITED = "rate_limited"
LLM_FAILURE_TRUNCATED = "truncated"
LLM_FAILURE_PARSE_ERROR = "parse_error"
LLM_FAILURE_HTTP_ERROR = "http_error"
LLM_FAILURE_NETWORK_ERROR = "network_error"
LLM_FAILURE_BAD_SHAPE = "bad_shape"
# scripts/llm_calls_stats.py: env var holding the read-only prod DB URL, and default window.
LLM_STATS_DATABASE_URL_ENV = "LLM_STATS_DATABASE_URL"
LLM_STATS_DEFAULT_DAYS = 7
LLM_STATS_PEAK_MINUTES_SHOWN = 5  # busiest-minute rows printed by the stats script
# Leading and trailing chars of an unparseable response kept in the failure log.
LLM_LOG_CONTENT_EXCERPT_CHARS = 120
# scripts/llm_provider_probe.py: response headers kept (lowercase substrings),
# where a separate reasoning answer lands, and how much of an error body to print.
LLM_PROBE_LIMIT_HEADER_MARKERS: tuple[str, ...] = ("ratelimit", "retry-after")
LLM_PROBE_REASONING_FIELDS: tuple[str, ...] = ("reasoning_content", "reasoning")
LLM_PROBE_BODY_EXCERPT_CHARS = 300
LLM_BATCH_FANOUT_CONCURRENCY = (
    5  # bounded in-flight LLM calls for classify/dedup/venue-extract batches
)

LLM_DEDUP_TITLE_MAX_LEN = 200
LLM_DEDUP_VENUE_MAX_LEN = 100
# llm_calls.task label for the dedup tiebreaker LLM call — shared by the fresh-call
# site and the cache-prefetch query so they can never drift out of sync.
LLM_TASK_DEDUP = "dedup"
# Bounds fresh (cache-miss) network calls per pass — bounds DB session lifetime
# against a slow or rate-limited fallback provider. Cache hits are cheap
# indexed lookups and are NOT counted against this cap; see llm_tiebreaker.py.
LLM_DEDUP_MAX_FRESH_LLM_CALLS_PER_PASS = 100
# Chunk size for the bulk llm_calls prefetch IN-list, to bound query size.
LLM_DEDUP_HASH_QUERY_CHUNK_SIZE = 500

# Backlog drain: when a periodic LLM job (dedup / classify) finishes a pass with
# work still undone, re-run it on this short interval instead of waiting for the
# next LLM_PASS_HOURS run. Bounded by a pass cap so a provider outage can't spin forever.
LLM_BACKLOG_RETRY_SECONDS = 900  # 15 min between drain passes
LLM_BACKLOG_MAX_DRAIN_PASSES = 12  # then defer to the next LLM_PASS_HOURS run

LLM_CLASSIFY_WHY_GO_MAX_BULLETS = 3
# Per-bullet cap and scrub for LLM "why go" text that ships verbatim in the
# digest (OWASP audit L-5): URLs/emails are stripped, an explicit bullet is
# dropped.
LLM_CLASSIFY_WHY_GO_BULLET_MAX_CHARS = 200
LLM_OUTPUT_URL_OR_EMAIL_RE = r"(?:https?://|www\.)\S+|\S+@\S+\.\S+"
LLM_CLASSIFY_LANGUAGE_CODE_MAX_LEN = 5

LLM_CLASSIFY_VENUE_FALLBACK = "unknown"
LLM_CLASSIFY_DESC_FALLBACK = "(no description)"
LLM_CLASSIFY_PRICE_HINT_FALLBACK = "not stated"
LLM_CLASSIFY_IMPORTANT_INFO_FALLBACK = "(none)"
LLM_CLASSIFY_PRICE_CONTEXT_FALLBACK = "(none)"
LLM_CLASSIFY_EXPLICIT_DEFAULT = False
# llm_calls.task label for the stand-alone Promotion restriction assessment
# (organizer edits and the launch backfill).
LLM_TASK_PROMOTION_RESTRICTION = "promo_restriction"
LLM_CLASSIFY_NON_EVENT_DEFAULT = False
LLM_CLASSIFY_IN_TARGET_CITY_DEFAULT = True
LLM_CLASSIFY_HAS_FREE_TIER_DEFAULT = False
# Tolerance (EUR) for matching an LLM-reported price against amounts literally
# present in price_hint/price_context — guards against float round-trip noise
# while still rejecting a genuinely invented number.
LLM_CLASSIFY_PRICE_MATCH_TOLERANCE = 0.01
# llm_calls.task label for the classification LLM call.
LLM_TASK_CLASSIFY = "classify"
# llm_calls.task label for a provider dry run's classify calls (app/llm/provider_dry_run.py).
# Its answers come from draft settings, so no cache lookup returns them.
LLM_TASK_PROVIDER_DRY_RUN = "provider_dry_run"

# Venue address extraction — LLM pass that mines street addresses out of venue_name
# into venue_address so the event becomes geocodable.
LLM_TASK_VENUE_EXTRACT = "venue_extract"
# et/en direction markers that flag a venue_name as likely containing an address or
# being a pure direction phrase rather than a real venue name.
VENUE_NAME_DIRECTION_KEYWORDS: frozenset[str] = frozenset({
    "algus",
    "kõrval",
    "asuv",
    "ees",
    "vastas",
    "juures",
    "taga",
    "meeting point",
    "in front of",
    "next to",
    "near",
})
# A venue_name longer than this is treated as suspect (direction phrases run long).
VENUE_NAME_SUSPECT_MAX_LEN = 40
# Fresh (cache-miss) LLM call budget per geocode run for venue extraction.
VENUE_EXTRACT_MAX_FRESH_LLM_CALLS_PER_RUN = 50
# Max chars of venue_name fed into the extraction prompt.
VENUE_NAME_PROMPT_MAX_CHARS = 200


# Newsletter inbound email extraction
LLM_TASK_NEWSLETTER = "newsletter_extract"

NEWSLETTER_SUBJECT_MAX_LEN = 200
NEWSLETTER_BODY_MAX_LEN = 1500

LLM_PROVIDER_GROQ = "groq"
LLM_PROVIDER_CLOUDFLARE = "cloudflare"
# Every LLM provider the repo knows, by name, and how to reach it. Which ones are
# tried, in what order and with which model are runtime values:
# app/runtime_config/llm.py.
LLM_PROVIDERS: dict[str, dict[str, str]] = {
    LLM_PROVIDER_GROQ: {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "key_attr": "GROQ_API_KEY",
    },
    LLM_PROVIDER_CLOUDFLARE: {
        "label": "Cloudflare Workers AI",
        # Base URL embeds the account id, so it comes from settings, not a literal here.
        "base_url_attr": "CLOUDFLARE_WORKERS_AI_BASE_URL",
        "key_attr": "CLOUDFLARE_WORKERS_AI_API_KEY",
    },
}
# The most an admin may let one answer cost. Groq's free tier allows 8,000 tokens a
# minute and counts max_tokens against it, so it would refuse any larger call.
LLM_MAX_TOKENS_CEILING = 8000
LLM_REASONING_EFFORTS: tuple[str, ...] = ("low", "medium", "high")
LLM_PROVIDER_MAX_CHARS = 20
LLM_MODEL_MAX_CHARS = 100
# A "{provider}/{model}" label, as llm_json returns it.
LLM_MODEL_LABEL_MAX_CHARS = LLM_PROVIDER_MAX_CHARS + 1 + LLM_MODEL_MAX_CHARS

# An event whose suspect venue_name the LLM resolved to "no address" is not
# re-offered to the venue-extract pass until this window passes
# (events.venue_extract_attempted_at). Without it such rows requalify every run
# and, once GEOCODE_MAX_PER_RUN of them exist, starve newer candidates.
VENUE_EXTRACT_RETRY_INTERVAL_DAYS = 7

# A prompt dry run (app/llm/prompt_dry_run.py) looks through this many of a task's
# newest answers and stored inputs for its samples.
LLM_DRY_RUN_SCAN_ROWS = 300
LLM_DRY_RUN_SCAN_INPUTS = 200
LLM_DRY_RUN_SCAN_PAIRS = 5000
# A listing is stored again on every crawl, so this holds every listing still online.
LLM_DRY_RUN_RAW_EVENT_DAYS = 1
# The prompts an admin saved before, newest first, that may have produced an answer.
LLM_DRY_RUN_PAST_PROMPTS = 10
LLM_DRY_RUN_ERROR_REJECTED = "The answer can’t be read: {reason}"
LLM_DRY_RUN_ERROR_NO_CATEGORY = "The answer names no known category"
LLM_DRY_RUN_ERROR_UNEXPECTED = "The run failed; see server logs."

# How long the samples of a provider dry run (app/llm/provider_dry_run.py) may take in
# all, waits for a rate limit included. The admin's request stays open meanwhile.
LLM_DRY_RUN_MAX_SECONDS = 90.0
# For the question about the model that follows them.
LLM_DRY_RUN_FACTS_TIMEOUT_SECONDS = 5.0
LLM_DRY_RUN_ERROR_OUT_OF_TIME = "The run ran out of time before this answer came"
# Groq sends these with every answer. It counts requests by day and tokens by minute.
GROQ_UNIT_REQUESTS = "requests"
GROQ_UNIT_TOKENS = "tokens"
GROQ_LIMIT_UNITS = (GROQ_UNIT_REQUESTS, GROQ_UNIT_TOKENS)
GROQ_LIMIT_HEADER = "x-ratelimit-limit-{unit}"
GROQ_REMAINING_HEADER = "x-ratelimit-remaining-{unit}"
