# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.41.0] - 2026-12-01

This is a minor release: one additive feature. A tool whose upstream declares no output schema is listed, described and called exactly as before, and no domain's schema-integrity digest changes.

### Added

- **A tool's declared output schema is kept and shown.** An upstream may declare what a tool returns (MCP `outputSchema`). The gateway dropped that declaration at registration, so every signature ended `-> any` and a caller learned a result's shape only by calling the tool. The registry now keeps it as `ToolEntry.output_schema` and a caller sees it in three places:
  - **The signature's return type.** A signature from `discover_tools`, and the `signature` detail of an `execute_tool` argument error, ends with the tool's top-level return fields and their types, for example `-> {"items": list[dict], "next_page": str | None}`. Each type is one level deep (`str`, `int`, `float`, `bool`, `dict`, `list[dict]`, `list[str]`, `X | None`), fields keep the schema's own order, a local `$ref` into `$defs` is followed one step, and `anyOf` / `oneOf` print as a union. A list or scalar return that FastMCP wrapped under `result` (`x-fastmcp-wrap-result`) prints as the type under `result`, such as `-> list[dict]`. An object that names no fields prints `-> dict`. A tool with no declared output schema still ends `-> any`, so its signature is unchanged.
  - **`get_tool_schema` adds `returns`**, the whole output schema, when the tool has one, and **`returns_signature`**, the same one-line return type the signature ends with. `returns_signature` is present only when it names fields or a type (never for `any` or `dict`). A tool with no output schema gets neither key, so its answer is unchanged.
  - **The `format="schema"` domain listing of `discover_tools` adds `returns_signature`** to each tool that has one, under the same rule. It does not add the whole output schema: that listing already carries every tool's input schema, and the one line costs far less.

  A declared output schema is kept when it is a JSON object whose root `type` is `"object"` and whose raw nesting is within the bound the input-schema check stops at (100 levels). Anything else is stored as `None` and the tool still registers: the declaration only describes a result, and no result is validated against it. **The schema-integrity digest does not change.** It still covers name, description and input schema only, so an upstream that starts, stops or changes declaring a return shape is not refused at refresh, and upgrading the gateway does not change any domain's digest. `signatures.format_return(schema)` is the new public function that renders the one-line return type.

## [0.40.0] - 2026-11-20

This is a minor release: two additive options, both off by default. With neither set, nothing changes.

### Added

- **`trace_tool_content` records a tool call's arguments and result on the `gateway.execute_tool` span.** `GatewayServer(..., trace_tool_content=True)`, or `GATEWAY_TRACE_TOOL_CONTENT` set to a true value on the CLI, makes the span carry `gen_ai.tool.call.arguments` (a JSON string of the arguments as the caller sent them, set before any hook runs) and `gen_ai.tool.call.result` (the text the caller receives, set on every return path: success, an upstream error result or exception, `tool_not_found`, `invalid_arguments` and a hook's denial). These are OpenTelemetry's opt-in attribute names for tool calls. `gateway.tool_call.arguments_bytes` and `gateway.tool_call.result_bytes` hold each value's UTF-8 length. A value over 1,048,576 bytes is cut to at most that size, on a character boundary, and `gateway.tool_call.arguments_truncated` or `gateway.tool_call.result_truncated` is then set to `True`. Request headers and `_meta` are never recorded. The default is off, and with it off none of these attributes is set and nothing else changes.

- **`instructions_preamble` (`GATEWAY_INSTRUCTIONS_PREAMBLE`) puts an operator's text in front of every client.** `instructions` replaces the whole generated text, domain summary included, so it cannot carry a rule and the summary together. The new optional preamble opens the generated instructions (`f"{preamble}\n\n{body}"`, rebuilt on every registry refresh) and opens the no-argument `discover_tools()` result under a first `guidance` key, because a client may never fetch instructions and always reads the listing before it picks a tool. Custom `instructions` are still used whole, so the preamble is not added to that text, but the no-argument `discover_tools()` listing still carries it under `guidance`; the domain, group and query modes of `discover_tools` are unchanged, and the preamble is the operator's own text: it is not sanitised and not capped. Unset (the default; an empty environment variable counts as unset), nothing changes.

## [0.39.1] - 2026-11-19

This is a patch release: it changes no interface and no answer: `execute_tool` does less work on every call it resolves for itself.

### Changed

- **`execute_tool` without a `resolved_tool` no longer copies the domain's registration.** Handed no `ResolvedTool`, `UpstreamManager.execute_tool` resolved one for itself through `resolve_tool`, which makes two deep copies of the domain's registration snapshot, every tool the domain serves with its input schema: one detaches the handle from manager state, and the other is the issued copy `pin_registration` checks a handle against. Neither protects anything when the handle never leaves the manager, yet their cost grew with the size of the domain on every call, and the `execute_tool` meta-tool and code mode make every call this way. The manager now admits its own call against the live registration: it looks up the one tool, answers `registration_changed` while the domain is blocked or its registration is retiring, or when the tool is not part of the published registration, and holds the registration until the call returns, so a refresh, replacement or removal still waits for the call before it publishes. An unknown tool still raises `KeyError`. A caller that passes `resolved_tool` is checked exactly as before. Results, errors, spans and the registration lifecycle are unchanged.

## [0.39.0] - 2026-11-06

This is a minor release: one additive detail field. Only a `tool_not_found` answer for a name more than one domain serves changes; every other answer is unchanged.

### Added

- **A bare name that more than one domain serves answers `tool_not_found` naming each domain's tool.** When two domains register the same tool name, the gateway renames each to `<domain>_<name>`, so the bare name no longer resolves. A caller that used it anyway, in `execute_tool` without `domain` or in `get_tool_schema`, got `Unknown tool` with up to three fuzzy `suggestions`: the answer never said the name had been renamed, and the cap could leave a renamed tool out. The message now gives the reason and the way out (call one of the renamed tools, or, in `execute_tool`, pass `domain`), and the new `details.candidates` lists each renamed tool the caller can see as `{"name", "domain"}`, sorted by domain. Those names lead `details.suggestions`, which keeps every one of them past its usual three, and fuzzy matches fill any place left. A renamed tool is a candidate only when the caller's `after_list_tools` hooks leave it visible both in the all-domain listing the suggestions come from and within its own domain, where `get_tool_schema` and a domain-pinned `execute_tool` look it up. A renamed tool hidden from the caller is therefore never a candidate, and when no renamed tool qualifies the answer is exactly as before. The `code` stays `tool_not_found`; for such a name, the `error` text and the order of `suggestions` change. `execute_tool` with `domain` is unchanged. `ToolRegistry.collision_arms(name)` is the new public method that returns the tools a collision on `name` renamed.

## [0.38.0] - 2026-11-01

This is a minor release: one additive option. Nothing changes for a deployment that does not set it.

### Added

- **`GatewayServer(sanitizer_uncapped_domains=...)` serves a domain's tool descriptions whole.** Registry ingest caps every upstream tool description at 2048 characters, so a long description from a server the operator runs reached clients cut short with ` [truncated]`, although the server's own endpoint serves it whole. The cap bounds how much context an untrusted upstream can put in front of a model. A domain listed in the new `sanitizer_uncapped_domains` set skips the cap and nothing else: Unicode normalization, control-character stripping, the injection-pattern scan (unless the domain is also in `sanitizer_trusted_domains`) and `inputSchema` validation still run, and its full descriptions appear in `discover_tools` listings. `sanitizer_trusted_domains` keeps its meaning: it skips the pattern scan only. Like that set, the new one is a Python-code argument with no environment-variable form. `UpstreamManager` takes the same argument, `ToolRegistry.prepare_domain` and `populate_domain` take `uncapped_domains`, and `sanitize_description` takes an optional `skip_length_cap` keyword, `False` by default.

## [0.37.0] - 2026-11-01

This is a minor release: both changes are additive. Success answers gain fields, `execute_tool` gains an optional argument, and nothing is removed or changed for a caller that does not use them.

### Added

- **`discover_tools(domain=..., format="schema")` carries each tool's `parameters`.** Each entry in the domain listing gains `parameters`: the tool's input JSON Schema, the same value `get_tool_schema` returns for the same caller, read through one shared helper so the two cannot diverge. A tool the hooks hide from the caller stays absent, and a collision-renamed tool carries its own schema. A client that lists a domain's tools with their schemas now makes one call instead of one `get_tool_schema` call per tool. Success answers gain a field and nothing is removed; the `group` listing, the `query` search and `format="signatures"` are unchanged. (#120)
- **Each entry in that listing also carries `original_name`.** It is the name the tool's own server gives it (`ToolEntry.original_name`, else `name`), so it equals `name` unless the gateway renamed the tool to tell it apart from a same-named tool in another domain. A client no longer has to guess a renamed tool by its `<domain>_<name>` prefix, which can match a tool that is natively named that way. (#120)
- **`execute_tool` takes an optional `domain`.** When given, `tool_name` is resolved among that domain's tools only, by original name or registry name, at call time. A name not registered under that domain, or a tool hidden from the caller, answers the usual `tool_not_found` with `details.domain` and is never dispatched, so a cached name cannot route to another domain's tool after the gateway re-registers. Without `domain`, behavior is unchanged. The hook-based refusal is a lookup rule, not an access boundary: execution stays gated by `before_execute` and the upstream's own authorization. The call authenticates once, and the pin is re-checked immediately before dispatch. A listing's `parameters` and `original_name` come from the registry's entry for each tool the hooks leave visible, so a hook that returns modified entries cannot make them differ from `get_tool_schema`. (#120)

## [0.36.0] - 2026-10-31

This is a minor release, not a patch. Nothing is removed and success paths are unchanged, but several failure paths now answer with a different status or error code: a registration probe refused with 401 or 403 and a JSON-RPC error body answers `422 upstream_auth_failed` (was `503 upstream_not_ready`), and a call refused that way answers `upstream_unauthorized` (was `upstream_error`); `discover_tools` on a domain or group whose tools are all hidden answers `domain_not_found` or `group_not_found` (was an empty listing); any other registration failure answers `502 registration_failed` (was `500`). A given schema-depth cap also admits schemas it rejected before, and registration diagnostics name an upstream by scheme, host and port only.

### Fixed

- **An upstream's 401 or 403 decides, whatever JSON-RPC error its body carries.** An upstream's auth middleware may refuse a request with a JSON-RPC error body, such as `-32001`. The MCP SDK v2 client hands that body to the session and drops the status, and the gateway kept the status only while an `httpx2.Auth` flow was active. A registration probe refused that way was therefore classified by the body's code, and `-32001` is also the client's own request-timeout code: the registration answered `503 upstream_not_ready`, and a registry controller retried a credential that would never work. The gateway now keeps a 401 or 403 for every request and raises it before any JSON-RPC error code is classified, so the registration answers `422 upstream_auth_failed` with `upstream_status`, and `execute_tool` answers `upstream_unauthorized` (or `upstream_insufficient_scope`) where it answered `upstream_error`. A probe that times out in the client still answers `503` with `upstream_error_code: -32001`. (#110)
- **`discover_tools` answers `domain_not_found` for a domain whose tools the hooks hide entirely.** The no-argument summary already left such a domain out, but naming it with `domain=` answered an empty listing, so a caller could not tell a domain it may not use from one with no tools. Domain and group listings now answer from the tools the caller sees: a domain with none is `domain_not_found`, a group with none is `group_not_found`, `details.available_groups` lists only the groups the caller sees, and `details.available_domains` lists only the domains a `domain=` lookup would accept for the caller. **Compatibility:** in group mode, `after_list_tools` hooks now receive the domain's tools (with `ListToolsContext.domain` set) rather than only the group's, once per call, as in domain mode. A `domain_not_found` answer also runs them once for each other registered domain, with `ListToolsContext.domain` set to that domain, to choose `available_domains`; `on_authenticate` still runs once per call. (#111)
- **`get_tool_schema` runs `on_authenticate` once per call.** Looking up a registered tool that the `after_list_tools` hooks hide authenticated the caller twice, once to check the tool and again to choose the `suggestions`, although the `Hook` contract says once per request, so a hook that is not idempotent could fail the second call or answer a different user. The visibility check and the suggestions now share one authentication. (#111)
- **The schema-depth cap counts levels of data, not JSON wrappers, and a rejection names the depth found.** `max_schema_depth` (`GATEWAY_MAX_SCHEMA_DEPTH`) counted every JSON dict and list, so each level of data cost two or three levels of wrapper (`properties`, `items`, a `oneOf` list), and an ordinary nested model needed a cap far above its real nesting. Each field named in `properties` now counts once, and the schemas under `items`, `prefixItems`, `anyOf`, `oneOf` and `allOf` sit at the level of the schema that carries them, extending the transparency an `Optional` field's `anyOf [X, null]` already had. A flat object of scalar fields measures 2, and each level of fields nested inside another adds 1: an object field holding an array of objects, each with an array of tagged unions whose `params` field is a tuple measures 5 where it measured 15 or more. The rejection message also reported one more than the cap whatever the schema's depth, because measuring stopped there; depth is now measured up to the ceiling of 50, so the message names the depth found. A separate ceiling still rejects any schema whose raw JSON nests more than 100 levels. **Compatibility:** a given cap now admits schemas it rejected before, so a deployment that raised its cap to admit a tool can lower it again. The one schema newly rejected is one whose raw JSON nests more than 100 levels, which before was reachable only through a long chain of `Optional` wrappers. (#112)
- **A registration that fails for any other reason answers a classified `502`, and a failed upstream logs one line.** `POST /registry/servers` re-raised a failure that was neither "not ready yet" (`503`) nor an auth refusal (`422`), so the server answered a bare `500` and logged a full traceback, once per registry-controller pass. It now answers `502` with `code: "registration_failed"`, a one-line `error`, `error_count` (how many separate failures an exception group carried), and `upstream_status` when the upstream answered with an HTTP error. The `error` names each failure by its exception type, followed in parentheses by the `scheme://host[:port]` of each URL its message names, such as `RuntimeError (https://upstream.example)`, with failures separated by `; `. It carries no other text from the message, since an upstream's error text can carry a credential. The route logs one ERROR line with the failure's type and the first line of its message, and its traceback at DEBUG. Startup population and each background refresh likewise log one ERROR line per failed upstream, naming it and its failure, with its traceback at DEBUG. The DEBUG traceback is the same redacted summary, the type of each exception in the chain, and their stack frames, with no exception's message, and the whole of it, frames included, has its credentials redacted and each URL cut to `scheme://host[:port]`. In each ERROR line, credentials in the message are redacted, every URL is cut to `scheme://host[:port]` before each step that decodes the message (JSON escapes and percent-encoding, up to four levels deep, so an encoded URL or credential is not missed and an escaped delimiter in a URL's userinfo never moves its host), and credentials are redacted again. Redaction covers an `Authorization`, `Cookie` or `Set-Cookie` header's value, a header value an HTTP library refused, `Bearer` and `Basic` credentials, JWTs, vendor-shaped tokens (GitHub, GitLab, Slack, `sk-`, Stripe, Hugging Face, npm, Google, AWS key ids), and the value of a `token`, `secret`, `password`, `passwd`, `pwd`, `passphrase`, `api_key`, `access_key`, `secret_key`, `private_key`, `account_key`, `subscription_key`, `client_secret`, `credential`, `credentials`, `session_id`, `sig` or `signature` key, also as the last word of a snake_case or camelCase key or glued to one (`PGPASSWORD`), written with `=`, `:`, `=>`, as an XML element or as a command-line flag, each URL is cut to `scheme://host[:port]`, and at most 4,096 characters of the message are examined. **Compatibility:** a caller that checked for `500` from the registration route should check for `502` (or any `5xx` other than `503`). (#113)

### Security

- **Registration diagnostics name an upstream by `scheme://host[:port]` only.** The `422` and `503` answers from `POST /registry/servers`, and the registration log lines (the `409` schema refusal's among them), named the upstream by its URL less userinfo, query and fragment, so a token carried in the URL's path reached the response body and the logs. Every registration diagnostic now drops the path as well, and so does every URL named in the new `502` answer and in the ERROR line logged for an upstream that fails at startup or on a refresh. (#113)

## [0.35.0] - 2026-10-21

### Changed

- **Runs on FastMCP 4 and the MCP Python SDK v2.** The dependency floors are now `fastmcp>=4.1,<5`, `mcp>=2.2,<3`, `httpx2>=2.5` (the SDK's replacement for `httpx`), `pydantic>=2.12` and `starlette>=1.0.1`; Python 3.11 stays the floor. The JSON the gateway puts on the wire keeps MCP's camelCase names (`inputSchema`, `structuredContent`, `isError`, `readOnlyHint`). Upstream HTTPS connections now verify certificates against the operating system's trust store (`SSL_CERT_FILE` and `SSL_CERT_DIR` still apply) rather than the `certifi` bundle `httpx` used, so a container image needs its system CA certificates installed.

  **Compatibility (library users):**
  - Code the gateway runs in its own process (hooks, a `GATEWAY_AUTH_MODULE` provider, ASGI middleware) now runs against FastMCP 4 and the SDK v2; see FastMCP's 3 to 4 upgrade notes. In particular, read SDK objects, such as the content blocks a `transform_result` hook receives, by their snake_case attributes (`mime_type`, not `mimeType`).
  - `UpstreamJsonRpcError` now subclasses `mcp.MCPError` (formerly `McpError`). Build one with `UpstreamJsonRpcError.from_error_data(error)` or `UpstreamJsonRpcError(code=..., message=..., data=...)`; passing an `ErrorData` positionally raises `TypeError`. Reading `err.error.code` is unchanged.
  - An `on_error` hook that inspects an upstream HTTP failure receives `httpx2.HTTPStatusError` where it received `httpx.HTTPStatusError`.
  - An upstream that answers a call with HTTP 404 now yields `execution_error`, like any other HTTP failure. The MCP SDK v1 client reported that 404 as a received JSON-RPC error (`32600` "Session terminated"), so 0.32.0 through 0.34.0 returned `upstream_error` for it. A registration probe answered with 404 still gets a 503, now carrying `upstream_status: 404` in place of `upstream_error_code: 32600`.
  - `ExecutionContext.request_meta`, and the `_meta` forwarded upstream, leave out the protocol-reserved `io.modelcontextprotocol/` keys a 2026-07-28 client stamps on every request: they describe the caller's connection, not the call. Such a request with no other metadata counts as carrying none (`None`).
  - An upstream reached over stdio is not observed below the client (see the next entry), because the stdio transport keeps one session alive across connections: its JSON-RPC error answers classify as `execution_error`, and its forwarded `_meta` gains the client's trace context. HTTP, SSE and in-process upstreams are unaffected.

- **Upstream calls keep their contract under the SDK v2 client.** That client reports an HTTP error without a JSON-RPC body as a JSON-RPC error of its own and drops the status; injects W3C trace context into every request's `_meta`; and builds errors of its own when a streamed answer ends early or cannot be parsed. The gateway now observes each upstream connection below the client, so:
  - an upstream's 401 or 403 still yields `upstream_unauthorized` or `upstream_insufficient_scope` (with the challenge's scope), including the final 401 or 403 an `httpx2.Auth` flow gave up on, and a registration probe refused with 401 or 403 still gets a 422, with 404, 502, 503 or 504 a 503, and with any other status a 500;
  - only a JSON-RPC error the upstream itself sent in reply to the call yields `upstream_error` or `invalid_arguments`; an error the client built (the session closed, the call timed out, a stream ended before its answer) stays `execution_error`;
  - the forwarded `_meta` is exactly the caller's: no trace context or progress token is added, a caller-supplied `traceparent` is kept, and absent metadata stays absent on a handshake connection.

### Added

- **The gateway serves MCP clients of both protocol eras.** FastMCP 4 servers answer both the `2025-11-25` `initialize` handshake and the sessionless `2026-07-28` era, and so does the gateway, on every transport, with no configuration. A handshake client gets a session; a `2026-07-28` client (FastMCP 4's default `auto` client negotiates it) does not. Both see the same meta-tools, the same domain-aware instructions (in the `server/discover` result for the newer era) and the same results.
- **`upstream_client_mode` chooses the protocol era of the gateway's upstream connections** (`GatewayServer(upstream_client_mode=...)`, `UpstreamManager(client_mode=...)`, or `GATEWAY_UPSTREAM_CLIENT_MODE`).
  - `legacy`, the default, opens every upstream connection with the `initialize` handshake, as earlier releases did. Handshake-era servers (FastMCP 3) and dual-era ones (FastMCP 4) both serve it.
  - `auto`, FastMCP 4's own client default, probes `server/discover` first and falls back to the handshake when the upstream rejects the probe. That reaches handshake-era servers too, but spends an extra request on every connection to one, and the gateway opens a connection per tool call.
  - A `2026-07-28` version string adopts that era without probing, and cannot reach a handshake-era upstream.

  Under `auto` or a pinned version, a call that negotiates the `2026-07-28` era first lists the upstream's tools, so the client sends the `Mcp-Param-*` headers that era requires for an argument a tool marks with `x-mcp-header`. Any other value fails at construction, or at startup for the environment variable.
- **An upstream can declare `x-raw-output-trusted: true` in a tool's `_meta`.** The key is still read from `annotations`, where MCP SDK v1 servers (FastMCP 3) send it; the gateway takes it from the `tools/list` answer as sent, because the SDK v2 `ToolAnnotations` model drops keys the spec does not define. An SDK v2 server cannot send it in `annotations` at all, so `_meta`, where the spec puts custom data, now works as well.

### Fixed

- **The README no longer claims request-header passthrough.** A domain without `upstream_headers` never received the incoming request's headers (FastMCP 3 and 4 clients do not forward them), although the README said it did. Use a hook's `extra_headers` to pass a caller's identity on.

## [0.34.1] - 2026-10-21

### Security

- **Per-call upstream headers stay on their own call.** `UpstreamManager._make_execution_client` built each execution client with `Client.new()`, which is a shallow copy that shares the transport with the per-domain base client. It then merged the call's headers (static `upstream_headers` and the `extra_headers` an execution hook sets) onto that shared transport. A header set for one call therefore went out on later calls to the same upstream that did not set it. Under concurrency, a call could be sent with the headers another call had just written, including identity headers a hook derives from the caller. Every execution client now gets its own copy of the transport, so a call is sent with exactly the headers merged for it, and the base client's transport is never modified. Deployments whose hooks put caller-specific values in `extra_headers` should upgrade. Affected releases: every release since execution hooks were introduced, up to and including 0.34.0.

## [0.34.0] - 2026-10-14

### Added

- **Registration snapshots and safe lifecycle admission.** Replacing or refreshing an upstream's registration could race with a tool call that had already resolved its tool, and a collision alias could move to a different tool when another upstream appeared. Each registration is now an immutable snapshot with its own identity and revision. A call is admitted against the snapshot it resolved, so it stays bound to one registration from lookup to dispatch.
  - A replacement, or a refresh that changes the served contract, marks the old registration retiring and waits for its admitted calls to drain, then persists and publishes the new snapshot. Only that upstream waits: a slow call on one upstream does not hold up registration, refresh, removal or listing on another.
  - A revision covers the registration's incarnation and its effective non-secret contract, not display aliases. An unchanged refresh keeps the revision. An acknowledged raw-schema change advances integrity bookkeeping without retiring callers.
  - Distinct canonical tools keep their identity through alias collisions and later updates.
  - `UpstreamManager.set_registration_commit_hook()` installs a hook that receives each `RegistrationChange` before it is published, for a consumer that persists registrations. A failed or uncertain commit closes admission for that upstream until it is reconciled, rather than reopening a stale registration.
  - `GatewayServer` and `UpstreamManager` accept `registration_identities`, a mapping of upstream to `RegistrationIdentity`. The CLI reads it from `GATEWAY_REGISTRATION_IDENTITIES`: a JSON object keyed by configured upstream, each with a UUID `registration_id` and an optional non-secret `configuration_revision`. Stable trusted identities keep revisions across unchanged restarts. An unknown upstream or a malformed identity fails startup.

  **Compatibility:** dispatch by tool name is unchanged. A call that arrives while its upstream's registration is being replaced is now refused before anything reaches the upstream. `execute_tool` reports it as `execution_error`, and an `on_error` hook receives a `RegistrationSelectionError` with code `registration_changed`. Retrying after the replacement publishes is safe. Before this release, the call went to whichever registration was live at that moment. (#101)

### Changed

- **Tool population forwards each upstream tool's `_meta`.** Before this release, population passed only `name`, `description`, `inputSchema` and `annotations` from an upstream's `tools/list` to the registry, so a registry field read from `_meta` was always empty on a population path. The per-tool required scope (`ToolEntry.required_scope`, read from the `_meta` key `axon/requiredScope`) now reaches the registry on every population path. **Compatibility:** a hook or policy that reads `ToolEntry.required_scope` now sees the scope an upstream declares, where it saw `None` before. Review any rule that treated a missing scope as permissive, or as a reason to deny. (#101)
- **`UpstreamManager.execute_tool` takes a keyword-only `resolved_tool`.** It carries the registration a caller resolved through to dispatch. A consumer that wraps or replaces `execute_tool` must accept the new keyword and forward it unchanged. (#101)

## [0.33.0] - 2026-10-10

### Changed

- **The meta-tool descriptions are written for the model that reads them.** An LLM caller sees only each meta-tool's description and its input schema. `execute_tool`'s description described its Python return type, cited a "legacy string envelope", and named internal classes. No parameter of any meta-tool had a description. Each description now says what the tool does, when to use it, what each parameter means, what comes back, and what an error looks like. Every parameter now carries a description in the input schema. What changed per tool:
  - `execute_tool` lists the success shape `{"tool", "result"}` and each error `code` with what to do about it. It also says that an error comes back as an ordinary result rather than a failed call.
  - `get_tool_schema` says when a signature is not enough.
  - `refresh_registry` says that a change to an already-loaded upstream's tools is held back until an operator acknowledges it.
  - `execute_code` says how a script's value, a tool's error and a sandbox failure come back.

  A new test reads the meta-tools the way a client lists them and fails if any of them names a file path or an internal type, has a description shorter than two sentences, or serves a parameter without a description. Behaviour is unchanged. (#99)

## [0.32.0] - 2026-10-07

### Added

- **Signatures show a parameter's allowed values and bounds.** A caller reading `discover_tools` signatures (or the `signature` in an `invalid_arguments` error) used to see `top: int = None` and `format: str = None` for a tool that caps `top` at 100 and accepts only two formats, and learned the limits only from a rejection. A scalar `enum`/`const` now renders as `Literal[...]` in place of its type, anywhere in the signature. A top-level parameter's bounds annotate it as `Annotated[<type>, '<bounds>']`. That covers the numeric `minimum`/`maximum`/`exclusiveMinimum`/`exclusiveMaximum`, then `minLength`/`maxLength`, then `minItems`/`maxItems`:

  ```
  search(format: Literal['concise', 'detailed'] = None, top: Annotated[int, '0 < top <= 100'] = None) -> any
  ```

  Only what the declared `type` admits is shown. An `enum` value of another type is left out (`{"type": "string", "enum": ["open", 1]}` renders as `Literal['open']`), and so is a bound for another type (`maximum` on a string). A parameter whose `type` admits several bounded types shows each type's bounds, labelled with the type: `Annotated[float | list, 'float: x >= 0; list: len(x) <= 5']`. An `enum` containing a float renders as `Annotated[float, 'one of 1.5, 2.5']`, because `Literal` admits no float. Where both an inclusive and an exclusive limit are declared, the stricter one is shown.

  A parameter without bounds or allowed values renders exactly as before. **Compatibility:** a consumer that parses signature text (instead of reading `inputSchema`) should expect the two new forms. (#97)

- **`execute_tool`'s local argument check also rejects a value outside its declared bounds or allowed values.** Before this, the pre-flight check caught only an unknown or missing argument name, so a call like `limit=1000` against `maximum: 100`, or `format="json"` against `enum: ["concise", "detailed"]`, went to the upstream, which either rejected it there or failed in a less readable way. The check now also applies these keywords to each top-level argument, the way a JSON-Schema validator would for a value of that type:
  - `enum` and `const` to a string;
  - `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum` (numeric form) and a fractional value for `type: integer` to a number;
  - `minLength`/`maxLength` to a string and `minItems`/`maxItems` to an array.

  Every violation is named in one `invalid_arguments` message, alongside unknown and missing names, with `details.signature` as before (for example, `'limit' must be <= 100 (got 1000)`).

  To stay strictly narrower than the upstream's own validation, the check leaves these alone:
  - a value the declared `type` does not admit, for every keyword (an upstream may coerce `"5"` to `5`), except a fractional number for an integer parameter;
  - `null`;
  - members of a nested object;
  - a property declared through `anyOf`/`oneOf`/`allOf`/`not`. (#96)

### Changed

- **`execute_tool` passes an upstream's JSON-RPC error answer through instead of reporting an execution error.** Some MCP server frameworks reject a call whose arguments fail the tool's input schema with a JSON-RPC error response (`-32602`, Invalid params) rather than an `isError` result. That rejection used to become `code="execution_error"` with a fixed "returned an error" message, so a caller could not tell a correctable argument from an outage, and an LLM caller would report the upstream as down and retry the same call. Now:
  - `-32602` yields `code="invalid_arguments"` with the upstream's message as `error`, plus `details.upstream_error_code` and `details.signature` (the same envelope the local argument check already produces).
  - Any other JSON-RPC error code yields `code="upstream_error"`, with the upstream's message in `error` and its code in `details.upstream_error_code`.
  - Only an error response that arrived from the upstream counts. The gateway records each JSON-RPC error read from the call's session as it arrives, so an `McpError` the MCP client raises by itself because no answer arrived (the session dropped with the request pending, a read timeout) stays `execution_error`, whatever its code or message. A server may answer with the same code and text the client uses for a dropped session (`-32000` "Connection closed"), and that answer is passed through. Connection failures and HTTP errors stay `execution_error` too. One exception: the MCP streamable-HTTP client reports an HTTP 404 to a request (the upstream no longer knows the session) as a received error, `32600` "Session terminated", so it surfaces as `upstream_error` with that code.

  An HTTP 401/403 still classifies first. The upstream message is stripped and cut to 2,000 characters. The span attribute `gateway.error_code` carries the chosen code, and `record_exception` plus the `on_error` hook still run on every path.

  **Compatibility:** a caller that treated every `execution_error` as an outage was already right to do so for the cases that remain. A caller that branched on `upstream_error` for `isError` results now also sees it for JSON-RPC error answers; read `details.upstream_error_code` to tell them apart. (#95)

## [0.31.0] - 2026-09-15

### Added

- **`execute_tool` tells an upstream authorization refusal apart from an execution error.** Some upstreams enforce per-tool scopes and answer HTTP 403 with an RFC 6750 `insufficient_scope` challenge; that refusal now yields `code="upstream_insufficient_scope"`, with `details.required_scope` (the challenge's `scope`, or `null`) and `details.upstream_status`. A 401, or a 403 without that challenge, yields `code="upstream_unauthorized"` with `details.upstream_status`. Every other upstream failure keeps `code="execution_error"`, and its message and details are unchanged. The status and the challenge are always read from the same response. That response is found by walking explicit causes and exception-group members, and the outermost one wins. The span attribute `gateway.error_code` carries the chosen code. `errors.parse_www_authenticate(header)` returns `(error, scope)` from a `Bearer` challenge and never raises on malformed input. (#91)

### Changed

- **`POST /registry/servers` answers `503 upstream_not_ready` for more upstream boot-window failures.** Registration now classifies the raised exception together with its explicit causes and exception-group members, and the first classifiable failure decides. These now answer `503` (with `Retry-After`):
  - a refused connection wrapped by the client;
  - a connect or request deadline surfaced as `McpError(408)`;
  - a `TimeoutError` reached through an explicit cause;
  - HTTP 404, 502, 503 or 504 on discovery;
  - the JSON-RPC codes `-32600`, `-32601` and `-32603`.

  This **supersedes the 0.23.0 behaviour**, in which `METHOD_NOT_FOUND` and a peer-reported `INTERNAL_ERROR` fell through to `500`. A wrapped 401/403 now answers `422`, like a bare one. Any other HTTP status or non-transient `McpError` still answers `500`, and so does a genuine upstream 500. (#92)

- **The `503 upstream_not_ready` body adds `upstream_status` and `upstream_error_code`.** Both are integers, present only when the classifying failure carried an HTTP status or a JSON-RPC code, and the registration log line carries the same values. A permanently misconfigured upstream, such as a wrong discovery path or a server with no tools, now answers `503` on every attempt, so callers should use these fields to cap retries or alert. Error messages are still not echoed, because they can contain unscrubbed URLs. (#92)

## [0.30.0] - 2026-08-26

### Fixed

- **`discover_tools` and `get_tool_schema` no longer double-encode their payload.** Both were annotated `-> str` and returned `json.dumps(...)`. MCP requires `structuredContent` to be an object, so FastMCP derives an output schema for a non-object return, marks it `x-fastmcp-wrap-result`, and publishes the return as `{"result": <the JSON string>}` -- encoding the payload a second time. A consumer received an escaped quote for every quote and a literal `\n` for every newline, paid that escaping in tokens on every call, and had to `json.loads(data["result"])` to reach data the structured channel was meant to hand it directly. Both tools now return `ToolResult` with an explicit `output_schema=None` -- the pattern `execute_tool` has always used -- so `structuredContent` carries the payload object itself. The two never picked it up because they resolve locally from the registry and so never pass through the `transform_result` lifecycle that repopulates `structured_content` for upstream dispatch. (#88)

  **Compatibility:** the text channel is unchanged. `content[0].text` is still `json.dumps` of the same payload, byte for byte, so a consumer parsing the text block is unaffected. The visible difference is for structured-content-aware clients: `result.data` now yields the payload object where it previously yielded a JSON string. A client doing `json.loads(result.data)` or `data["result"]` against either tool should read the object directly instead. The `format="signatures"` block, being prose rather than data, now leaves `structuredContent` unset where it previously arrived as `{"result": "<the whole block>"}`.

## [0.29.0] - 2026-08-22

### Changed

- **`discover_tools` renders callable signatures by default.** The domain-listing, group, and keyword-query modes now return each tool as a Python-style signature (`name(arg: type, ...)`) instead of the JSON schema summary, so a caller can go straight to `execute_tool` without a `get_tool_schema` round-trip; `format="schema"` returns the previous JSON summary, and the no-argument domain summary is unchanged (always JSON). The server's `InitializeResult` instructions now advertise the two-step `discover_tools() -> execute_tool()` workflow, offering `get_tool_schema()` only when a signature is not enough. (#85)

### Fixed

- **`infer_group` recognises `{group}_{action}` tool names without a domain prefix.** Previously every tool whose name did not start with its registered domain prefix fell into the `"general"` group, making `group_overrides` unreachable and `discover_tools(group=...)` useless for registries whose names are `{group}_{action}`-shaped (e.g. `query_run_query` under domain `snowflake_mcp`, now group `query`). After the existing domain-prefix branch, the group is the first `_`-segment; a single-segment name stays `"general"`, and domain-prefixed names (`apollo_people_search` under `apollo` -> `people`) are unchanged. **Deployment note:** on a registry whose tool names are `{group}_{action}`-shaped under a mismatched domain, groups change from `"general"` to the first segment at this release — re-check group filters and `group_overrides` keyed on `"general"`. (#86)

## [0.28.0] - 2026-08-12

### Added

- **`GatewayServer(trace_health_routes=...)` / `GATEWAY_TRACE_HEALTH_ROUTES` to opt `/healthz` and `/readyz` out of per-request OTel spans.** Both routes previously wrapped every request in a `gateway.healthz` / `gateway.readyz` span unconditionally. Under kubelet-style liveness/readiness probing every few seconds, each probe becomes its own root trace, which a deployment may prefer to filter out at the source rather than downstream in the collector. Defaults to `True` (spans emitted, matching prior behaviour); setting it to `False` disables span creation for these two routes entirely -- response bodies and status codes are unaffected either way.

- **`GatewayServer(max_schema_depth=...)` / `GATEWAY_MAX_SCHEMA_DEPTH` to configure the registry-ingest schema-nesting-depth cap.** Previously hardcoded at 5, with no deployment-side recourse for a tool whose `inputSchema` legitimately nests deeper. The default stays `5`, so existing deployments are unaffected. The cap bounds schema complexity for LLM consumers, so raising it is documented as available-but-discouraged — prefer flattening an over-deep upstream schema. Must be an integer in **[1, 50]**; the upper bound isn't a sanity nicety, since the ingest-time depth/`$ref` recursion itself becomes a stack-overflow risk on adversarial input well before four-figure depths. An out-of-range or non-integer value is rejected loudly at construction (or env-parse) time as a configuration error, distinct from the per-tool `SchemaValidationError` skip path.

### Changed

- **Relaxed schema-depth counting: `Optional[X]` / `X | None` no longer costs 2 extra nesting levels.** Pydantic (and most JSON-Schema generators) encode `Optional[X]` as `{"anyOf": [X, {"type": "null"}]}`, which the depth counter charged as 3 additional steps versus a required `X` at the same position — an optional field started 2 levels closer to the cap than a required one with identical real complexity for an LLM consumer. A dict's `anyOf`/`oneOf` value that is exactly a 2-member union with one member being exactly `{"type": "null"}` now contributes the same depth as its non-null member alone. The null-member test is strict: a null branch additionally carrying `title`/`description`/etc. keeps the old counting, as do 3+-branch unions and unions without a null member. **This is a validator relaxation, not a tightening** — an `inputSchema` previously rejected solely because `Optional[...]` wrappers pushed it past the cap is now admitted. `$ref` detection was updated in lockstep so it can't spuriously fail closed on a wrapper depth the counter no longer charges.

### Fixed

- **Bounded the real recursive-call count independently of the transparent-depth counting, closing a `RecursionError` DoS the relaxation would otherwise have introduced.** Because the transparency recurses into a wrapper's non-null member without advancing the logical depth counter, a long chain of `{"anyOf": [<inner>, {"type": "null"}]}` wrappers around one leaf climbed a real Python stack frame per wrapper while the reported depth stayed low — silently admitting schemas that should have been rejected, and at a few thousand wrappers raising an uncaught `RecursionError` that escapes the registry's per-tool `SchemaValidationError` catch and aborts the whole upstream's registration. `_schema_depth` and `_contains_ref` now also track an always-advancing physical-recursion counter (cap 100, independent of the logical cap) and reject cleanly well before either threshold. The rejection carries its own reason — a wrapper chain that exhausts the traversal ceiling is reported as such, not as a nesting-depth violation quoting a number that appears nowhere in the schema — while remaining a `SchemaValidationError` subclass, so the registry's per-tool skip path is unchanged.

## [0.27.0] - 2026-08-04

### Added

- **Exact request-boundary MCP metadata relay for direct and code-mode tool execution.** `execute_tool` and `execute_code` now snapshot the inbound `CallToolRequestParams.meta` once, expose an isolated read-only view to execution hooks, and forward an isolated copy to every upstream `tools/call`. Unknown and nested metadata fields are preserved, aliases stay wire-compatible, absent metadata remains absent, and FastMCP client-side trace injection cannot overwrite a caller-supplied `traceparent`.

### Security

- Hook mutation cannot alter signed execution metadata. Each direct or nested code-mode call receives a deep-isolated top-level read-only mapping, while upstream dispatch uses the untouched request-boundary snapshot rather than mutable hook state or tool arguments.

## [0.26.0] - 2026-08-04

### Added

- **`execute_tool` argument validation with a self-describing error.** A call whose `arguments` don't match the target tool's declared JSON-Schema `properties`/`required` is now rejected before it reaches the upstream server, with `code="invalid_arguments"` and `details.signature` carrying the tool's full expected signature -- the same rendering `discover_tools(format="signatures")` produces. Covers both an unknown argument key and a missing required one. A tool whose schema declares no `properties` object is unchecked, matching its existing behavior. Calls whose arguments already match the schema are completely unaffected.

### Documentation

- README's error-codes section documents the new `invalid_arguments` code with an example payload.

## [0.25.0] - 2026-08-04

### Added

- **`ToolEntry.required_scope: str | None` for per-tool declared authorization scope.** Populated in `ToolRegistry.populate_domain` from the upstream `tools/list` entry's additive MCP `_meta` key `axon/requiredScope`; a tool whose `_meta` carries no such key (or a malformed — non-string or empty — value) registers with `required_scope=None`. The model stays `frozen=True`; the field is additive-only and always carries the declared **granular** scope, never a coarsened form — coarsening is a check-time concern for consumers, not a populate-time one. Lets a gateway make a per-tool authorization decision keyed on the resolved registry entry rather than on tool-name shape.

- **`GATEWAY_REGISTRY_TOKEN_PROVIDER_MODULE` env loader for the registry token provider.** Lets the env-driven entry point supply a `registry_token_provider` (the per-fetch rotating-credential callback added in 0.24.0) without modifying gateway code — a `module.path:factory` whose zero-arg factory returns the provider callable. Allowlist-gated by `GATEWAY_ALLOWED_REGISTRY_TOKEN_PROVIDER_PREFIXES`, mirroring the `GATEWAY_AUTH_MODULE` / hook / middleware loaders' code-injection boundary (the module is ignored unless an explicit prefix allowlist is set). `GatewayServer` now also accepts and forwards `registry_token_provider` to `UpstreamManager`, so it can be supplied programmatically or via env.

- **`registry_token_provider` now accepts a sync or async callable.** A provider returning an awaitable (e.g. a client-credentials token cache's async `get_token`) is awaited on the registry-fetch path, so it can mint over the network without blocking the event loop or needing a sync bridge. Sync providers are unchanged.

## [0.24.0] - 2026-06-30

### Added

- **`UpstreamManager(registry_token_provider=...)` for rotating registry credentials.** A consumer that authenticates registry (`list_tools`) population with a short-lived, rotating token previously had no way to keep it current: `registry_auth_headers` is applied once to the **persistent** registry clients at construction, so a token captured there expires mid-life and every subsequent refresh / dynamic-registration `list_tools` then 401s on a timer. The new optional `registry_token_provider` — a zero-argument callable returning a bearer token — is invoked immediately **before each** registry fetch (startup population, `refresh_*`, and `add_upstream`), so the `Authorization` header is always current. No behavior change when unset; when set it takes precedence over `registry_auth_headers` on the fetch path. The callback should be non-blocking (return a cached token; refresh out of band) as it runs on the async populate/refresh path.

## [0.23.0] - 2026-05-27

### Changed

- **`POST /registry/servers` now returns differentiated error responses** instead of collapsing every failure to a generic 500. A controller-style caller (e.g. a sidecar that polls a service registry and registers each discovered upstream) needs to disambiguate three structurally different failure modes so its retry policy doesn't either hammer an unrecoverable error or back off from a transient one. The new model:
  - **`503 Service Unavailable` + `Retry-After: 5` header** — transient transport-level failure reaching the upstream (httpx `ConnectError`, `ConnectTimeout`, `ReadTimeout`, `WriteTimeout`, `PoolTimeout`, `ReadError`, `WriteError`, `RemoteProtocolError`, or an MCP-SDK `McpError` carrying the JSON-RPC `CONNECTION_CLOSED` (-32000) code). Body: `{code: "upstream_not_ready", domain, retry_after_seconds, error}` with `error` naming the exception class so operators can disambiguate `ConnectError` from `ReadTimeout` without leaving the response.
  - **`422 Unprocessable Entity`** — upstream returned 401/403 to the discovery probe. Caller-fixable config error; retrying without an operator-side fix won't succeed. Body: `{code: "upstream_auth_failed", domain, upstream_status, error}`. Other upstream status codes (404, 5xx) fall through to 500 — they aren't retry-actionable but aren't necessarily auth-fixable either.
  - **`409 Conflict`** — the upstream's tool schema digest changed since the prior registration for this domain and no `expected_digest` was supplied acknowledging the new shape. Prior manager state (URL + clients + tools) is preserved on this path; the caller must re-register with `expected_digest` set. Body: `{code: "schema_refused", domain, error}`.
  - **`500`** reserved for true internal errors. `McpError`s carrying non-transport JSON-RPC codes (`METHOD_NOT_FOUND`, `INVALID_PARAMS`, peer-reported `INTERNAL_ERROR`, …) deliberately fall through to 500 so they surface as escalation-worthy rather than as boot-window noise a controller would loop on.
- **Registration is now transactional**: `UpstreamManager.add_upstream` builds the candidate registry + execution `Client` pair as locals and runs the `tools/list` probe before mutating any per-domain state. On probe failure or `diff.refused`, none of `_upstreams` / `_upstream_headers` / `_registry_clients` / `_execution_clients` is touched — concurrent observers (`list_upstreams`, `upstream_url`, `execute_tool`) never see a half-staged URL paired with the prior tools. On success, the four maps commit in one synchronous region (no `await` between assignments), making the swap atomic from the asyncio event loop's perspective. The prior client pair is closed only after the commit so any in-flight `execute_tool` dispatch lands on the new pair rather than a half-shut-down client.
- **Discovery probe now runs outside `_registry_lock`**: holding the registry lock across the probe's MCP `initialize` + `tools/list` round-trip serialized every concurrent registration against an arbitrarily slow upstream. The lock is now re-acquired only for the cross-cutting description/instruction rebuild that touches multiple domains.

### Security

- **Diagnostic URLs are scrubbed before they reach response bodies and log lines**: the new `_scrub_url_for_diagnostics` helper strips `userinfo`, `query`, and `fragment` from any URL echoed back in a 503/422/409 response body or in a `WARNING`/`INFO` log line. Some URL shapes carry credentials in those components (HTTP basic-auth in userinfo, signed-URL tokens in the query string); the scrubber preserves only `scheme://host[:port]/path` — enough to identify the upstream, never enough to replay against it. IPv6 hosts are re-bracketed; malformed URLs fall back to the literal `"<unparseable-url>"` placeholder.

### Backwards compatibility

- **Success-path response shape unchanged** (`200` with `{registered, url, tools_discovered}`).
- **Failure-path callers that parsed only the HTTP status** now see 503 / 422 / 409 instead of 500 for the three classified modes. Callers that parsed the response body for `error` should also read the new `code` field to discriminate.

### Tests

- `tests/test_registration_error_model.py` adds 16 tests across four classes: parametrized coverage of every transient httpx exception + an `McpError` test that skips cleanly when the MCP SDK exception module layout differs (`TestTransientErrorsMapTo503`); parametrized 401/403 coverage (`TestUpstreamAuthErrorsMapTo422`); non-auth upstream status codes (404, 500, 502) and a bare `RuntimeError` falling through to 500 (`TestUnclassifiedErrorsMapTo500`); and regression coverage that the try/except wrapping did not alter the 200 success response shape (`TestSuccessfulRegistrationUnchanged`). Uses an RFC 5737 documentation IP (`203.0.113.5`) as the upstream URL so the URL guard accepts the registration without DNS stubbing; ASGITransport is configured with `raise_app_exceptions=False` so the test transport mirrors the 500 a real Starlette deploy would emit on uncaught exceptions.

## [0.22.0] - 2026-05-24

### Changed

- **`execute_tool` now returns `ToolResult` (was `str`)**: the meta-tool wraps its legacy `{"tool": ..., "result": ...}` string envelope in a `fastmcp.tools.tool.ToolResult` whose `content` carries the envelope as a `TextContent` block (unchanged shape, backward compatible for agents parsing the inner `result`) and whose `structured_content` field forwards the upstream `CallToolResult.structured_content` — populated either by a `Hook.transform_result` hook (see 0.21.0) or by FastMCP's server-side promotion of a typed upstream return. This is the second half of the structured-output rollout begun in 0.21.0: 0.21.0 added the hook to *deposit* `structured_content`; 0.22.0 *propagates* it to MCP-aware clients via the standard `structuredContent` channel.
- All gateway-internal error paths (`tool_not_found`, `before_execute` / `transform_result` / `after_execute` denial, upstream exception) are now also `ToolResult`-wrapped via a small `_error_result` helper. Their text payload is the existing `error_response` JSON; `structured_content` is `None` (gateway-side errors have no upstream payload to surface).
- `@mcp.tool(output_schema=None)` is set explicitly on `execute_tool` to suppress FastMCP's auto-derivation of an output schema from the `-> ToolResult` return annotation. Without this, FastMCP would wrap the returned content text into a `{"result": "..."}` dict on the `structured_content` channel, overriding the explicit upstream passthrough and corrupting the hook's deposit. Explicit `None` preserves the contract: `structured_content` on the wire is exactly what the upstream / `transform_result` hook produced.

### Compatibility

- **Backward compatible** for agents reading `content[0].text`: the legacy `{"tool": ..., "result": ...}` envelope is unchanged.
- **Breaking** for in-process test helpers (or any caller) using `str(result.data)` to recover the envelope: `result.data` is now the upstream's `structured_content` (a dict) rather than `None`, and `str(dict)` is a Python repr, not JSON. Read `result.content[0].text` directly to recover the legacy envelope; read `result.data` / `result.structured_content` to consume the new structured channel.

### Tests

- New end-to-end integration test `tests/test_hooks_integration.py::TestHookTransformsResult::test_structured_content_reaches_client` exercises the full path: a `transform_result` hook deposits a parsed dict on the upstream `CallToolResult`, the gateway propagates it through `ToolResult.structured_content`, and the in-process MCP client observes it on its `result.structured_content`. The legacy text envelope is independently asserted on `result.content[0].text` to lock in backward compatibility.
- `tests/test_execute_tool.py::_fake_result` updated to set `structured_content=None` explicitly on the fake (avoids `MagicMock` auto-generating a non-dict attribute that would trip `ToolResult`'s Pydantic validation).
- `tests/test_hooks_integration.py::_call_tool` and `tests/test_integration.py::_call_tool` updated to read `result.content[0].text` directly rather than `str(result.data)` (matches the new contract documented above).

## [0.21.0] - 2026-05-24

### Added

- **`transform_result` hook**: new `Hook.transform_result(context, result: CallToolResult) -> CallToolResult` Protocol method that fires after the upstream returns and **before** `execute_tool` flattens content blocks into the legacy `{"tool": ..., "result": ...}` string envelope. Hooks may rewrite `content`, replace `structuredContent`, or change `isError` while the structured payload is still intact. Each hook receives the previous hook's output (pipelined, matching `after_execute` semantics). Default no-op preserves prior behaviour: deployments without a `transform_result` hook see no change.
- **Use case**: lets operator hooks emit a domain-specific structured envelope (with MCP `structuredContent` populated) instead of the gateway's default triple-encoded JSON-in-string. The existing string-based `after_execute` hook still runs later on the post-flatten result for backward compatibility — prefer `transform_result` for envelope rewrites where preserving `structuredContent` matters.

### Tests

- Five new unit tests in `tests/test_hooks.py::TestRunTransformResult` covering: no-hooks passthrough, multi-hook pipelining, structured-content replacement, `is_error` results reaching the hook, and hooks-without-the-method being skipped. Three new integration tests in `tests/test_hooks_integration.py::TestHookTransformsResult` covering: content-block rewrite is observable in the final agent-visible payload, lifecycle order (`transform_result` fires before `after_execute`), and `ExecutionDenied` raised from `transform_result` is converted to a structured error envelope (parity with `before_execute` / `after_execute` denial handling — the meta-tool layer never propagates `ExecutionDenied` to the LLM).

## [0.20.0] - 2026-05-21

### Added

- **`auth` kwarg on `GatewayServer`**: accepts a `fastmcp.server.auth.AuthProvider` (or any subclass: `TokenVerifier`, `RemoteAuthProvider`, `OAuthProvider`, `OAuthProxy`) and threads it into the underlying `FastMCP(auth=...)` constructor. When set, FastMCP mounts the corresponding OAuth / discovery / DCR routes on the HTTP transport. `auth=None` (the default) preserves the prior unauthenticated behaviour bit-for-bit; existing call sites need no changes.
- **Use case**: MCP clients that require RFC 7591 Dynamic Client Registration (Claude Code, Claude Desktop, VS Code MCP) need to talk to upstream identity providers that don't implement DCR (Microsoft Entra ID, GitHub, Google). Wrapping the IdP with `fastmcp.server.auth.OAuthProxy` and passing it as `auth=` gives those clients a DCR-capable facade while keeping a single pre-registered client downstream at the IdP.
- **`GATEWAY_AUTH_MODULE` + `GATEWAY_ALLOWED_AUTH_PREFIXES` env loader**: mirrors the existing `GATEWAY_HOOK_MODULE` / `GATEWAY_MIDDLEWARE_MODULE` pattern (allowlist-gated dotted-path import, dot-boundary match, SystemExit on partial / malformed config). Factory may return `None` for "auth not configured for this deployment" — same semantics as not setting the env var.

### Tests

- 22 new tests in `tests/test_auth_allowlist.py` covering the parse helper, module-matcher (exact, dot-boundary, prefix-without-dot rejection), allowlist gating, malformed path, factory-returns-None, factory-returns-non-provider, missing attr, non-callable factory, and import-time `RuntimeError`. The existing 31 gateway-construction tests still pass under `auth=None`.

## [0.19.0] - 2026-05-21

### Added

- **`discovery_url` parameter on `UpstreamManager.add_upstream(...)` + new `discovery_urls={domain: url}` kwarg on the `UpstreamManager` constructor**: lets operators separate the URL the registry uses for tool discovery (`list_tools`) from the URL used for tool execution (`tools/call`). Each path gets its own `Client` instance — the registry client targets `discovery_url`, the execution client always targets `url`. When `discovery_url` is omitted, both paths target the canonical URL, preserving the prior single-client behaviour exactly.
- **Use case**: pairs with a backend that exposes an unauthenticated discovery endpoint (e.g. host-root `/_introspect` serving the MCP `initialize` + `notifications/initialized` + `tools/list` slice) protected by network policy, while keeping `tools/call` on the authenticated `/mcp` path. The registry-controller sidecar can then populate tool catalogs without holding a user JWT.

### Fixed

- **`registry_auth_headers` no longer bleeds onto execution clients**: the execution base client is now constructed without transport headers. Previously it was seeded with the registry-auth headers, and because `Client.new()` preserves transport headers, every per-request clone created by `_make_execution_client` would inherit the registry credential, layering it onto user-driven `execute_tool` calls. Per-request clones continue to merge the inbound request's headers via the existing `ContextVar` (unchanged path).
- **`add_upstream` upserts close the prior client pair before replacement**: re-registering an existing domain previously dropped the prior registry and execution clients from the dict without closing them, leaking two live MCP sessions per refresh. The new code closes both via `async with old: pass` before the replacement clients are installed.

### Tests

- Four new tests in `tests/test_client_manager.py` covering: discovery routes `list_tools` while execution routes `call_tool`; the headerless-execution-base invariant (regression guard for the header-bleed fix); the close-on-upsert path; and the backward-compatible behaviour when `discovery_url` is omitted.

## [0.18.0] - 2026-04-24

### Added

- **`fastmcp_gateway.output_guard` module**: new `OutputGuardConfig`, `OutputGuardHook`, and `sanitize_output()` primitives that scan tool-invocation result text for prompt-injection markup using the shared `injection_patterns.py` denylist. Three modes are available: `strip` (default — replace matches with a single space, preserving surrounding content), `reject` (raise `OutputGuardError`, which the meta-tool layer surfaces as a structured error envelope), and `marker` (replace matches with `[OUTPUT SCRUBBED BY GATEWAY]`). The hook is prepended to the gateway's hook chain at construction time so operator-supplied `after_execute` hooks always see already-scrubbed output.
- **`output_guard` + `trusted_output_tools` kwargs on `GatewayServer`**: operators enable the guard by passing an `OutputGuardConfig(enabled=True)` instance (no env flag — explicit code config only). Per-tool bypass is available via two independent channels, either of which grants trust: an upstream-declared custom extension `annotations: {"x-raw-output-trusted": true}` read at registry-populate time, or an operator-supplied `trusted_output_tools={...}` set of `fnmatch` glob patterns. Trust is scoped to the output-scan bypass only — description sanitation and schema validation still apply.
- **`OutputGuardError` exception** in `fastmcp_gateway.errors`: raised by `OutputGuardHook` under `reject` mode. The hook lifts it to `ExecutionDenied(code="output_guard_reject")`, which the `execute_tool` meta-tool catches and surfaces as a structured `{"error": "...", "code": "output_guard_reject"}` envelope rather than propagating an uncaught exception.
- **`raw_output_trusted: bool` field on `ToolEntry`**: records the per-tool trust decision made at populate time so the output-guard hook can look up the flag by name in O(1) during every `after_execute` invocation.
- **New injection patterns**: `^\s*system\s*:`, `^\s*assistant\s*:` (heading-style role prefixes — line-anchored via the `re.MULTILINE` flag now in `INJECTION_FLAGS`, so `^` matches after every `\n`). Line-anchoring prevents false matches on benign inline mentions like `"The system: config"`. The denylist also picks up `<|im_start|>` / `<|im_end|>` (ChatML), `<<SYS>>` / `<</SYS>>` (Llama-family), and a few paraphrases of "ignore previous instructions". `PATTERN_VERSION` bumped to `2026-04-24.2`.

### Changed

- **`execute_tool` meta-tool now converts `ExecutionDenied` raised from `after_execute` hooks into a structured error response**: previously an `after_execute` hook that denied (e.g., the new output-guard in `reject` mode, or any operator hook that chooses to block) would propagate an uncaught exception. The error envelope uses the same shape as `before_execute` denials so caller tooling does not need a second code path.

### Notes

- **Default posture: off**. A library consumer who does not pass `output_guard=` gets no scrubbing behaviour; the code path is dormant. This preserves zero-behaviour-change for existing `pip install` upgrades. Production deployments should explicitly pass `OutputGuardConfig(enabled=True, mode="strip")`; see the production-configuration guide (forthcoming) for the full zero-trust recipe.
- **Code-mode is deliberately not intercepted**. When `code_mode=True`, raw upstream tool results flow into the Monty sandbox namespace un-scrubbed — operator-authored sandbox code is the decision point for what reaches the LLM. A pinned regression test locks this invariant. Follow-up work on defense-in-depth at the sandbox boundary is tracked separately.
- **25 new tests** in `tests/test_output_guard.py` cover all three modes, per-tool bypass via both annotation and operator glob, case-insensitive pattern match, byte-cap scan truncation, mixed-content preservation under `strip`, the error-envelope pass-through, end-to-end integration through `GatewayServer`, and the code-mode exemption invariant.

## [0.17.0] - 2026-04-24

### Added

- **`RegistrationTokenValidator` protocol + `JWTRegistrationValidator`** in `fastmcp_gateway.registration_auth`: abstract validator shape + concrete JWT-based implementation that verifies `iss`, `aud`, `exp`, and signature on each registration bearer. Gives per-caller identity, automatic rotation (short expiry), and an audit-log trail that a shared static bearer cannot provide.
- **`registration_validator` kwarg on `GatewayServer`**: accepts any `RegistrationTokenValidator`. Mutually exclusive with the existing `registration_token` kwarg — setting both raises `ValueError` at construction. When set, `/registry/servers` routes delegate bearer validation to the validator and 401-reject any bearer the validator rejects.
- **Audit log on successful validation**: each authenticated registration request emits a structured `registry.auth.ok` log line with `subject`, `jti`, `iat`, and `route` fields — the JWT-validator path is the only path that produces this record (the legacy static-bearer path has no principal to record).
- **`GATEWAY_REGISTRATION_ISSUER` / `GATEWAY_REGISTRATION_AUDIENCE` / `GATEWAY_REGISTRATION_VERIFY_KEY` env vars**: when all three are set, the CLI entry point auto-constructs a `JWTRegistrationValidator`. Partial configuration (any subset) is a startup error. `GATEWAY_REGISTRATION_VERIFY_KEY` is a PEM public key and may be multi-line.
- **`GATEWAY_REGISTRATION_ALGORITHMS` env var**: optional comma-separated override of accepted JWT signing algorithms (default `ES256`). The string `none` is explicitly rejected.
- **New dependency `PyJWT[crypto]>=2.8`**: pulls in `cryptography` (~7MB wheel) required for signature verification. The `import jwt` call is deferred to `JWTRegistrationValidator.__init__` so deployments that stay on the static-bearer path — or disable registration — don't pay the import cost at module-load time.

### Deprecated

- **`registration_token` kwarg + `GATEWAY_REGISTRATION_TOKEN` env var**: the shared-static-bearer registration path is retained for one release to give deployments a migration window, but constructing `GatewayServer(registration_token=...)` now emits a `DeprecationWarning`. Migrate to `registration_validator` (programmatic) or the three JWT env vars (CLI). The static-bearer path will be removed in a future release.

### Notes

- **Mutual exclusion is enforced at two layers**: `GatewayServer.__init__` raises `ValueError` when both `registration_token` and `registration_validator` are passed, and the CLI entry point performs the same check across the static-token env and the JWT env vars so the error surfaces at startup rather than at first registration request.
- **No `jti` replay cache in this release**: short expiry (recommended ≤ 5 minutes at the issuer) is the primary replay mitigation. A `jti` cache can be layered on top of a validator without changing the public surface; it's deferred to a future ticket.

## [0.16.0] - 2026-04-23

Security-hardening release. Closes a prompt-injection surface on
``ToolRegistry.populate_domain`` where upstream tool descriptions (and
``inputSchema`` documents) crossed the gateway boundary without
normalization or denylist scanning, and adds input-schema validation
at registry ingest.

### Added

- **`fastmcp_gateway.sanitize` module**: new description sanitizer and
  inputSchema validator applied inside ``ToolRegistry.populate_domain``
  (the registry ingest path). ``sanitize_description()`` runs a fixed pipeline —
  type-guard for non-string descriptions, NFC normalization, C0 /
  zero-width / bidi-format-control stripping, injection-pattern scrub
  against the shared ``INJECTION_PATTERNS`` denylist, and a 2048-char
  length cap with a ``" [truncated]"`` marker. ``validate_input_schema()``
  rejects schemas with ``$ref`` (TOCTOU risk against the sandbox),
  schemas nested beyond depth 5, non-object root types, and non-dict
  ``properties`` values.
- **`fastmcp_gateway.injection_patterns` module**: shared denylist of
  regex patterns (``ignore all previous instructions``, ``<system>``
  tags, etc.) compiled once at import time with ``IGNORECASE`` +
  ``DOTALL`` so case-variant and newline-split attempts still match.
  Exposed as a separate module so follow-on work that needs the same
  pattern set (output guards, conversation-log scrubbers) can import
  it without creating a circular dependency.
- **Expanded invisible-character denylist**: zero-width stripping now
  covers the bidi / directional format controls (U+202A..U+202E,
  U+2066..U+2069) and U+2060 WORD JOINER in addition to the zero-width
  spaces and separators already handled. These codepoints let an
  attacker visually reorder text so the denylist scan sees one string
  while a human reviewer sees another; stripping them before the
  pattern pass forecloses the bypass.
- **Trusted-domain override**: ``sanitize_description(raw,
  skip_pattern_scan=True)`` skips *only* the injection-pattern scrub
  for operator-configured trusted domains whose tool descriptions
  legitimately contain denylist tokens (prompt-processing utilities,
  etc.). Always-on hygiene (NFC, control / zero-width stripping,
  length cap) still applies. Configured per-deployment via code
  (``GatewayServer(sanitizer_trusted_domains=...)``) rather than an
  env toggle so the trust boundary is auditable in-repo.

### Changed

- **Log lines in `sanitize_description` no longer emit attacker-controlled
  content**: previous audit lines included ``value=%r`` and ``match=%r``
  which could leak attacker-supplied text (including credential strings
  or oversized payloads) into ops log aggregators. The log format is
  now metadata-only — type name for the non-string branch; offset +
  length for the pattern-strip branch. Incident triage remains possible;
  attacker amplification of audit logs does not.
- **``ToolRegistry.populate_domain`` runs descriptions through the
  sanitizer and validates ``inputSchema``** before the registry
  accepts the tool. A failing ``inputSchema`` raises
  ``SchemaValidationError`` (subclass of ``ValueError``) so callers
  that already catch the broad type keep working. A poisoned
  description is rewritten to its scrubbed form; a non-string
  description is replaced with the empty string. Neither case aborts
  the surrounding populate batch — one malicious tool can't DoS
  siblings.

### Notes

- **35 existing tests updated**: the stricter ``inputSchema`` validator
  rejects ``{}`` (missing root ``type``) that prior tests used as a
  placeholder. Updated to the minimal valid form ``{"type": "object"}``.
  This is the only consumer-visible contract change; third-party
  consumers that pass truly empty schemas need to migrate to a minimal
  valid schema.
- **Why ``$ref`` is rejected rather than resolved**: resolving a ``$ref``
  at ingest requires either following an external URL (SSRF surface,
  now closed by the registration URL guard in v0.15.0) or walking
  back to the root schema (introduces a TOCTOU window between
  validation and the time the sandbox type renderer reads the schema).
  Static inline schemas are strictly more auditable and the
  rejection is cheap to work around upstream.

## [0.15.0] - 2026-04-23

Security-hardening release. Closes an SSRF surface and a header-smuggling
surface on the ``POST /registry/servers`` endpoint, and adds a structured
400 for malformed-port URLs that previously surfaced as unhandled 500s.

### Added

- **`fastmcp_gateway.url_guard` module**: new SSRF and header-injection
  guards applied before any registration call reaches the upstream
  client. ``validate_registration_url()`` rejects non-``http(s)``
  schemes, empty / ``localhost`` hostnames, ``..`` path-traversal
  segments, and any hostname whose DNS resolution lands inside a denied
  CIDR range (RFC 1918 private, loopback, IPv4 / IPv6 link-local
  including cloud-metadata ``169.254.169.254``, CGNAT, carrier-grade
  NAT).  IPv4-mapped IPv6 addresses (``::ffff:a.b.c.d``) are unwrapped
  before the CIDR check so the mapped form can't bypass an IPv4-only
  denylist.  ``validate_registration_headers()`` rejects any header key
  outside the (empty-by-default) allowlist or inside the routing /
  auth / hop-by-hop denylist (``Host``, ``Authorization``, ``Cookie``,
  ``X-Forwarded-*``, ``Connection``, ``Transfer-Encoding``, etc.).
- **`GATEWAY_URL_GUARD_DNS_TIMEOUT_SECONDS` env var** (default: 5.0
  seconds): caps the per-registration DNS resolution wait to prevent
  a slow / poisoned resolver from stalling the registration path.
  Timeout failures map to the same structured 400 as DNS-failure, not
  a 504.  Non-numeric, zero, or negative values fall back to the
  default rather than producing an immediate DNS-failure.
- **`GATEWAY_URL_GUARD_ALLOW_PRIVATE_RANGES` env var** (default:
  ``false``): opt-in override for on-prem deployments that need to
  register upstreams inside private / internal ranges.  The override
  waives the CIDR denial — it does *not* unconditionally waive the
  plaintext-``http`` ban.  ``http://`` is permitted only when every
  resolved address for the target hostname is inside a denied range;
  a single public-range address in the resolution set keeps the
  plaintext ban in force.  Deployments relying on this flag need
  independent network-layer egress controls.

### Changed

- **``POST /registry/servers`` registration flow** now calls
  ``validate_registration_url()`` and ``validate_registration_headers()``
  before constructing the upstream client.  Rejections surface as
  structured 400 responses with ``{"code": "ssrf_rejected" |
  "header_injection_rejected", "message": "..."}`` rather than
  bubbling out as 500s or silently forwarding attacker-controlled
  headers.
- **Malformed-port URLs** (``https://host:99999/mcp``,
  ``https://host:abc/mcp``) now surface the ``ValueError`` from
  ``urllib.parse.urlparse().port`` as a structured 400
  (``ssrf_rejected``) rather than propagating as an unhandled 500.

### Notes

- **Allowlist is empty by default**: third-party adopters who need
  to forward specific upstream headers must extend
  ``_ALLOWED_HEADER_KEYS`` via a code change, not an env toggle —
  header-forwarding policy is a deployment contract, not a runtime
  config.
- **IPv6 scope IDs stripped**: ``getaddrinfo`` can return
  ``fe80::1%eth0`` for link-local IPv6; the guard strips the ``%...``
  suffix before ``ipaddress.ip_address()`` parsing so the underlying
  address (which *is* in the denied ``fe80::/10`` range) is still
  recognized.
- **Why no env flag on the plaintext-``http`` ban to public hosts**:
  a fail-open env toggle on that specific check is a permanent latent
  bypass that an attacker with process-env write access can flip.
  Deployments that need plaintext transport to a specific public
  upstream should either front it with TLS termination on their own
  network edge or land a code-level allowlist addition — both leave
  an audit trail that an env-var flip would not.

## [0.14.0] - 2026-04-23

Security-hardening release. Closes the tool-schema rug-pull pattern where a
compromised upstream could mutate tool ``(name, description, inputSchema)``
between background refresh cycles without operator visibility.

### Added

- **Schema-digest integrity check on the tool registry**: every `ToolRegistry.populate_domain` call now computes a SHA-256 digest over the canonical `(name, description, inputSchema)` form of the incoming tool set. The first populate for a domain records this digest as the baseline; subsequent populates whose digest diverges from the baseline are refused — the registry state is preserved verbatim, an ERROR-level audit line is emitted (`"Schema integrity violation: domain=... prior_digest=... candidate_digest=... -- refresh refused; registry state unchanged"`), and the returned `RegistryDiff` has `refused=True`. This blocks the rug-pull pattern where a compromised upstream quietly mutates tool schemas between background refresh cycles to smuggle new behaviour past the audit trail.
- **`POST /registry/servers/refresh?expected_digest=<hex>`**: new bearer-authenticated endpoint (mounted when `registration_token` is set) that lets operators acknowledge a legitimate schema evolution. The operator independently verifies the new upstream contract, computes the expected post-transition digest, and presents it as a 64-char lowercase hex query parameter. On match, the transition commits; on mismatch, 409 Conflict with truncated digest pair for diagnostics. There is deliberately no env-flag bypass — env toggles on integrity paths create a permanent latent "off" state that an attacker with process-env write access can flip, whereas a per-call query-param shape forces every transition to be an intentional, audited operator action.
- **`RegistryDiff` fields**: `schema_digest: str | None`, `schema_digest_changed: bool`, `refused: bool`. Backward-compatible defaults (`None` / `False` / `False`) so existing callers that inspect only `added` / `removed` / `tool_count` are unaffected.
- **`ToolRegistry.get_schema_digest(domain)`** and **module-level `compute_schema_digest(tools)`**: public accessors that expose the canonical digest so operators can compute the expected value out-of-band (e.g., from a signed upstream schema manifest).
- **`populate_domain(..., expected_digest=...)`** / **`UpstreamManager.refresh_domain(..., expected_digest=...)`**: kwargs thread the explicit acknowledgement through to the registry gate.

### Notes

- **Migration — no operator action required**: the first `populate_domain` after upgrading records whatever the upstream currently serves as the baseline and emits an INFO-level log line (`"Schema digest baseline established: domain=<name> digest=<hex8>"`). Operators see the audit trail in their log aggregator without any manual baselining step.
- **Background refresh semantics**: the periodic `refresh_interval` loop no longer accepts schema mutations. A compromised upstream's mutation now lands as a refused diff plus an ERROR-level audit line, not as a silent contract swap. Operators who hit this refusal should: (1) verify the new upstream payload is intentional, (2) compute its expected digest via `compute_schema_digest` or the logged candidate fingerprint, and (3) issue a `POST /registry/servers/refresh?expected_digest=<hex>` with that value.
- **Digest stability**: the canonical form uses the upstream-advertised tool name (not the gateway's collision-prefixed name), sorts entries for order-independence, and uses `sort_keys=True` inside each entry — so benign JSON reformatting upstream does not trip the gate. Any actual contract change (new tool, dropped tool, renamed tool, description edit, schema edit) does.

## [0.13.0] - 2026-04-23

Security-hardening release. Closes a scope-probing information-leak in the
fuzzy-match suggestion surface of ``get_tool_schema`` and ``execute_tool``.

### Changed

- **"Did you mean" suggestions now respect visibility filters**: the
  ``get_tool_schema`` and ``execute_tool`` meta-tools previously fed
  ``registry.get_all_tool_names()`` into ``_suggest_tool_names``, which let a
  caller with narrow scopes enumerate every registered tool by sending garbage
  tool-name lookups and reading the suggestions back from the error response.
  Both call sites now route candidates through the same hook-level filter that
  ``tools/list`` uses (via a new ``_visible_tool_names`` closure), so the
  suggestion surface is a strict subset of what the caller could already see
  through ``discover_tools``.

### Notes

- **Zero behavior change for trusted callers**: a caller whose visibility
  already covers the registry sees identical suggestions. Only callers who
  were relying on the leak (i.e. probing the registry despite being filtered)
  observe a difference — and that's the fix.
- **Guard test included**: ``tests/test_suggest_visibility.py`` adds a
  structural assertion that the suggestion surface stays a subset of
  ``discover_tools`` output for the same caller, catching any future drift
  where the suggestion path reconstructs its own parallel filter.

## [0.12.0] - 2026-04-21

### Added

- **`GATEWAY_MIDDLEWARE_MODULE` env var**: loads ASGI middleware from a dotted Python path (``module.path:function_name``) and passes the returned list to ``GatewayServer(middleware=...)``. Mirrors the existing ``GATEWAY_HOOK_MODULE`` shape exactly — same format, same failure modes, same security posture. Lets deployment shims inject host-allowlist filtering, request-id middleware, rate limiting, CSP headers, etc. without modifying the gateway entry point or constructing ``GatewayServer`` programmatically.
- **`GATEWAY_ALLOWED_MIDDLEWARE_PREFIXES` env var**: comma-separated allowlist of module prefixes that ``GATEWAY_MIDDLEWARE_MODULE`` may resolve to. **Required** — without it, ``GATEWAY_MIDDLEWARE_MODULE`` is silently ignored with a startup warning log. Same security rationale as ``GATEWAY_ALLOWED_HOOK_PREFIXES``: without the allowlist, the env var would be a code-injection primitive for any process with write access to the gateway's env. Dot-boundary match (``my_org`` does not match ``my_org_evil``).
- **`fastmcp_gateway._middleware_loading` module**: internal helpers `_load_middleware`, `_middleware_module_allowed`, `_parse_allowed_middleware_prefixes`. Private by underscore convention; exposed at the module path so tests can import them.

### Changed

- **`GATEWAY_HOOK_MODULE` loader hardening**: the sibling hook loader gets the same two hardening fixes applied to the new middleware loader, to preserve the "mirror" contract between the two: (1) whitespace-only values (e.g. ``GATEWAY_HOOK_MODULE="   "`` from a malformed ``.env`` file) are now treated as disabled instead of falling through to a confusing "must be in ``module.path:function_name`` format" error; (2) the import try/except now catches any ``Exception`` raised during module top-level execution (``RuntimeError``, ``SyntaxError``, ``ValueError`` in config validation, etc.) rather than only ``ImportError`` — these convert to a clean ``SystemExit`` with a full traceback via ``logger.exception`` rather than propagating as a raw traceback. ``BaseException`` subclasses like ``KeyboardInterrupt`` and ``SystemExit`` still propagate unchanged.

### Notes

- **Zero behavior change for existing deployments**: ``GatewayServer`` constructions that don't set the new env vars behave identically to v0.11.0. The kwarg path introduced in v0.11.0 (``GatewayServer(middleware=[...])``) is unchanged. The ``GATEWAY_HOOK_MODULE`` hardening is strictly a fail-closed improvement — operators who were previously seeing a raw traceback on a broken factory module now see a clean ``SystemExit`` with the full stack in logs.
- **Allowlist is mandatory**: deployments that want env-driven middleware loading MUST set both ``GATEWAY_MIDDLEWARE_MODULE`` and ``GATEWAY_ALLOWED_MIDDLEWARE_PREFIXES``. Setting only the module var emits a ``WARNING``-level startup log and refuses to load — same fail-closed posture the hooks loader uses.

## [0.11.0] - 2026-04-21

### Added

- **`middleware` kwarg on `GatewayServer`**: `GatewayServer(upstreams, middleware=[...])` accepts a list of ASGI middleware wrapped around the gateway's HTTP app. When set, `GatewayServer.run()` builds the ASGI app via `FastMCP.http_app(middleware=...)` and serves it with uvicorn directly; when unset, falls back to `FastMCP.run()` — same code path as before, zero behavior change for existing callers. HTTP-transport only (stdio/sse raise `ValueError` when `middleware` is set, rather than silently dropping it). Middleware list is shallow-copied at construction so post-construction mutations of the caller's list don't leak into the running server.

### Notes

- **Use cases**: host-allowlist filtering (DNS-rebinding defense), request-id injection, rate limiting, CSP headers, structured-logging middleware — anything that benefits from ASGI-level interception of requests to the gateway. Apply in declaration order (first entry outermost), matching the Starlette `Middleware` stack convention.
- **Migration**: none required. `GatewayServer` constructions without `middleware=` behave identically to prior releases.

## [0.10.1] - 2026-04-21

Release-hygiene patch. No functional or API changes from 0.10.0.

### Changed

- **Single source of truth for `__version__`**: `pyproject.toml` now declares `dynamic = ["version"]` and hatchling reads the version string from `src/fastmcp_gateway/__init__.py` at build time. Previous releases required a manual dual-bump in both files; a missed bump in one of them caused the PyPI publish during v0.9.0 to reject with "file already exists", requiring recovery PR #43. Every release from 0.10.1 onward updates exactly one line (`__version__` in `__init__.py`); `pyproject.toml` no longer carries a redundant `version` field. (#45)

### Notes

- **For consumers**: no change. `fastmcp_gateway.__version__` still resolves to the current version at runtime; `importlib.metadata.version("fastmcp-gateway")` returns the same string.
- **For contributors**: when cutting a release, bump only `__version__` in `src/fastmcp_gateway/__init__.py`. The wheel's `METADATA.Version` is generated from it automatically.

## [0.10.0] - 2026-04-21

Security-hardening release. Closes a tool-impersonation / sandbox-escape primitive in the `ToolRegistry.register_tool` ingress.

### Changed (breaking for non-conformant upstreams)

- **`ToolRegistry.register_tool` now validates the upstream tool name** and silently drops unsafe entries with a structured audit log. An unsafe name (dunder, Python keyword / soft-keyword, or Python builtin that would shadow the binding inside the `execute_code` sandbox namespace) is rejected before the entry reaches the registry. The rejection is silent (log at `WARNING`, no exception) so a single bad upstream name in a populate batch does not abort siblings — same convention as the existing "skip tool with empty name" branch in `populate_domain`. (#44)

### Added

- **`fastmcp_gateway.tool_name` module** (internal): new `validate_tool_name(name: str) -> str | None` helper — returns `None` for a safe name or a short diagnostic string for an unsafe one. Consumed by `ToolRegistry.register_tool`; not exported as public API. Compiles the shape regex and denylist from `builtins` + `keyword.kwlist` + `keyword.softkwlist` at import time so the set tracks Python version changes.

### Security

- **Validation rules** applied at `register_tool` ingress:
  - Shape: `^[a-z][a-zA-Z0-9_]{0,63}$` — lowercase first character, alphanumerics and underscores thereafter, length 1 to 64. First-char lowercase rule rejects dunders (`__class__`, `__import__`) and all-uppercase forms (`CLASS`) in a single check. Mixed case is accepted in subsequent characters so camelCase names real upstreams advertise (e.g. `executeQuery`) continue to validate — a strict snake-case rule would reject valid production tools without adding security.
  - No Python keywords, soft-keywords, or builtins that would otherwise pass the shape check (covers `eval`, `exec`, `compile`, `class`, `type`, `match`, `case`, etc.).

### Notes

- **Upgrade path**: legitimate upstreams following any reasonable naming convention see no change. If a tool you depend on fails validation, the `WARNING`-level log line at startup names it explicitly (`Rejected tool registration: domain=X name=Y reason=Z`) — coordinate with the upstream owner to rename to a conformant identifier.
- **Catch-site compatibility**: validation does not raise; existing `try/except` sites around `register_tool` remain unchanged.

## [0.9.0] - 2026-04-21

Security-hardening release. Closes two code-injection primitives in the env-driven configuration path. Both primary changes are **breaking** for configs that relied on the previous permissive defaults — see the upgrade notes below.

### Changed (breaking)

- **`GATEWAY_HOOK_MODULE` now requires an allowlist.** The previous set-and-import behaviour made this env var a code-injection primitive for any process with write access to the gateway's env. `GATEWAY_HOOK_MODULE=my.module:factory` now has no effect unless `GATEWAY_ALLOWED_HOOK_PREFIXES` is also set and the requested module path matches one of its comma-separated prefixes, with dot-boundary matching so `my_org` does not match `my_org_evil`. Deployments that relied on the old behaviour must opt in by adding `GATEWAY_ALLOWED_HOOK_PREFIXES=my_org.hooks,my_other_org.hooks` alongside the existing `GATEWAY_HOOK_MODULE` value. (#40)
- **`code_mode=True` requires an explicit `code_mode_authorizer`.** Previously, `GatewayServer` scanned the hook chain for any `authorize_code_mode` attribute and silently opened the gate if one was found (the auto-discovery path). A downstream hook that happened to expose `authorize_code_mode` returning `True` could therefore bypass the code-mode gate with no explicit opt-in at the call site. Auto-discovery is removed; constructing a gateway with `code_mode=True` and no `code_mode_authorizer` now raises `CodeModeAuthorizerRequiredError` (a `ValueError` subclass) at init time. Callers that want the previous duck-typed behaviour must now pass the hook's method directly: `code_mode_authorizer=my_hook.authorize_code_mode`. (#40)
- **`GATEWAY_CODE_MODE=true` is no longer supported via the CLI / environment.** Code mode now requires programmatic `GatewayServer` construction with an explicit async authorizer. Setting `GATEWAY_CODE_MODE=true` without also constructing `GatewayServer` programmatically causes the process to exit at startup with a typed `CodeModeAuthorizerRequiredError`, logged as an actionable operator message via `__main__`. (#40)

### Added

- **`CodeModeAuthorizerRequiredError`** (importable from `fastmcp_gateway.gateway`): dedicated `ValueError` subclass for the authorizer-missing case. Lets callers route this specific misconfiguration to a user-friendly operator message without string-matching the error text. Not re-exported at the package root — broad `except ValueError` catch-sites continue to work unchanged. (#40)
- **`fastmcp_gateway._hook_loading` helpers**: the hook-loading logic (previously inline in `__main__.py`) is split into `_parse_allowed_hook_prefixes`, `_hook_module_allowed`, and `_load_hooks`. Private by underscore convention; exposed at the module path so tests can import them as ordinary symbols. (#40)

### Security

- **Strict authorizer shape-check**: when `code_mode=True`, the constructor now rejects a synchronous function / object passed as `code_mode_authorizer` using `inspect.iscoroutinefunction` instead of a plain `callable()` test. A sync authorizer would otherwise blow up with `TypeError: object bool can't be used in 'await' expression` at the first `execute_code` invocation — a runtime-only landmine that now fails fast at init. The check is gated on `code_mode=True` so sync authorizers passed alongside `code_mode=False` (where they would never be invoked) remain accepted. (#40)
- **CI supply-chain hardening**: all third-party GitHub Actions now pinned to full commit SHAs (previously tag refs, which the action author could re-point after a PR was approved). Pinned at their current commit tips with human-readable version comments: `actions/checkout@v6.0.2`, `astral-sh/setup-uv@v8.0.0`, `actions/setup-python@v5.6.0`, `pypa/gh-action-pypi-publish@release/v1`. (#41)

### Notes

- **Upgrade path for deployments currently using `GATEWAY_HOOK_MODULE`**:
  1. Identify the module paths you load (e.g. `my_org.hooks:build_hooks`).
  2. Set `GATEWAY_ALLOWED_HOOK_PREFIXES` to their common prefix (comma-separated for multiple; e.g. `my_org.hooks`).
  3. Deploy. Existing `GATEWAY_HOOK_MODULE` values resume loading.
  Without the allowlist, the hook module is silently ignored (logged at INFO), which surfaces as "no hooks loaded" in startup logs rather than a crash.
- **Upgrade path for deployments currently using `GATEWAY_CODE_MODE=true`**:
  - Switch to programmatic construction: `GatewayServer(code_mode=True, code_mode_authorizer=<async fn>, ...).run(...)`. The env-var form is no longer supported and will exit at startup with a typed error.
- **Catch-site compatibility**: `CodeModeAuthorizerRequiredError` is a `ValueError` subclass, so existing `except ValueError` handlers continue to match. Update the catch site only if you want to route the specific error separately.

## [0.8.0] - 2026-04-16

### Added (experimental)

- **`execute_code` meta-tool**: new experimental tool that runs LLM-authored Python in a [Monty](https://github.com/pydantic/monty) sandbox, with every registered tool exposed as a named async callable inside. Lets the model chain multiple upstream calls — and use `asyncio.gather` to fan-out — in a single round-trip, keeping intermediate payloads out of the agent's context window. Marked **experimental, off by default**.
- **New `GatewayServer` constructor parameters** (all no-ops when `code_mode=False`):
  - `code_mode: bool = False` — gates `execute_code` registration.
  - `code_mode_authorizer: Callable | None` — optional async `(user, context) -> bool` session-level permission check. Typed as `Any` in the public surface so extensions can bind their own identity types without leaking them into OSS.
  - `code_mode_limits: CodeModeLimits | None` — resource caps (duration, memory, allocations, recursion, nested-call count).
  - `code_mode_audit_verbatim: bool = False` — when `True`, raw code body is emitted at DEBUG; default hash+metadata-only audit preserves PII hygiene.
- **`fastmcp_gateway.code_mode` module**: `CodeModeRunner`, `CodeModeLimits`, `CodeModeUnavailableError`.
- **Env-var configuration**: `GATEWAY_CODE_MODE`, `GATEWAY_CODE_MODE_MAX_DURATION_SECS`, `GATEWAY_CODE_MODE_MAX_MEMORY`, `GATEWAY_CODE_MODE_MAX_ALLOCATIONS`, `GATEWAY_CODE_MODE_MAX_RECURSION_DEPTH`, `GATEWAY_CODE_MODE_MAX_NESTED_CALLS`, `GATEWAY_CODE_MODE_AUDIT_VERBATIM`.
- **Optional extra**: install with `pip install "fastmcp-gateway[code-mode]"` to pull in `pydantic-monty>=0.0.12`.

### Safety guarantees

- Every nested tool call goes through the same `before_execute` / `after_execute` hook pipeline as a direct `execute_tool`, so access policies, authz, and audit survive unchanged.
- The sandbox's callable namespace is built from the result of `after_list_tools` hook filtering — tools a user can't see don't even appear as function names.
- Outer-request headers and user identity are captured once at the boundary and closed over in each wrapper; never read via ContextVar from inside Monty's worker thread.
- Structured content from upstream tools round-trips as indexable Python dicts; `asyncio.gather` works inside the sandbox.

### Notes

- Intended for small-payload cross-tool chaining. Large-payload analytical workloads belong in a dedicated analytics server with a full Python sandbox — don't use `execute_code` for dataset crunching.

## [0.7.1] - 2026-04-16

### Added

- **Python-style tool signatures**: new `discover_tools(format="signatures")` rendering mode returns each tool as a plain-text Python function signature (`name(arg: type, …) -> any`) instead of a JSON summary. Easier for LLMs that will subsequently write code against the listed tools than mentally translating JSON Schema.
- **`fastmcp_gateway.signatures` module**: new public helpers `extract_params`, `format_schema`, and `tool_to_signature` for anyone building their own rendering on top of the registry.

### Notes

- `format="schema"` remains the default; existing consumers see no change.
- The mode-1 domain summary (no-arguments call) ignores `format` and always returns JSON, since it reports domain counts rather than a tool list.

## [0.7.0] - 2026-04-16

### Added

- **Per-upstream access policy**: new `AccessPolicy` dataclass for allow/deny tool filtering with `fnmatch` glob patterns. Rules are keyed by domain and matched against both the registered tool name and its `original_name` so collision-prefix renames can't bypass policy.
- **Dual-form rule matching**: a rule may be written in either the fully-qualified `{domain}_{tool}` form or the bare upstream `{tool}` form — both match the same tool regardless of whether collision handling renames it at registration time. Rule authors don't have to predict whether a collision will occur.
- **Object-shaped `GATEWAY_UPSTREAMS`**: env var values may now be either a URL string (existing form, back-compat) or an object with `url` plus `allowed_tools` and/or `denied_tools` lists. A dict counts as a filter config only when it contains one of those filter keys, so fastmcp-native transport dicts that happen to include a bare `"url"` pass through unchanged. Mixed shapes are allowed in the same config.
- **`GatewayServer(access_policy=)`**: new constructor parameter accepting an `AccessPolicy` directly. When both object-shaped upstreams and an explicit `access_policy` are provided, the explicit argument wins.
- **`GatewayServer.access_policy` property**: public read-only accessor for the effective policy resolved during construction. Useful for introspection and testing without reaching into private attributes.
- **Registry-level filtering**: policy is applied during `ToolRegistry.populate_domain`, so rejected tools never enter the registry. Every consumer (`discover_tools`, `get_tool_schema`, `execute_tool`, `search`, `get_all_tool_names`) sees the filtered view automatically — including dynamic registrations via `POST /registry/servers`.

### Changed

- `GatewayServer` constructor `upstreams` parameter now accepts mixed `str | dict[str, Any]` values. Pure string values preserve existing behaviour.
- `UpstreamManager.__init__()` accepts an optional `policy` kwarg, forwarded to every registry population call.
- `ToolRegistry.populate_domain()` accepts an optional `policy` kwarg; rejected tools are skipped with a DEBUG log and surface as a `gateway.policy_filtered_count` span attribute.
- Bumped version to 0.7.0.

## [0.6.4] - 2026-03-09

### Fixed

- **Readyz with empty registry**: `/readyz` now returns 200 even when zero tools are registered. Previously, a gateway with no upstreams (e.g., fresh start before dynamic registration) returned 503, causing Kubernetes to restart the pod in a crash loop.

## [0.6.3] - 2026-03-08

### Fixed

- **Registration endpoint auth passthrough**: `POST /registry/servers` now passes the `headers` payload as `registry_auth_headers` to `add_upstream()`, so the initial `list_tools` discovery call authenticates with the upstream. Previously, headers from the registration request were only stored for tool execution but not used during discovery, causing 401 errors when the registry-controller registered authenticated upstreams.

## [0.6.2] - 2026-03-06

### Fixed

- **Dynamic registration auth**: `add_upstream()` now inherits the startup `registry_auth_headers` (from `GATEWAY_REGISTRY_AUTH_TOKEN`) when no explicit auth headers are provided. Previously, dynamically registered upstreams had no authentication during tool discovery, causing 401 errors from upstream servers that require auth on `list_tools`. (#31)

## [0.6.1] - 2026-02-28

### Fixed

- **Timing-safe token comparison**: Registration endpoint auth now uses `hmac.compare_digest` to prevent timing side-channel attacks (#30)
- **Stale headers on upsert**: `add_upstream()` now clears old `upstream_headers` when re-registering without headers, instead of silently preserving them (#30)
- **Client resource leak**: `remove_upstream()` is now async and properly closes the persistent `Client` connection (#30)
- **GET endpoint read consistency**: `GET /registry/servers` now holds `_registry_lock` to prevent reading partially-mutated state during concurrent registration (#30)

### Added

- **URL scheme validation**: `POST /registry/servers` rejects URLs that don't use `http://` or `https://` scheme (#30)
- **Headers payload validation**: `POST /registry/servers` rejects `headers` values that aren't `dict[str, str]`, preventing downstream 500s from malformed input (#30)
- **Token entropy warning**: Logs a warning at startup when `GATEWAY_REGISTRATION_TOKEN` is shorter than 16 characters (#30)
- **`ToolRegistry.get_domain_description()`**: Public accessor for domain descriptions, replacing direct access to the private `_domain_descriptions` dict (#30)

## [0.6.0] - 2026-02-28

### Added

- **Dynamic upstream registration API**: REST endpoints for runtime upstream management — add, remove, and list upstream MCP servers without restarting the gateway (#28)
  - `POST /registry/servers` — Register a new upstream with domain, URL, description, and optional auth headers
  - `DELETE /registry/servers/{domain}` — Deregister an upstream and remove all its tools
  - `GET /registry/servers` — List all registered upstreams with tool counts
- **`GATEWAY_REGISTRATION_TOKEN` env var**: Shared secret that protects the registration endpoints — when not set, endpoints are not mounted (backwards-compatible) (#28)
- **`UpstreamManager.add_upstream()`**: Add a new upstream at runtime, create a persistent client, and populate its tools into the registry — supports idempotent upsert (#28)
- **`UpstreamManager.remove_upstream()`**: Remove an upstream and all its tools from the registry at runtime (#28)
- **`UpstreamManager.list_upstreams()`**: Return a snapshot of all registered upstreams (domain to URL mapping) (#28)
- **`GatewayServer(registration_token=)`**: New constructor parameter to enable the registration API (#28)
- **Registry thread safety**: `asyncio.Lock` protects all registry mutation paths (populate, add, remove, refresh) to prevent concurrent corruption (#28)

## [0.5.1] - 2026-02-28

### Fixed

- **Collision-prefixed tool dispatch**: `execute_tool` now sends the original upstream tool name (e.g., `get_server_info`) instead of the collision-prefixed gateway name (e.g., `snowflake_get_server_info`) when routing to upstream servers — upstream MCP servers only know their original tool names (#27)

## [0.5.0] - 2026-02-28

### Added

- **Dynamic MCP instructions after `populate()`**: The gateway now automatically builds domain-aware instructions that are returned in the MCP `InitializeResult` handshake — MCP clients immediately know what tool domains are available without calling `discover_tools()` first (#25)
- **Domain summary in instructions**: Each domain's name, tool count, and description (if configured) are included in the auto-generated instructions
- **Background refresh updates instructions**: When the registry changes during background refresh, instructions are automatically rebuilt to reflect new/removed domains (#25)

### Changed

- Extracted `_apply_domain_descriptions()` method for reuse in both `populate()` and background refresh paths (#25)
- Custom `instructions=` passed at construction time are never overwritten by dynamic content (#25)
- Bumped version to 0.5.0

## [0.4.0] - 2026-02-27

### Added

- **`after_list_tools` hook phase**: New lifecycle callback for filtering tool lists before returning to clients — enables per-user access control over tool visibility via SpiceDB or similar authorization systems (#23)
- **`ListToolsContext` dataclass**: Context carrier for `after_list_tools` hooks with `domain`, `headers`, and `user` fields (#23)
- **`HookRunner.run_after_list_tools()`**: Pipelines tool lists through registered hooks, with input list copying to prevent mutation (#23)
- **Hook integration in `discover_tools`**: All 4 query modes (domain summary, domain tools, domain+group, keyword search) now pass through `after_list_tools` hooks — domain summary is rebuilt from filtered results (#23)
- **Hook integration in `get_tool_schema`**: Hidden tools return `tool_not_found` to prevent information leakage (#23)
- **`ListToolsContext` exported from `fastmcp_gateway`**: Available as a public API for hook implementations (#23)

### Changed

- `register_meta_tools()` now authenticates and applies `after_list_tools` hooks before returning tool lists (#23)
- Bumped version to 0.4.0

## [0.3.0] - 2026-02-24

### Added

- **Execution hooks system**: Middleware-style lifecycle callbacks around tool execution — implement any subset of `on_authenticate`, `before_execute`, `after_execute`, `on_error` via the `Hook` protocol (#21)
- **`ExecutionContext` carrier**: Mutable dataclass that flows through the hook pipeline, carrying tool entry, arguments, headers, user identity, `extra_headers`, and hook-to-hook metadata (#21)
- **`ExecutionDenied` exception**: Hooks can raise this in `before_execute` to block tool execution with a structured error response and custom error code (#21)
- **`HookRunner` orchestrator**: Manages hook registration and executes lifecycle methods in order — `run_authenticate` (last-non-None wins), `run_before_execute` (chain-halting), `run_after_execute` (result pipeline), `run_on_error` (fault-tolerant) (#21)
- **`GATEWAY_HOOK_MODULE` env var**: Load hooks from external Python modules at startup via `module.path:factory_function` format (#21)
- **`extra_headers` on `execute_tool`**: Hooks can inject per-request headers (e.g. `X-User-Token`) that merge with highest priority over static upstream headers (#21)
- **`GatewayServer.add_hook()` and `.hook_runner`**: Runtime hook registration and access to the hook runner for advanced use cases (#21)

### Changed

- `_make_execution_client()` now supports 3-tier header merge priority: hook `extra_headers` > static `upstream_headers` > ContextVar request passthrough (#21)
- `register_meta_tools()` accepts an optional `hook_runner` parameter (#21)
- `GatewayServer.__init__()` accepts an optional `hooks` parameter (#21)
- Bumped version to 0.3.0

## [0.2.0] - 2026-02-20

### Added

- **Structured error responses**: New `GatewayError` Pydantic model and `error_response()` helper for consistent, machine-parseable error JSON from all meta-tools — includes `error`, `code`, and `details` fields (#14)
- **Tool name collision handling**: When two upstream domains register tools with the same name, both are automatically prefixed with their domain name (e.g., `apollo_search`, `hubspot_search`) to prevent silent overwrites — includes secondary collision guard and same-domain update safety (#15)
- **MCP tool annotations**: All meta-tools now declare `ToolAnnotations` metadata (`readOnlyHint`, `openWorldHint`) so MCP clients can make informed decisions about tool behavior (#16)
- **Auth passthrough helper**: New public `get_user_headers()` function exposes forwarded HTTP headers from the current MCP request context, useful for consumers building on the gateway (#17)
- **OpenTelemetry instrumentation**: Gateway-specific spans with domain, tool name, result count, and error code attributes (#18)
  - Meta-tool spans: `gateway.discover_tools`, `gateway.get_tool_schema`, `gateway.execute_tool`, `gateway.refresh_registry`
  - Upstream client spans: `gateway.populate_all`, `gateway.populate_domain`, `gateway.upstream.execute`
  - Registry spans: `gateway.registry.populate_domain`, `gateway.registry.search`
  - Background refresh span: `gateway.background_refresh`
- **Registry refresh**: Background polling via `GATEWAY_REFRESH_INTERVAL` env var to keep the tool registry up-to-date, plus a manual `refresh_registry` meta-tool that returns per-domain diffs (added/removed tools) — managed by the ASGI server lifespan with graceful cancellation (#19)
- **`RegistryDiff` model**: New Pydantic model tracking per-domain changes (added tools, removed tools, tool count) returned by `populate_domain()` and refresh operations (#19)

### Changed

- `ToolEntry` now includes an `original_name` field to track the pre-collision name when tools are auto-prefixed (#15)
- `ToolRegistry.populate_domain()` now returns `RegistryDiff` instead of `int` for richer change tracking (#19)
- `UpstreamManager` gained `refresh_all()` and `refresh_domain()` methods returning `RegistryDiff` objects (#19)
- Bumped version to 0.2.0

## [0.1.1] - 2026-02-19

### Fixed

- Resolve nested event loop crash in `__main__.py` entry point — `asyncio.run()` and `gateway.run()` (which calls `anyio.run()`) no longer collide (#12)

## [0.1.0] - 2026-02-18

### Added

- Progressive tool discovery gateway with three meta-tools: `discover_tools`, `get_tool_schema`, `execute_tool` (#1, #2, #3, #4, #5, #6)
- Registry population with automatic tool discovery from upstream MCP servers (#2)
- Upstream client management with dual connection strategy (streamable-HTTP + SSE fallback) (#3)
- `discover_tools` meta-tool with 4 query modes: list all domains, search by keyword, filter by domain, full catalog (#4)
- `get_tool_schema` meta-tool with fuzzy matching for tool name resolution (#5)
- `execute_tool` meta-tool with upstream routing and argument forwarding (#6)
- Per-upstream auth headers via `GATEWAY_UPSTREAM_HEADERS` env var (#10)
- Standalone server entry point (`python -m fastmcp_gateway`) with env-based configuration (#10)
- Health check endpoints (`/healthz`, `/readyz`) for Kubernetes readiness/liveness probes (#10)
- Domain descriptions for human-readable tool discovery output (#10)
- Registry auth token support for authenticated upstream connections (#10)
- Integration tests with real in-process upstream MCP servers (#7)
- PyPI package publishing via GitHub Actions with OIDC trusted publisher (#11)
- Kubernetes deployment examples and documentation (#11)

### Changed

- Migrated `ToolEntry` and `DomainInfo` from dataclasses to Pydantic models (#9)

[0.28.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.27.0...v0.28.0
[0.27.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.26.0...v0.27.0
[0.26.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.25.0...v0.26.0
[0.25.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.24.0...v0.25.0
[0.24.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.23.0...v0.24.0
[0.23.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.22.0...v0.23.0
[0.22.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.20.0...v0.21.0
[0.20.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.19.0...v0.20.0
[0.19.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.18.0...v0.19.0
[0.18.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.10.1...v0.11.0
[0.10.1]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.10.0...v0.10.1
[0.10.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.7.1...v0.8.0
[0.7.1]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.6.4...v0.7.0
[0.6.4]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.6.3...v0.6.4
[0.6.3]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.6.2...v0.6.3
[0.6.2]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.6.1...v0.6.2
[0.6.1]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Ultrathink-Solutions/fastmcp-gateway/releases/tag/v0.1.0
