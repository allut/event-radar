"""Structured log event names and statuses (the Axiom record shape)."""

# "color_message" is uvicorn's own `extra=` on its startup/shutdown lines — kept
# reserved so it doesn't leak into the curated shipped schema.

# Structured log `event` field values (shipped as a first-class JSON key via
# `extra={"event": ...}`) — each keys an Axiom monitor or triage query.
LOG_EVENT_JOB_RUN = "job_run"  # scheduled-job completion/failure telemetry
LOG_EVENT_RATE_LIMIT_BLOCK = "rate_limit_block"  # own per-IP 429 rejection
LOG_EVENT_LLM_DEGRADED = "llm_degraded"  # provider chain exhausted / backlog deferred
LOG_EVENT_AUTH_FAILED = "auth_failed"  # magic-link / admin auth reject
LOG_EVENT_WEBHOOK_REJECTED = "webhook_rejected"  # inbound-mail signature / body reject
LOG_EVENT_EMAIL_SEND_FAILED = "email_send_failed"  # Resend magic-link / digest failure
LOG_EVENT_CONTACT_HONEYPOT = (
    "contact_honeypot_block"  # contact-form honeypot field tripped
)
LOG_EVENT_HOST_REJECTED = "host_rejected"  # HostCheckMiddleware Host-header reject
LOG_EVENT_REPORT_SUBMITTED = "report_submitted"  # POST /reports success
LOG_EVENT_ADMIN_ACTION = "admin_action"  # /admin/auth/* login/logout (issue #154)
# Global (not per-IP) daily unverified-account-creation budget crossed — see
# routers/utils/auth.py::record_unverified_account_creation (OWASP audit F10).
LOG_EVENT_UNVERIFIED_ACCOUNT_BUDGET_EXCEEDED = "unverified_account_budget_exceeded"
# promotions/counters.py::first_ref_hit's per-day set hit
# PROMOTION_REF_SEEN_MAX_ENTRIES — ?ref= opens stop counting until midnight.
LOG_EVENT_PROMOTION_REF_SEEN_FULL = "promotion_ref_seen_full"
# Google sign-in — carries `track`/`outcome` (see GOOGLE_SIGNIN_OUTCOME_*).
LOG_EVENT_GOOGLE_SIGNIN = "google_signin"
# Network/5xx failure talking to Google (token exchange or JWKS fetch) — distinct
# from auth_failed, which is a caller-side/verification rejection, not an
# upstream-degradation signal.
LOG_EVENT_GOOGLE_SIGNIN_DEGRADED = "google_signin_degraded"
LOG_EVENT_IDENTITY_LINKED = "identity_linked"  # provider identity row created
# DELETE .../profile/identities/{provider} or .../users/me/identities/{provider}
LOG_EVENT_IDENTITY_UNLINKED = "identity_unlinked"
LOG_EVENT_SCHEMA_DRIFT = (
    "schema_drift"  # boot-time alembic-head mismatch (see ERROR_SCHEMA_DRIFT)
)

# GET /explore scored path: the candidate query overflowed BROWSE_RELEVANCE_CEILING
# (carries `ceiling`), so only the soonest events were ranked.
LOG_EVENT_EXPLORE_CEILING_OVERFLOW = "explore_ceiling_overflow"

# One source's ingest keeps failing (carries `source`, the slug). Hourly ingest
# catches it and still reports job_run ok, so the "Scheduled job failed" monitor
# matches this event too (#675). INGEST_FAILURE_ALERT_STREAK says when it is logged.
LOG_EVENT_INGEST_SOURCE_FAILED = "ingest_source_failed"
# Any other failed run of a source (carries `source`). No monitor matches it (#746).
LOG_EVENT_INGEST_RUN_FAILED = "ingest_run_failed"

# A scheduled job caught failures on at least half its items, or found events stuck
# unclassified (app/llm/unclassified.py), and still reported job_run ok (carries
# `job`, `failed`, `attempted`, and `host` for a per-site job). The "Scheduled job
# failed" monitor matches it too (#733).
LOG_EVENT_JOB_DEGRADED = "job_degraded"

# Runtime config rows that need an admin (each carries `key`, never the value, and is
# logged once while the problem lasts). The "Scheduled job failed" monitor matches the invalid one.
LOG_EVENT_RUNTIME_VALUE_INVALID = "runtime_value_invalid"
LOG_EVENT_RUNTIME_VALUE_STALE = "runtime_value_stale"
LOG_EVENT_RUNTIME_VALUE_ORPHANED = "runtime_value_orphaned"

# `status` field values for LOG_EVENT_JOB_RUN.
LOG_STATUS_OK = "ok"
LOG_STATUS_ERROR = "error"
