"""Tool registry: in-memory store for discovered tools from upstream MCP servers."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import logging
from collections import Counter
from copy import deepcopy
from typing import TYPE_CHECKING, Any

from opentelemetry import trace
from pydantic import BaseModel, ConfigDict

from fastmcp_gateway.sanitize import (
    DEFAULT_MAX_SCHEMA_DEPTH,
    SchemaValidationError,
    _validate_max_schema_depth,
    sanitize_description,
    validate_input_schema,
    validate_output_schema,
)
from fastmcp_gateway.tool_name import validate_tool_name

if TYPE_CHECKING:
    from fastmcp_gateway.access_policy import AccessPolicy

logger = logging.getLogger(__name__)
_tracer = trace.get_tracer("fastmcp_gateway.registry")

#: Custom key an upstream sets to ``True`` (in a tool's ``annotations`` or
#: ``_meta``) to exempt the tool's results from the output guard.
_RAW_OUTPUT_TRUSTED_KEY = "x-raw-output-trusted"


def compute_schema_digest(tools: list[ToolEntry]) -> str:
    """Compute a SHA-256 digest over the canonical form of a tool set.

    The digest covers the (upstream-visible name, description, inputSchema)
    tuple for every tool in *tools*. It is stable across:

    - Ordering differences (entries are sorted in canonical form).
    - Dictionary-key ordering inside the input schema (``sort_keys=True``).
    - JSON whitespace variations (compact separators).

    The digest is NOT stable across changes to description text or to any
    structural element of the input schema — that is the whole point. Any
    upstream mutation of a tool's contract produces a new digest.

    The canonical tool name uses ``original_name`` when present (the name
    advertised by the upstream) so that a collision-prefix rename in the
    gateway registry does not change the digest. The digest tracks the
    **upstream** contract, not the gateway-side display name.
    """
    triples = [(t.original_name or t.name, t.description, t.input_schema) for t in tools]
    return _digest_from_triples(triples)


def _digest_from_triples(
    triples: list[tuple[str, str, dict[str, Any]]],
) -> str:
    """Internal helper: digest from a list of ``(name, description, schema)`` tuples.

    Shared by :func:`compute_schema_digest` (which takes :class:`ToolEntry`
    instances) and :meth:`ToolRegistry.populate_domain` (which needs to
    compute a candidate digest from raw upstream dicts *before* any state
    mutation). Keeping the canonical serialization in one place ensures
    the two call sites can never drift apart.
    """
    # Serialize each entry to its canonical JSON string first, then sort
    # the resulting strings. Sorting raw dicts raises TypeError on Python
    # 3.x (dicts are not orderable) and sorting by a key function would
    # need a tie-breaker — sorting the JSON strings directly is simpler,
    # deterministic, and Unicode-correct.
    canonical_entries = [
        json.dumps(
            {"n": name, "d": description, "s": schema},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        for name, description, schema in triples
    ]
    canonical_entries.sort()
    payload = "\n".join(canonical_entries)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def infer_group(domain: str, tool_name: str) -> str:
    """Infer a tool's group from its name.

    Two conventions, tried in order:

    1. ``{domain}_{group}_{action}`` — the tool name is prefixed by the
       *registered domain* (the upstream MCP server's name in the
       gateway config), e.g. ``infer_group("apollo",
       "apollo_people_search") -> "people"``. This is the common case
       for hand-registered third-party upstreams where the domain name
       and the tool's own prefix agree.

    2. ``{group}_{action}`` — an ``axon_mcp_server``-convention
       ``ToolGroup`` name, tried when the domain prefix doesn't match
       (or the registered domain is an upstream/server name like
       ``"snowflake_mcp"`` that differs from the tool's own group,
       e.g. ``infer_group("snowflake_mcp", "query_run_query") ->
       "query"``). Any tool name with at least one underscore is
       treated as ``{group}_{action}`` and the first segment becomes
       the group.

    A tool name with no underscore at all (or an empty name) has no
    group to infer and falls back to ``"general"``, e.g.
    ``infer_group("apollo", "search") -> "general"``.
    """
    prefix = f"{domain}_"
    if tool_name.startswith(prefix):
        remainder = tool_name[len(prefix) :]
        parts = remainder.split("_", 1)
        if parts[0]:
            return parts[0]
    parts = tool_name.split("_", 1)
    return parts[0] if len(parts) == 2 and parts[0] else "general"


class ToolEntry(BaseModel):
    """A single tool in the registry."""

    model_config = ConfigDict(frozen=True)

    name: str
    domain: str
    group: str
    description: str
    input_schema: dict[str, Any]
    upstream_url: str
    original_name: str | None = None  # Set when renamed due to collision
    # Opt-in flag for tools that legitimately return prompt-like content
    # (e.g., a prompt-rewriting or instruction-generation service). When
    # ``True``, the gateway-level output guard skips scrubbing this tool's
    # result text. Upstreams declare this with the custom key
    # ``x-raw-output-trusted: true`` in the tool's ``annotations`` or its
    # ``_meta`` at list_tools time; operators may additionally override
    # per-tool via ``GatewayServer(trusted_output_tools={...})``.
    raw_output_trusted: bool = False
    # The tool's DECLARED GRANULAR scope, as the upstream exports it in the
    # additive MCP ``_meta`` key ``axon/requiredScope``. ``None`` when the
    # upstream declares no scope for this tool. Consumers coarsen at check
    # time; this field is never coarsened at populate time.
    required_scope: str | None = None
    # What the tool returns, as the upstream declares it in MCP
    # ``outputSchema``. ``None`` when the upstream declares none or declares
    # one that is not a usable object schema. It describes the result only:
    # nothing validates a result against it, and it is not part of the
    # schema-integrity digest.
    output_schema: dict[str, Any] | None = None


class DomainInfo(BaseModel):
    """Summary information about a domain."""

    model_config = ConfigDict(frozen=True)

    name: str
    description: str
    groups: list[str]
    tool_count: int


class RegistryDiff(BaseModel):
    """Result of a populate/refresh operation, describing what changed.

    The ``schema_digest`` / ``schema_digest_changed`` / ``refused`` fields
    report on per-domain schema-integrity state.  Older callers that
    inspect only ``added`` / ``removed`` / ``tool_count`` are unaffected —
    the new fields default such that the previous behaviour is observable
    unchanged.
    """

    model_config = ConfigDict(frozen=True)

    domain: str
    added: list[str]
    removed: list[str]
    tool_count: int
    schema_digest: str | None = None
    schema_digest_changed: bool = False
    refused: bool = False


class PreparedDomain(BaseModel):
    """Validated, detached candidate; preparation never changes served tools."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    domain: str
    tools: tuple[ToolEntry, ...]
    diff: RegistryDiff
    description: str = ""
    store_digest: bool = False


class ToolRegistry:
    """In-memory tool registry with domain/group organization.

    Stores tool metadata from upstream MCP servers and provides
    lookup, filtering, and search operations.
    """

    def __init__(self) -> None:
        self._tools: dict[str, ToolEntry] = {}
        self._domains: dict[str, dict[str, list[str]]] = {}  # domain -> group -> [tool_names]
        self._domain_descriptions: dict[str, str] = {}
        self._collided_names: set[str] = set()  # original names that had cross-domain collisions
        # Per-domain SHA-256 digest of the last accepted populate payload.
        # Keyed by domain; absent keys indicate "not yet populated" (no
        # baseline established).  ``populate_domain`` compares an incoming
        # payload's candidate digest against this baseline to detect
        # upstream contract mutation between refreshes.
        self._domain_digests: dict[str, str] = {}

    @property
    def tool_count(self) -> int:
        return len(self._tools)

    def register_tool(self, tool: ToolEntry) -> None:
        """Register a single tool, handling name collisions across domains.

        When two domains register tools with the same name, both are
        auto-prefixed with their domain name (``{domain}_{name}``) and
        the original name is preserved in :attr:`ToolEntry.original_name`.

        Upstream names are validated before registration. An unsafe
        name (one that would shadow a Python keyword or builtin inside
        the ``execute_code`` sandbox namespace, contains disallowed
        characters, or exceeds 64 chars) is rejected with a structured
        audit log; the registry is not mutated. Rejection is silent
        (no exception) so a single bad name in a populate batch does
        not abort the other tools from the same upstream.
        """
        reason = validate_tool_name(tool.name)
        if reason is not None:
            logger.warning(
                "Rejected tool registration: domain=%s name=%r reason=%s",
                tool.domain,
                tool.name,
                reason,
            )
            return

        tool = tool.model_copy(deep=True)
        registered = self.lookup_registered(tool.domain, tool.original_name or tool.name)
        if registered is not None:
            # Canonical updates retain their alias, including numbered fallbacks.
            self._register_internal(
                tool.model_copy(update={"name": registered.name, "original_name": registered.original_name})
            )
            return
        existing = self._tools.get(tool.name)

        # Same-domain registration may update a tool or encounter an alias
        # belonging to a distinct canonical tool. The insertion helper
        # preserves both in the latter case.
        # Must be checked before collision logic because _collided_names
        # would otherwise auto-prefix, which may fail if the prefixed name
        # is owned by another domain.
        if existing is not None and existing.domain == tool.domain:
            self._register_internal(tool)
            return

        # First collision: same name, different domain
        if existing is not None and existing.domain != tool.domain:
            existing_prefixed = f"{existing.domain}_{existing.name}"
            new_prefixed = f"{tool.domain}_{tool.name}"

            # Pre-flight: the two candidate prefixed names must both
            # pass ``validate_tool_name`` before any state mutation.
            # Without this check, a hyphenated domain (``sec-edgar``)
            # or a hostile domain (``Bad-Domain``) can push an invalid
            # synthesized name into the pipeline AFTER we've already
            # unregistered the existing tool and added to
            # ``_collided_names`` — the existing tool is then silently
            # lost and ``_collided_names`` carries a stray entry.
            # Validating up front lets us bail out atomically: either
            # the collision handling fully succeeds, or the registry
            # is untouched.
            check_blocker = self._tools.get(existing_prefixed)
            is_blocker_path = check_blocker is not None and check_blocker.domain != existing.domain
            candidates = [new_prefixed]
            if not is_blocker_path:
                # The blocker path never synthesizes existing_prefixed
                # (it keeps the existing tool under its current name),
                # so we only need to validate new_prefixed there.
                candidates = [new_prefixed, existing_prefixed]
            for candidate in candidates:
                reason = validate_tool_name(candidate)
                if reason is not None:
                    logger.warning(
                        "Tool name collision: aborting collision handling for "
                        "'%s' (domains '%s' vs '%s') — synthesized name %r "
                        "fails validation (%s); registry state unchanged",
                        tool.name,
                        existing.domain,
                        tool.domain,
                        candidate,
                        reason,
                    )
                    return

            # Check if the existing tool's prefixed name would collide with
            # a tool from yet another domain.  If so, we cannot safely
            # unregister the existing tool (it would be lost).  Instead,
            # keep the existing tool under its current name and only prefix
            # the new registrant.
            if is_blocker_path:
                # ``check_blocker`` is guaranteed non-None on this path
                # (``is_blocker_path`` requires it), so its ``domain``
                # is safe to dereference for the log line.
                blocker_domain = check_blocker.domain if check_blocker is not None else "?"
                logger.warning(
                    "Tool name collision: '%s' registered by both '%s' and '%s' "
                    "— cannot rename '%s' to '%s' (owned by domain '%s'), keeping original",
                    tool.name,
                    existing.domain,
                    tool.domain,
                    existing.name,
                    existing_prefixed,
                    blocker_domain,
                )
                self._collided_names.add(tool.name)
                self._register_internal(
                    tool.model_copy(
                        update={
                            "name": new_prefixed,
                            "original_name": tool.name,
                        }
                    )
                )
                return

            logger.warning(
                "Tool name collision: '%s' registered by both '%s' and '%s' — prefixing with domain names",
                tool.name,
                existing.domain,
                tool.domain,
            )
            self._collided_names.add(tool.name)

            # Remove existing tool and re-register with domain prefix
            self._unregister(existing.name)
            self._register_internal(
                existing.model_copy(
                    update={
                        "name": existing_prefixed,
                        "original_name": existing.original_name or existing.name,
                    }
                )
            )

            # Register new tool with domain prefix
            self._register_internal(
                tool.model_copy(
                    update={
                        "name": new_prefixed,
                        "original_name": tool.name,
                    }
                )
            )
            return

        # Name previously collided: auto-prefix any new registrant
        if tool.name in self._collided_names:
            self._register_internal(
                tool.model_copy(
                    update={
                        "name": f"{tool.domain}_{tool.name}",
                        "original_name": tool.name,
                    }
                )
            )
            return

        # No collision — normal registration
        self._register_internal(tool)

    def _register_internal(self, tool: ToolEntry) -> None:
        """Register a tool without collision detection (internal use).

        Validates ``tool.name`` one more time before the insertion into
        ``_tools``. ``register_tool`` already validates raw upstream
        names, but its collision paths synthesize new names
        (``f"{tool.domain}_{tool.name}"``) and hand them back to this
        method. A hostile or misconfigured domain string could push
        a synthesized name that fails the identifier gate through to
        the registry; this second check closes that bypass and
        preserves the invariant "every name in ``_tools`` is a safe
        Python identifier."
        """
        reason = validate_tool_name(tool.name)
        if reason is not None:
            logger.warning(
                "Rejected synthesized tool name: domain=%s name=%r reason=%s",
                tool.domain,
                tool.name,
                reason,
            )
            return

        old = self._tools.get(tool.name)
        if old is not None and old.domain != tool.domain:
            # Guard: refuse to silently overwrite a tool from another domain.
            # This can happen when collision prefixing produces a name that
            # matches an existing tool (e.g., domain "a_b" + tool "c" →
            # "a_b_c" colliding with domain "a"'s existing "b_c").
            logger.warning(
                "Cannot register tool '%s' (domain '%s'): name already used by domain '%s' — skipping",
                tool.name,
                tool.domain,
                old.domain,
            )
            return
        if old is not None and (old.original_name or old.name) != (tool.original_name or tool.name):
            # A valid synthesized alias can be a different tool's literal
            # canonical name, even within this domain. Keep the occupant and
            # allocate a bounded, valid alias rather than replacing its route.
            canonical = tool.original_name or tool.name
            for index in range(1, len(self._tools) + 2):
                suffix = f"_{index}"
                alias = tool.name[: 64 - len(suffix)] + suffix
                if alias not in self._tools:
                    tool = tool.model_copy(update={"name": alias, "original_name": canonical})
                    old = None
                    break
        if old is not None and old.group != tool.group:
            self._remove_from_index(old.name, old.domain, old.group)

        self._tools[tool.name] = tool

        if tool.domain not in self._domains:
            self._domains[tool.domain] = {}
        if tool.group not in self._domains[tool.domain]:
            self._domains[tool.domain][tool.group] = []
        if tool.name not in self._domains[tool.domain][tool.group]:
            self._domains[tool.domain][tool.group].append(tool.name)

    def _unregister(self, tool_name: str) -> None:
        """Completely remove a tool from the registry."""
        tool = self._tools.pop(tool_name, None)
        if tool is not None:
            self._remove_from_index(tool_name, tool.domain, tool.group)

    def _remove_from_index(self, tool_name: str, domain: str, group: str) -> None:
        """Remove a tool name from the domain/group index."""
        if domain in self._domains and group in self._domains[domain]:
            names = self._domains[domain][group]
            if tool_name in names:
                names.remove(tool_name)
            # Clean up empty group
            if not names:
                del self._domains[domain][group]
            # Clean up empty domain
            if not self._domains[domain]:
                del self._domains[domain]

    def prepare_domain(
        self,
        domain: str,
        upstream_url: str,
        tools: list[dict[str, Any]],
        *,
        description: str = "",
        group_overrides: dict[str, str] | None = None,
        policy: AccessPolicy | None = None,
        expected_digest: str | None = None,
        trusted_domains: set[str] | None = None,
        uncapped_domains: set[str] | None = None,
        trusted_output_tool_patterns: list[str] | None = None,
        max_schema_depth: int = DEFAULT_MAX_SCHEMA_DEPTH,
    ) -> PreparedDomain:
        """Prepare sanitized tools without changing served state.

        Each tool dict should have at minimum ``name`` and ``inputSchema`` keys,
        matching the shape returned by MCP ``tools/list``.  An optional
        ``description`` key provides the tool's one-line summary.

        Groups are inferred from tool name prefixes unless overridden via
        *group_overrides* (mapping tool name -> explicit group).

        When *policy* is provided, tools rejected by
        :meth:`AccessPolicy.is_allowed` are skipped and never enter the
        registry -- callers of :meth:`lookup`, :meth:`search`, etc. will
        behave as if those tools don't exist.

        Each tool's ``description`` is passed through
        :func:`~fastmcp_gateway.sanitize.sanitize_description` (Unicode
        normalization, control-char + zero-width strip, injection-pattern
        scrub, length cap). Each tool's ``inputSchema`` is passed through
        :func:`~fastmcp_gateway.sanitize.validate_input_schema` (with
        *max_schema_depth* as its ``max_depth``); a malformed schema
        skips that tool (only) with a WARNING log, so one poisoned tool
        can't DoS its siblings.

        When a domain appears in *trusted_domains*, the injection-pattern
        scan on descriptions is skipped for that domain. Unicode
        normalization, control-character stripping, length capping, and
        schema validation still apply — trust is scoped to the pattern
        scan only.

        When a domain appears in *uncapped_domains*, its descriptions skip
        the length cap. Every other step still applies.

        Schema-integrity check
        ----------------------
        A SHA-256 digest is computed over the (name, description,
        inputSchema) tuples of the incoming payload **before** any
        existing state is cleared.  The first populate for a domain
        records this digest as the baseline; subsequent calls compare
        the candidate digest against the stored baseline:

        - ``prior == candidate`` → proceed as a no-op refresh.
        - ``prior != candidate`` and *expected_digest* is ``None`` →
          refuse.  ``clear_domain`` is NOT called; the previous registry
          state is preserved verbatim and the returned diff has
          ``refused=True`` with empty ``added`` / ``removed`` lists.
        - ``prior != candidate`` and ``expected_digest == candidate`` →
          operator has explicitly acknowledged the new schema; the
          transition commits and the stored baseline is updated.
        - ``prior != candidate`` and ``expected_digest != candidate`` →
          refuse.  This guards against replay of a stale expected digest
          against a newly-mutated upstream.

        The rationale: the background refresh loop cannot distinguish
        a benign upstream schema evolution from a compromised upstream
        silently re-shaping tool contracts to smuggle new behaviour past
        the audit trail.  Requiring explicit, out-of-band confirmation
        for every contract change turns that silent mutation path into
        an operator-visible event.

        Output-guard trust flag
        -----------------------
        When *trusted_output_tool_patterns* is non-empty, any registered
        tool whose name (or ``original_name``) matches one of the
        ``fnmatch`` patterns has :attr:`ToolEntry.raw_output_trusted`
        flipped to ``True``, so the gateway-level output guard will skip
        scrubbing its result text. This is an operator override
        complementary to the upstream-declared ``x-raw-output-trusted:
        true`` custom key, read from each tool dict's ``annotations`` or
        ``_meta`` during population; whichever source signals trust
        wins. Trust is not transitive: the scrubbing bypass applies
        only to output sanitation, never to description sanitation or
        schema validation.

        Returns a detached :class:`PreparedDomain` with the accepted tools
        and schema-integrity result. Refused candidates cannot be committed.
        """
        # Before the span, and before touching *tools*: a bad
        # max_schema_depth is a caller bug that must surface identically
        # whether the payload has ten tools, one unnamed tool, or none at
        # all. Validating inside the per-tool loop would let an empty
        # payload return a clean diff under a nonsense cap.
        _validate_max_schema_depth(max_schema_depth)

        with _tracer.start_as_current_span("gateway.registry.prepare_domain") as span:
            span.set_attribute("gateway.domain", domain)

            # Validate up front and carry forward only the tools that pass
            # schema validation.  The canonical digest is computed over this
            # accepted set rather than over the raw upstream list.  Two
            # reasons:
            #   1. Operators who compute the expected_digest out-of-band
            #      naturally work with the accepted (valid) tool set; if
            #      the gateway digests a superset that includes rejected
            #      tools, ``expected_digest == candidate_digest`` can never
            #      be made to match and legitimate refreshes are blocked.
            #   2. A first-populate where every tool is rejected would
            #      otherwise store a baseline digest for a registry with
            #      zero registered tools — a latent gate that silently
            #      blocks every future refresh attempt.  The accepted-set
            #      approach degenerates to "no baseline stored" in that
            #      case (see below), so operators aren't trapped.
            #
            # The canonical name still uses the upstream-advertised form
            # (collision renames inside the gateway registry don't alter
            # the digest — the digest fingerprints the upstream contract,
            # not the gateway-side display name).
            # The 4th tuple element records whether the upstream declared
            # the ``x-raw-output-trusted`` custom key (in ``annotations`` or
            # ``_meta``) so the second loop below can read it without
            # re-indexing ``tools``.  Keeping
            # annotations out of the digest call preserves PR #52's
            # digest contract: the fingerprint tracks (name, description,
            # inputSchema) only — the same three fields
            # ``compute_schema_digest`` serializes for
            # :class:`ToolEntry` instances.  Digest stability across
            # populate boundaries is a load-bearing invariant of the
            # schema-integrity gate.
            # The 5th tuple element carries the tool's declared granular
            # scope, read from the raw upstream ``_meta`` key
            # ``axon/requiredScope`` here so the second loop below can
            # populate :attr:`ToolEntry.required_scope` without re-indexing
            # ``tools``. Also kept out of the digest for the same reason as
            # ``annotations`` above — the digest fingerprints the upstream
            # (name, description, inputSchema) contract only.
            # The 6th tuple element is the tool's declared output schema, or
            # ``None``. It is kept out of the digest too, so an upstream that
            # starts or stops declaring what a tool returns is not refused.
            accepted: list[tuple[str, str, dict[str, Any], bool, str | None, dict[str, Any] | None]] = []
            schema_rejected_count = 0
            counts = Counter(raw.get("name", "") for raw in tools)
            for raw in tools:
                raw_name = raw.get("name", "")
                if not raw_name or counts[raw_name] > 1:
                    continue
                schema_raw = raw.get("inputSchema", {}) or {}
                try:
                    clean_schema = deepcopy(validate_input_schema(schema_raw, max_depth=max_schema_depth))
                except SchemaValidationError as exc:
                    logger.warning(
                        "Rejected tool: domain=%s name=%r reason=invalid_schema detail=%s",
                        domain,
                        raw_name,
                        str(exc),
                    )
                    schema_rejected_count += 1
                    continue
                raw_description = raw.get("description", "") or ""
                # Normalize ``annotations`` to a dict here so the
                # second loop's ``x-raw-output-trusted`` lookup is a
                # plain ``.get()`` and a malformed upstream payload
                # (e.g., ``annotations: "string"`` or missing key)
                # cannot crash registration for an otherwise-valid
                # tool.  The sibling fail-safe — one poisoned tool
                # must never DoS its siblings — is inherited from the
                # description-sanitizer discipline.
                annotations_raw = raw.get("annotations")
                annotations = annotations_raw if isinstance(annotations_raw, dict) else {}
                # Extract the declared granular scope from the raw
                # upstream ``_meta`` key ``axon/requiredScope``. A malformed
                # value (non-string, or an empty string) collapses to
                # ``None`` rather than crashing or registering a falsy
                # sentinel scope — one poisoned tool's ``_meta`` must not
                # DoS its siblings, and an empty scope string is not a
                # meaningful requirement.
                raw_meta = raw.get("_meta")
                meta = raw_meta if isinstance(raw_meta, dict) else {}
                required_scope_raw = meta.get("axon/requiredScope")
                required_scope = (
                    required_scope_raw if isinstance(required_scope_raw, str) and required_scope_raw else None
                )
                # An upstream declares raw-output trust with a custom key, in
                # ``annotations`` or in ``_meta``. MCP SDK v2 servers drop
                # annotation keys the spec does not define, so ``_meta``
                # (where the spec puts custom data) is where such a server
                # can still declare it. Only the literal ``True`` counts.
                upstream_trusted = (
                    annotations.get(_RAW_OUTPUT_TRUSTED_KEY) is True or meta.get(_RAW_OUTPUT_TRUSTED_KEY) is True
                )
                # A malformed output schema is dropped, never a reason to
                # reject the tool: it only describes the result.
                output_schema = deepcopy(validate_output_schema(raw.get("outputSchema")))
                accepted.append(
                    (raw_name, raw_description, clean_schema, upstream_trusted, required_scope, output_schema)
                )
            candidate_digest = _digest_from_triples([(n, d, s) for n, d, s, _, _, _ in accepted])

            prior_digest = self._domain_digests.get(domain)

            # Schema integrity gate.  Three refuse cases fall through to
            # a single early return; all other cases proceed to the
            # normal populate path (with an optional baseline/advance
            # of the stored digest afterwards).
            schema_digest_changed = False
            if prior_digest is None:
                # First populate — auto-baseline.  INFO-level so the
                # initial fingerprint lands in operator logs.
                logger.info(
                    "Schema digest baseline established: domain=%s digest=%s..8",
                    domain,
                    candidate_digest[:8],
                )
                schema_digest_changed = True
            elif prior_digest == candidate_digest:
                # No-op refresh: upstream contract unchanged.
                schema_digest_changed = False
            else:
                # Contract has changed.  Require an explicit acknowledgement
                # matching the new digest.  Anything else (missing ack,
                # stale ack from a prior transition, etc.) refuses and
                # preserves existing state.
                if expected_digest is None or expected_digest != candidate_digest:
                    logger.error(
                        "Schema integrity violation: domain=%s prior_digest=%s..8 "
                        "candidate_digest=%s..8 -- refresh refused; registry state unchanged",
                        domain,
                        prior_digest[:8],
                        candidate_digest[:8],
                    )
                    span.set_attribute("gateway.schema_refused", True)
                    # Return a refusal diff.  ``clear_domain`` is never
                    # called, so lookup()/search()/etc. continue to see
                    # the pre-refresh state.  ``added``/``removed`` are
                    # deliberately empty — no registry mutation means no
                    # observable delta to report.
                    return PreparedDomain(
                        domain=domain,
                        tools=(),
                        diff=RegistryDiff(
                            domain=domain,
                            added=[],
                            removed=[],
                            tool_count=len(self.get_tools_by_domain(domain)),
                            schema_digest=candidate_digest,
                            refused=True,
                        ),
                    )
                # expected_digest == candidate_digest → operator signed
                # off on this specific transition.  Proceed.
                schema_digest_changed = True

            prepared_tools: list[ToolEntry] = []
            overrides = group_overrides or {}
            filtered_count = 0
            prefix = f"{domain}_"
            domain_is_trusted = trusted_domains is not None and domain in trusted_domains
            domain_is_uncapped = uncapped_domains is not None and domain in uncapped_domains
            output_patterns = trusted_output_tool_patterns or []
            for name, raw_description, clean_schema, upstream_trusted, required_scope, output_schema in accepted:
                # Collision renaming (see register_tool) may rewrite this tool's
                # registered name to ``{domain}_{name}``.  Evaluate policy
                # against both forms so rules written in either shape apply to
                # the final registered name — a rule like
                # ``allowed_tools: ["crm_get_server_info"]`` works even when
                # the upstream advertises the tool bare as ``get_server_info``.
                if policy is not None:
                    prefixed_name = name if name.startswith(prefix) else prefix + name
                    if not policy.is_allowed(domain, prefixed_name, original_name=name):
                        filtered_count += 1
                        logger.debug("Tool '%s' in domain '%s' filtered by access policy", name, domain)
                        continue

                clean_description = sanitize_description(
                    raw_description,
                    skip_pattern_scan=domain_is_trusted,
                    skip_length_cap=domain_is_uncapped,
                )

                group = overrides.get(name, infer_group(domain, name))

                # Determine raw_output_trusted from two independent
                # sources — whichever signals trust wins:
                #   1. The upstream-declared custom key
                #      ``x-raw-output-trusted: true``, read in the
                #      first-pass validator loop above from
                #      ``annotations`` or ``_meta`` (each normalized to a
                #      dict there, so a malformed value cannot crash
                #      registration). The identity comparison with
                #      ``True`` ensures a non-bool truthy value (e.g.,
                #      ``"yes"``) does not accidentally grant trust.
                #   2. Operator-supplied glob patterns applied here so
                #      a deployment can opt specific tools out of
                #      output scrubbing without coordinating with the
                #      upstream vendor. Globs are tested against both
                #      the upstream-advertised ``name`` and the
                #      gateway-visible collision-prefixed name (same
                #      dual-form discipline as the access-policy check
                #      above) so operators can write
                #      ``trusted_output_tools={"crm_*"}`` without
                #      caring whether a given upstream happens to
                #      self-prefix its tool names.
                raw_output_trusted = upstream_trusted
                if not raw_output_trusted and output_patterns:
                    prefixed_name = name if name.startswith(prefix) else prefix + name
                    for pattern in output_patterns:
                        if fnmatch.fnmatchcase(name, pattern) or fnmatch.fnmatchcase(prefixed_name, pattern):
                            raw_output_trusted = True
                            break

                if validate_tool_name(name) is not None:
                    logger.warning("Rejected tool registration: domain=%s name=%r", domain, name)
                    continue
                prepared_tools.append(
                    ToolEntry(
                        name=name,
                        domain=domain,
                        group=group,
                        description=clean_description,
                        input_schema=clean_schema,
                        upstream_url=upstream_url,
                        raw_output_trusted=raw_output_trusted,
                        required_scope=required_scope,
                        output_schema=output_schema,
                    )
                )
            if filtered_count > 0:
                span.set_attribute("gateway.policy_filtered_count", filtered_count)
            if schema_rejected_count > 0:
                span.set_attribute("gateway.schema_rejected_count", schema_rejected_count)

            return PreparedDomain(
                domain=domain,
                tools=tuple(prepared_tools),
                description=description,
                store_digest=bool(accepted),
                diff=RegistryDiff(
                    domain=domain,
                    added=[],
                    removed=[],
                    tool_count=len(prepared_tools),
                    schema_digest=candidate_digest,
                    schema_digest_changed=schema_digest_changed,
                ),
            )

    def commit_domain(self, prepared: PreparedDomain) -> RegistryDiff:
        """Apply a candidate against current aliases in one synchronous region."""
        if prepared.diff.refused:
            return prepared.diff
        domain = prepared.domain
        old_names = {t.name for t in self.get_tools_by_domain(domain)}
        self.clear_domain(domain)
        if prepared.description:
            self.set_domain_description(domain, prepared.description)
        for tool in prepared.tools:
            self.register_tool(tool.model_copy(deep=True))
        self.commit_schema_digest(prepared)
        new_names = {t.name for t in self.get_tools_by_domain(domain)}
        return prepared.diff.model_copy(
            update={
                "added": sorted(new_names - old_names),
                "removed": sorted(old_names - new_names),
                "tool_count": len(new_names),
            }
        )

    def commit_schema_digest(self, prepared: PreparedDomain) -> None:
        """Advance accepted raw integrity state without republishing tools."""
        if prepared.diff.refused:
            raise ValueError("Cannot commit a refused schema digest")
        if prepared.store_digest and prepared.diff.schema_digest is not None:
            self._domain_digests[prepared.domain] = prepared.diff.schema_digest
        else:
            self._domain_digests.pop(prepared.domain, None)

    def populate_domain(
        self,
        domain: str,
        upstream_url: str,
        tools: list[dict[str, Any]],
        *,
        description: str = "",
        group_overrides: dict[str, str] | None = None,
        policy: AccessPolicy | None = None,
        expected_digest: str | None = None,
        trusted_domains: set[str] | None = None,
        uncapped_domains: set[str] | None = None,
        trusted_output_tool_patterns: list[str] | None = None,
        max_schema_depth: int = DEFAULT_MAX_SCHEMA_DEPTH,
    ) -> RegistryDiff:
        """Synchronously prepare and publish a discovered domain."""
        with _tracer.start_as_current_span("gateway.registry.populate_domain") as span:
            span.set_attribute("gateway.domain", domain)
            diff = self.commit_domain(
                self.prepare_domain(
                    domain,
                    upstream_url,
                    tools,
                    description=description,
                    group_overrides=group_overrides,
                    policy=policy,
                    expected_digest=expected_digest,
                    trusted_domains=trusted_domains,
                    uncapped_domains=uncapped_domains,
                    trusted_output_tool_patterns=trusted_output_tool_patterns,
                    max_schema_depth=max_schema_depth,
                )
            )
            span.set_attribute("gateway.tool_count", diff.tool_count)
            return diff

    def set_domain_description(self, domain: str, description: str) -> None:
        """Set a human-readable description for a domain."""
        self._domain_descriptions[domain] = description

    def get_domain_description(self, domain: str) -> str:
        """Return the description for a domain, or empty string if unset."""
        return self._domain_descriptions.get(domain, "")

    def get_schema_digest(self, domain: str) -> str | None:
        """Return the stored schema digest for a domain, or ``None`` if unset.

        The digest is set on the first successful populate for a domain
        (the baseline) and advanced on each subsequent populate that
        passes the integrity check.  A return value of ``None`` means the
        domain has never been populated or was fully cleared.
        """
        return self._domain_digests.get(domain)

    def clear_domain(self, domain: str) -> None:
        """Remove all tools for a domain (used during refresh).

        Also clears any stored schema digest for the domain.
        :meth:`populate_domain` snapshots ``prior_digest`` before calling
        this method and rewrites the digest after a successful populate,
        so the internal refresh path is unaffected.  External callers
        (e.g. :meth:`UpstreamManager.remove_upstream`) use this as a
        full-teardown — the digest must go with the tools so a later
        re-registration starts from a clean baseline.
        """
        if domain in self._domains:
            for group_tools in self._domains[domain].values():
                for tool_name in group_tools:
                    self._tools.pop(tool_name, None)
            del self._domains[domain]
        self._domain_descriptions.pop(domain, None)
        self._domain_digests.pop(domain, None)

    def lookup(self, tool_name: str) -> ToolEntry | None:
        """Look up a tool by exact name."""
        entry = self._tools.get(tool_name)
        return entry.model_copy(deep=True) if entry is not None else None

    def lookup_registered(self, server_name: str, upstream_tool_name: str) -> ToolEntry | None:
        """Resolve an exact admitted canonical name, without interpreting prefixes."""
        matches = [
            tool
            for names in self._domains.get(server_name, {}).values()
            for name in names
            if (tool := self._tools.get(name)) is not None
            if (tool.original_name or tool.name) == upstream_tool_name
        ]
        return matches[0].model_copy(deep=True) if len(matches) == 1 else None

    def collision_arms(self, name: str) -> list[ToolEntry]:
        """Return the registered tools that a cross-domain collision on *name* renamed.

        When more than one domain registers a tool named *name*,
        :meth:`register_tool` renames each to ``{domain}_{name}`` and keeps
        *name* in :attr:`ToolEntry.original_name`, so *name* itself no longer
        resolves. This returns every registered tool whose upstream name is
        *name*, sorted by domain and then by registered name. An arm that
        could not be renamed keeps *name* and is included.

        Returns an empty list when no two domains have registered *name*.
        A domain cleared since drops out, and a domain populated again
        rejoins under its renamed name.
        """
        if name not in self._collided_names:
            return []
        arms = [tool for tool in self._tools.values() if (tool.original_name or tool.name) == name]
        return [tool.model_copy(deep=True) for tool in sorted(arms, key=lambda t: (t.domain, t.name))]

    def get_domain_names(self) -> list[str]:
        """Get all registered domain names."""
        return sorted(self._domains.keys())

    def get_domain_info(self) -> list[DomainInfo]:
        """Get summary info for all domains."""
        result = []
        for domain_name in sorted(self._domains.keys()):
            groups = self._domains[domain_name]
            tool_count = sum(len(tools) for tools in groups.values())
            result.append(
                DomainInfo(
                    name=domain_name,
                    description=self._domain_descriptions.get(domain_name, ""),
                    groups=sorted(groups.keys()),
                    tool_count=tool_count,
                )
            )
        return result

    def get_tools_by_domain(self, domain: str) -> list[ToolEntry]:
        """Get all tools in a domain."""
        if domain not in self._domains:
            return []
        tool_names = []
        for group_tools in self._domains[domain].values():
            tool_names.extend(group_tools)
        return [self._tools[name].model_copy(deep=True) for name in sorted(tool_names) if name in self._tools]

    def get_tools_by_group(self, domain: str, group: str) -> list[ToolEntry]:
        """Get all tools in a specific domain/group."""
        if domain not in self._domains or group not in self._domains[domain]:
            return []
        tool_names = self._domains[domain][group]
        return [self._tools[name].model_copy(deep=True) for name in sorted(tool_names) if name in self._tools]

    def search(self, query: str) -> list[ToolEntry]:
        """Keyword search across tool names, original names, and descriptions.

        All whitespace-separated tokens must appear somewhere in the
        tool's name, original name, or description (AND semantics).
        """
        with _tracer.start_as_current_span("gateway.registry.search") as span:
            span.set_attribute("gateway.query", query)

            query_lower = query.lower()
            tokens = query_lower.split()
            results = []
            for tool in self._tools.values():
                searchable = f"{tool.name} {tool.original_name or ''} {tool.description}".lower()
                if all(token in searchable for token in tokens):
                    results.append(tool.model_copy(deep=True))
            results = sorted(results, key=lambda t: t.name)
            span.set_attribute("gateway.result_count", len(results))
            return results

    def get_all_tool_names(self) -> list[str]:
        """Get all registered tool names (for fuzzy matching)."""
        return sorted(self._tools.keys())

    def has_domain(self, domain: str) -> bool:
        return domain in self._domains

    def has_group(self, domain: str, group: str) -> bool:
        return domain in self._domains and group in self._domains[domain]

    def get_groups_for_domain(self, domain: str) -> list[str]:
        """Get group names for a domain."""
        if domain not in self._domains:
            return []
        return sorted(self._domains[domain].keys())
