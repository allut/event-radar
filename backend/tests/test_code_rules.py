"""Drift guards for code quality rules that ruff can't express.

Each check scans source text, an AST or a config file, so it needs no database.
"""

import ast
import importlib
import io
import pkgutil
import re
import tokenize
import tomllib
from pathlib import Path

from app import models
from app.constants.claims import CLAIM_TOKEN_BYTE_LENGTH, CLAIM_TOKEN_PREFIX
from app.db import Base
from tests.source_files import files_under, parse_files, read_files

APP_DIR = Path(__file__).resolve().parents[1] / "app"
TESTS_DIR = Path(__file__).resolve().parent
GITLEAKS_CONFIG = APP_DIR.parents[1] / ".gitleaks.toml"


def _app_modules() -> list[Path]:
    return [
        path
        for path in files_under(APP_DIR)
        if path.suffix == ".py" and "_generated" not in path.parts
    ]


def _rel(path: Path) -> str:
    return path.relative_to(APP_DIR.parent).as_posix()


def test_resend_client_built_in_one_place() -> None:
    """Every Resend sender opens its client through `resend_http_client()`.

    A second factory or an inline `httpx.AsyncClient(timeout=RESEND_TIMEOUT_SECONDS)`
    is the same helper with two homes.
    """
    allowed = {"app/email/resend.py", "app/constants/email.py"}
    hits = [
        _rel(path)
        for path, source in read_files(_app_modules()).items()
        if b"RESEND_TIMEOUT_SECONDS" in source and _rel(path) not in allowed
    ]
    assert hits == []


def _call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def test_failed_sends_are_tagged() -> None:
    """A handler that catches a failed `send_*` call logs LOG_EVENT_EMAIL_SEND_FAILED.

    `send_resend_email` tags an error answer itself, but a timeout or a refused
    connection raises, so an untagged handler hides it from the Axiom queries.
    """
    untagged = []
    for path, tree in parse_files(_app_modules(), (b"send_",)).items():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Try) or not any(
                isinstance(call, ast.Await)
                and isinstance(call.value, ast.Call)
                and (_call_name(call.value) or "").startswith("send_")
                for stmt in node.body
                for call in ast.walk(stmt)
            ):
                continue
            for handler in node.handlers:
                names = {n.id for n in ast.walk(handler) if isinstance(n, ast.Name)}
                if "log" in names and "LOG_EVENT_EMAIL_SEND_FAILED" not in names:
                    untagged.append(f"{_rel(path)}:{handler.lineno}")
    assert untagged == []


def test_no_logger_is_unused() -> None:
    """A module that creates a logger logs something with it."""
    unused = []
    for path, tree in parse_files(_app_modules(), (b"getLogger",)).items():
        used = {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
        }
        unused += [
            f"{_rel(path)}:{node.lineno}"
            for node in tree.body
            if isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Call)
            and _call_name(node.value) == "getLogger"
            and not used & {t.id for t in node.targets if isinstance(t, ast.Name)}
        ]
    assert unused == []


def test_gather_returns_exceptions() -> None:
    """Every `asyncio.gather` passes `return_exceptions=True`.

    Without it the first failure reaches the caller while the other tasks run on,
    and their results are lost.
    """
    hits = [
        f"{_rel(path)}:{node.lineno}"
        for path, tree in parse_files(_app_modules(), (b"gather",)).items()
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and _call_name(node) == "gather"
        and not any(
            kw.arg == "return_exceptions"
            and isinstance(kw.value, ast.Constant)
            and kw.value.value is True
            for kw in node.keywords
        )
    ]
    assert hits == []


def test_midnight_comes_from_tallinn_day_start() -> None:
    """`tallinn_day_start()` is the one place that turns an instant into midnight.

    A hand-written `.replace(hour=0, ...)` is easy to run on a UTC datetime, which
    gives the wrong day for the hours the two calendars differ.
    """
    hits = [
        f"{_rel(path)}:{node.lineno}"
        for path, tree in parse_files(_app_modules(), (b"hour=0",)).items()
        if _rel(path) != "app/tallinn_time.py"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and _call_name(node) == "replace"
        and any(
            kw.arg == "hour"
            and isinstance(kw.value, ast.Constant)
            and kw.value.value == 0
            for kw in node.keywords
        )
    ]
    assert hits == []


def test_llm_calls_pass_a_prefetched_cache() -> None:
    """An `llm_json`/`llm_json_or_none` call names `prefetched_cache=`.

    Without it `llm_json` runs its own cache SELECT on the caller's session, and
    a fan-out of those under `asyncio.gather` shares one `AsyncSession`, which
    refuses concurrent queries. Build the map with `prefetch_llm_cache()` first.
    The allowlist holds callers that make a single call per request, never fanned out.
    """
    single_call = {"app/llm/router.py", "app/llm/newsletter_extractor.py"}
    hits = [
        f"{_rel(path)}:{node.lineno}"
        for path, tree in parse_files(_app_modules(), (b"llm_json",)).items()
        if _rel(path) not in single_call
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and _call_name(node) in {"llm_json", "llm_json_or_none"}
        and all(kw.arg != "prefetched_cache" for kw in node.keywords)
    ]
    assert hits == []


def test_response_bodies_are_read_through_the_shared_helpers() -> None:
    """A response's JSON is read by `read_json()` or `read_json_object()`.

    A bare `.json()` raises a ValueError that `except httpx.HTTPError` misses, so one
    HTML page sent with a 200 ended a whole batch.
    """
    helper = "app/ingestion/http_client.py"
    hits = [
        f"{_rel(path)}:{node.lineno}"
        for path, tree in parse_files(_app_modules(), (b"json",)).items()
        if _rel(path) != helper
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "json"
    ]
    assert hits == []


def _fakes_a_response(node: ast.AST) -> bool:
    """`resp.json = ...`, `resp.json.return_value = ...`, `MagicMock(json=...)`, or an
    `HTTPStatusError` built by hand."""
    if isinstance(node, ast.Assign):
        for target in node.targets:
            if (
                isinstance(target, ast.Attribute)
                and target.attr in {"return_value", "side_effect"}
                and isinstance(target.value, ast.Attribute)
            ):
                target = target.value
            if isinstance(target, ast.Attribute) and target.attr == "json":
                return True
    if isinstance(node, ast.Call):
        name = _call_name(node)
        return name == "HTTPStatusError" or (
            name in {"AsyncMock", "MagicMock", "Mock"}
            and any(kw.arg == "json" for kw in node.keywords)
        )
    return False


def test_tests_build_real_http_responses() -> None:
    """A response whose JSON is read is a real `httpx.Response`, and
    tests/http_responses.py builds every `HTTPStatusError`.

    A mock's `.json()` answers whatever the test says, so the suite stayed green while
    a real error body could not be read (#674) and while an HTML page sent with a 200
    stopped the LLM chain (#747).
    """
    test_files = [path for path in files_under(TESTS_DIR) if path.suffix == ".py"]
    hits = [
        f"{path.relative_to(TESTS_DIR).as_posix()}:{node.lineno}"
        for path, tree in parse_files(test_files, (b"json", b"HTTPStatusError")).items()
        if path != TESTS_DIR / "http_responses.py"
        for node in ast.walk(tree)
        if _fakes_a_response(node)
    ]
    assert hits == [], "use json_response() or http_status_error()"


def _columns_by_model() -> dict[str, set[str]]:
    for module in pkgutil.iter_modules(models.__path__):
        importlib.import_module(f"{models.__name__}.{module.name}")
    return {
        mapper.class_.__name__: {attr.key for attr in mapper.column_attrs}
        for mapper in Base.registry.mappers
    }


def _written_model(values_call: ast.Call) -> str | None:
    """`Event` in `update(Event).where(...).values(...)`, else None."""
    node: ast.expr = values_call.func
    while isinstance(node, ast.Attribute) and isinstance(node.value, ast.Call):
        call = node.value
        if _call_name(call) in {"insert", "pg_insert", "update"} and call.args:
            model = call.args[0]
            return model.id if isinstance(model, ast.Name) else None
        node = call.func
    return None


def test_inserts_and_updates_name_real_columns() -> None:
    """Each keyword of `insert(Model).values(...)` or `update(Model)...values(...)`
    is a column of that model.

    mypy can't see these names, and a test with a mocked session never compiles the
    statement, so a write to a dropped column fails only in production. Rows passed
    as a dict or a list aren't checked.
    """
    columns = _columns_by_model()
    checked = 0
    hits = []
    scripts = sorted((APP_DIR.parent / "scripts").glob("*.py"))
    for path, tree in parse_files([*_app_modules(), *scripts]).items():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or _call_name(node) != "values":
                continue
            model = _written_model(node)
            if model not in columns:
                continue
            for keyword in node.keywords:
                checked += 1
                if keyword.arg is not None and keyword.arg not in columns[model]:
                    hits.append(f"{_rel(path)}:{keyword.lineno} {model}.{keyword.arg}")
    assert hits == []
    assert checked, "no insert or update was recognised"


_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _awaits_db_in_loops(node: ast.AST, in_loop: bool = False) -> list[int]:
    """Lines of an `await` on `db.<method>(...)`, or on a call taking `db`
    positionally, that run once per item of a loop in the same function. A
    loop's own iterable runs once, so it counts as outside the loop."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        in_loop = False
    lines: list[int] = []
    if in_loop and isinstance(node, ast.Await) and isinstance(node.value, ast.Call):
        func, args = node.value.func, node.value.args
        on_db = (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "db"
        )
        if on_db or any(isinstance(a, ast.Name) and a.id == "db" for a in args):
            lines.append(node.lineno)
    if isinstance(node, (ast.For, ast.AsyncFor)):
        once: list[ast.AST] = [node.iter]
    elif isinstance(node, _COMPREHENSIONS):
        once = [node.generators[0].iter]
    elif isinstance(node, ast.While):
        once = []
    else:
        for child in ast.iter_child_nodes(node):
            lines += _awaits_db_in_loops(child, in_loop)
        return lines
    for child in ast.iter_child_nodes(node):
        if child in once:
            lines += _awaits_db_in_loops(child, in_loop)
        elif isinstance(child, ast.comprehension) and child.iter in once:
            lines += _awaits_db_in_loops(child.iter, in_loop)
            for part in (child.target, *child.ifs):
                lines += _awaits_db_in_loops(part, True)
        else:
            lines += _awaits_db_in_loops(child, True)
    return lines


def test_routers_query_outside_loops() -> None:
    """A router awaits no `db` query, and no helper taking `db`, per loop item.

    A request's query count stays fixed whatever the row count: load with one
    `WHERE col IN (...)` before the loop and look rows up in a dict inside it.
    """
    hits = [
        f"{_rel(path)}:{line}"
        for path, tree in parse_files(
            sorted((APP_DIR / "routers").glob("*.py"))
        ).items()
        for line in _awaits_db_in_loops(tree)
    ]
    assert hits == []


def _is_str_literal(node: ast.expr) -> bool:
    return isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.Constant) and isinstance(node.value, str)
    )


def test_routers_name_their_limits_and_error_details() -> None:
    """A length bound or error detail in a router is a constant first.

    An int-literal `max_length`/`min_length` above 1 drifts from its sibling
    fields, and a literal `HTTPException` detail from the `ERROR_*` constants.
    """
    hits: list[str] = []
    for path, tree in parse_files(sorted((APP_DIR / "routers").glob("*.py"))).items():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            where = f"{_rel(path)}:{node.lineno}"
            if name in {"Field", "Query", "Path", "Body", "Form"}:
                hits.extend(
                    f"{where} {name}({kw.arg}={kw.value.value})"
                    for kw in node.keywords
                    if kw.arg in {"max_length", "min_length"}
                    and isinstance(kw.value, ast.Constant)
                    and isinstance(kw.value.value, int)
                    and kw.value.value > 1
                )
            elif name == "HTTPException":
                details = [kw.value for kw in node.keywords if kw.arg == "detail"]
                details += node.args[1:2]
                if any(_is_str_literal(d) for d in details):
                    hits.append(f"{where} HTTPException(detail=<literal>)")
    assert hits == []


# Test files that built their own API client before `router_client` existed. Drop a
# file once it uses that, or when its last own client goes.
_OWN_API_CLIENT = {
    "promotions/conftest.py",
    "promotions/test_checkout.py",
    "promotions/test_counters.py",
    "promotions/test_daily5_feed.py",
    "promotions/test_organizer_requests.py",
    "promotions/test_restriction.py",
    "promotions/test_stripe_webhook.py",
    "routers/test_admin_auth.py",
    "routers/test_admin_claims.py",
    "routers/test_admin_dedup_groups.py",
    "routers/test_admin_event_detail.py",
    "routers/test_admin_job_triggers.py",
    "routers/test_admin_jobs.py",
    "routers/test_admin_lockout.py",
    "routers/test_admin_overview.py",
    "routers/test_admin_reports.py",
    "routers/test_admin_reports_audit.py",
    "routers/test_admin_runtime_config.py",
    "routers/test_admin_single_flight.py",
    "routers/test_admin_submissions.py",
    "routers/test_admin_submissions_audit.py",
    "routers/test_browse_query_length.py",
    "routers/test_organizer_events.py",
    "routers/test_public.py",
    "routers/test_webhooks.py",
    "runtime_config/test_store_states.py",
    "test_csrf_middleware.py",
    "test_middleware.py",
    "test_rate_limit.py",
}


def test_new_tests_share_one_api_client() -> None:
    """A test reaches its routers through `router_client` in tests/conftest.py.

    Hand-built apps are near copies that drift. Allowlist a new file only when it
    tests what the helper leaves out, such as middleware.
    """
    test_files = [path for path in files_under(TESTS_DIR) if path.suffix == ".py"]
    own = {
        path.relative_to(TESTS_DIR).as_posix()
        for path, tree in parse_files(test_files, (b"ASGITransport",)).items()
        if path != TESTS_DIR / "conftest.py"
        and any(
            isinstance(node, ast.Call) and _call_name(node) == "ASGITransport"
            for node in ast.walk(tree)
        )
    }
    assert sorted(own - _OWN_API_CLIENT) == []
    assert sorted(_OWN_API_CLIENT - own) == [], "no longer builds one; drop it"


# A wall-clock time ("04:30"), a Tallinn UTC offset name ("EET", "EEST"), or a
# count of time or runs in digits or words ("2 days", "three hours", "8 runs").
_SCHEDULE_VALUE_IN_COMMENT = re.compile(
    r"\b(?:[01]?\d|2[0-3]):[0-5]\d\b|\bEES?T\b"
    r"|\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
    r" (?:days?|hours?|minutes?|runs?|passes)\b",
    re.IGNORECASE,
)


def test_schedule_comments_name_constants_not_values() -> None:
    """A schedule comment names a constant (`REFETCH_HOUR`), never its value.

    The value goes stale when the constant changes, and "EET" is the winter offset only.
    The Scheduled Jobs table in docs/backend-ops.md is the one written copy.
    """
    hits = []
    for rel in ("app/scheduler.py", "app/constants/jobs.py"):
        source = (APP_DIR.parent / rel).read_text(encoding="utf-8")
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT and _SCHEDULE_VALUE_IN_COMMENT.search(
                tok.string
            ):
                hits.append(f"{rel}:{tok.start[0]}: {tok.string.strip()}")
    assert hits == []


def test_secret_scan_exemptions_stay_narrow() -> None:
    """Each `.gitleaks.toml` exemption names a path and a whole value, both required.

    A looser one, a global allowlist or a disabled rule would let a real secret
    through both the pre-commit hook and CI.
    """
    config = tomllib.loads(GITLEAKS_CONFIG.read_text(encoding="utf-8"))
    assert config["extend"] == {"useDefault": True}
    assert not config.keys() & {"allowlist", "allowlists"}

    real_token = CLAIM_TOKEN_PREFIX + "a1" * CLAIM_TOKEN_BYTE_LENGTH
    hits = []
    for rule in config["rules"]:
        # Any other key would redefine the default rule rather than exempt from it.
        if rule.keys() != {"id", "allowlists"}:
            hits.append(f"{rule['id']}: sets {sorted(rule.keys())}")
        for entry in rule.get("allowlists", []):
            where = f"{rule['id']}: {entry.get('description')}"
            paths, regexes = entry.get("paths", []), entry.get("regexes", [])
            if entry.get("condition") != "AND" or not paths or not regexes:
                hits.append(f"{where}: needs paths AND regexes")
            hits += [f"{where}: unanchored path {p}" for p in paths if p[0] != "^"]
            hits += [
                f"{where}: regex must match the whole value {r}"
                for r in regexes
                if not (r.startswith("^") and r.endswith("$"))
            ]
            if any(re.search(r, real_token) for r in regexes):
                hits.append(f"{where}: exempts a real claim token")
    assert hits == []
