"""A tool's declared output schema is kept, and shown where a caller reads it.

An upstream may declare what a tool returns (MCP ``outputSchema``). The
gateway keeps that declaration on the registry entry and shows it three
ways: as the return type of the tool's signature, as ``returns`` in
``get_tool_schema``, and as the one-line ``returns_signature`` beside it and
in the ``format="schema"`` domain listing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastmcp import Client, FastMCP

from fastmcp_gateway.client_manager import UpstreamManager
from fastmcp_gateway.meta_tools import register_meta_tools
from fastmcp_gateway.registry import ToolEntry, ToolRegistry
from fastmcp_gateway.signatures import format_return, tool_to_signature
from tests.conftest import result_payload

_INPUT: dict[str, Any] = {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]}

#: A typed return: a referenced record or null, and two nullable strings.
_TYPED_RETURN: dict[str, Any] = {
    "type": "object",
    "properties": {
        "document": {"anyOf": [{"$ref": "#/$defs/Document"}, {"type": "null"}]},
        "matched_on": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "error": {"type": ["string", "null"]},
    },
    "$defs": {"Document": {"type": "object", "properties": {"id": {"type": "string"}}}},
}
_TYPED_RETURN_LINE = '{"document": dict | None, "matched_on": str | None, "error": str | None}'

#: A list return as FastMCP publishes it: wrapped under ``result``.
_WRAPPED_LIST_RETURN: dict[str, Any] = {
    "type": "object",
    "properties": {"result": {"type": "array", "items": {"$ref": "#/$defs/Row"}}},
    "required": ["result"],
    "x-fastmcp-wrap-result": True,
    "$defs": {"Row": {"type": "object", "properties": {"id": {"type": "integer"}}}},
}


def _nested(levels: int) -> dict[str, Any]:
    """An object schema whose ``properties`` nest *levels* objects deep."""
    node: dict[str, Any] = {"type": "string"}
    for _ in range(levels):
        node = {"type": "object", "properties": {"child": node}}
    return node


def _raw(name: str, output_schema: Any = None) -> dict[str, Any]:
    raw: dict[str, Any] = {"name": name, "description": f"{name} description", "inputSchema": _INPUT}
    if output_schema is not None:
        raw["outputSchema"] = output_schema
    return raw


def _entry(name: str, output_schema: dict[str, Any] | None = None) -> ToolEntry:
    return ToolEntry(
        name=name,
        domain="svc",
        group="general",
        description=f"{name} description",
        input_schema=_INPUT,
        upstream_url="http://svc:8080/mcp",
        output_schema=output_schema,
    )


class TestRegistryKeepsTheOutputSchema:
    def test_a_listed_output_schema_is_kept_on_the_entry(self) -> None:
        schema = {"type": "object", "properties": {"id": {"type": "string"}}}
        registry = ToolRegistry()

        registry.populate_domain("svc", "http://svc:8080/mcp", [_raw("svc_get", schema)])

        entry = registry.lookup("svc_get")
        assert entry is not None
        assert entry.output_schema == schema

    def test_the_kept_schema_is_a_copy_of_what_the_upstream_sent(self) -> None:
        schema = {"type": "object", "properties": {"id": {"type": "string"}}}
        registry = ToolRegistry()
        registry.populate_domain("svc", "http://svc:8080/mcp", [_raw("svc_get", schema)])

        schema["properties"]["id"]["type"] = "integer"

        entry = registry.lookup("svc_get")
        assert entry is not None
        assert entry.output_schema == {"type": "object", "properties": {"id": {"type": "string"}}}

    def test_a_tool_without_an_output_schema_has_none(self) -> None:
        registry = ToolRegistry()

        registry.populate_domain("svc", "http://svc:8080/mcp", [_raw("svc_get")])

        entry = registry.lookup("svc_get")
        assert entry is not None
        assert entry.output_schema is None

    @pytest.mark.parametrize(
        "malformed",
        [
            pytest.param('{"type": "object"}', id="a-string"),
            pytest.param({"type": "array", "items": {"type": "string"}}, id="an-array-typed-root"),
            pytest.param({"properties": {"id": {"type": "string"}}}, id="no-root-type"),
            pytest.param(_nested(200), id="nesting-past-the-bound"),
        ],
    )
    def test_a_malformed_output_schema_is_dropped_and_the_tool_still_registers(self, malformed: Any) -> None:
        registry = ToolRegistry()

        registry.populate_domain("svc", "http://svc:8080/mcp", [_raw("svc_get", malformed), _raw("svc_other")])

        entry = registry.lookup("svc_get")
        assert entry is not None
        assert entry.output_schema is None
        assert registry.get_all_tool_names() == ["svc_get", "svc_other"]

    def test_the_integrity_digest_ignores_the_output_schema(self) -> None:
        registry = ToolRegistry()
        first = registry.populate_domain("svc", "http://svc:8080/mcp", [_raw("svc_get")])
        digest = registry.get_schema_digest("svc")

        second = registry.populate_domain(
            "svc",
            "http://svc:8080/mcp",
            [_raw("svc_get", {"type": "object", "properties": {"id": {"type": "string"}}})],
        )

        assert first.refused is False
        assert second.refused is False
        assert second.schema_digest == digest
        assert registry.get_schema_digest("svc") == digest
        entry = registry.lookup("svc_get")
        assert entry is not None
        assert entry.output_schema == {"type": "object", "properties": {"id": {"type": "string"}}}


@dataclass
class _ListedTool:
    """A tool as the MCP client lists it (snake_case attributes)."""

    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None = None


class TestUpstreamListingForwardsTheOutputSchema:
    @pytest.mark.asyncio
    async def test_a_listed_tools_output_schema_reaches_the_registry(self) -> None:
        schema = {"type": "object", "properties": {"id": {"type": "string"}}}
        registry = ToolRegistry()

        def make_client(_url: str, **_kwargs: Any) -> MagicMock:
            client = AsyncMock()
            client.__aenter__ = AsyncMock(return_value=client)
            client.__aexit__ = AsyncMock(return_value=None)
            client.list_tools = AsyncMock(
                return_value=[
                    _ListedTool("svc_get", "Get one", _INPUT, schema),
                    _ListedTool("svc_list", "List them", _INPUT),
                ]
            )
            return client

        with patch("fastmcp_gateway.client_manager.Client", side_effect=make_client):
            manager = UpstreamManager({"svc": "http://svc:8080/mcp"}, registry)
            await manager.populate_all()

        typed, untyped = registry.lookup("svc_get"), registry.lookup("svc_list")
        assert typed is not None
        assert untyped is not None
        assert typed.output_schema == schema
        assert untyped.output_schema is None


class TestFormatReturn:
    def test_no_output_schema_prints_any(self) -> None:
        assert format_return(None) == "any"

    def test_a_bare_object_return_prints_dict(self) -> None:
        assert format_return({"type": "object"}) == "dict"
        assert format_return({"type": "object", "properties": {}, "additionalProperties": True}) == "dict"

    def test_a_typed_return_is_printed_one_level_deep(self) -> None:
        assert format_return(_TYPED_RETURN) == _TYPED_RETURN_LINE

    def test_fields_keep_the_schemas_own_order(self) -> None:
        schema = {"type": "object", "properties": {"zeta": {"type": "integer"}, "alpha": {"type": "boolean"}}}

        assert format_return(schema) == '{"zeta": int, "alpha": bool}'

    def test_each_field_type_stops_one_level_down(self) -> None:
        schema = {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "count": {"type": "integer"},
                "ratio": {"type": "number"},
                "ok": {"type": "boolean"},
                "meta": {"type": "object", "properties": {"deep": {"type": "object"}}},
                "rows": {"type": "array", "items": {"type": "object", "properties": {"id": {"type": "string"}}}},
                "tags": {"type": "array", "items": {"type": "string"}},
                "grid": {"type": "array", "items": {"type": "array", "items": {"type": "integer"}}},
                "loose": {"type": "array"},
                "anything": {},
            },
        }

        assert format_return(schema) == (
            '{"name": str, "count": int, "ratio": float, "ok": bool, "meta": dict, "rows": list[dict],'
            ' "tags": list[str], "grid": list[list], "loose": list, "anything": any}'
        )

    def test_a_referenced_field_is_resolved_one_step(self) -> None:
        schema = {
            "type": "object",
            "properties": {"owner": {"$ref": "#/$defs/Person"}, "status": {"$ref": "#/$defs/Status"}},
            "$defs": {
                "Person": {"type": "object", "properties": {"name": {"type": "string"}}},
                "Status": {"type": "string", "enum": ["open", "closed"]},
            },
        }

        assert format_return(schema) == '{"owner": dict, "status": str}'

    def test_a_reference_that_resolves_to_nothing_prints_any(self) -> None:
        schema = {
            "type": "object",
            "properties": {"missing": {"$ref": "#/$defs/Gone"}, "remote": {"$ref": "https://example.com/s.json"}},
        }

        assert format_return(schema) == '{"missing": any, "remote": any}'

    def test_definitions_that_refer_to_each_other_print_any(self) -> None:
        schema = {
            "type": "object",
            "properties": {"value": {"$ref": "#/$defs/Loop"}, "pair": {"$ref": "#/$defs/A"}},
            "$defs": {
                "Loop": {"anyOf": [{"$ref": "#/$defs/Loop"}, {"type": "null"}]},
                "A": {"$ref": "#/$defs/B"},
                "B": {"$ref": "#/$defs/A"},
            },
        }

        assert format_return(schema) == '{"value": any, "pair": any}'

    def test_a_field_name_is_printed_as_a_json_string(self) -> None:
        schema = {"type": "object", "properties": {'a"b': {"type": "string"}, "line\nbreak": {"type": "integer"}}}

        assert format_return(schema) == '{"a\\"b": str, "line\\nbreak": int}'

    def test_a_union_names_each_type_once_and_none_last(self) -> None:
        schema = {
            "type": "object",
            "properties": {
                "value": {"oneOf": [{"type": "null"}, {"type": "string"}, {"type": "integer"}, {"type": "string"}]}
            },
        }

        assert format_return(schema) == '{"value": str | int | None}'

    def test_a_wrapped_list_return_prints_the_list(self) -> None:
        assert format_return(_WRAPPED_LIST_RETURN) == "list[dict]"

    def test_a_wrapped_scalar_return_prints_the_scalar(self) -> None:
        schema = {"type": "object", "properties": {"result": {"type": "string"}}, "x-fastmcp-wrap-result": True}

        assert format_return(schema) == "str"


class TestSignatureReturnType:
    def test_a_typed_return_ends_the_signature(self) -> None:
        signature = tool_to_signature(_entry("svc_get", _TYPED_RETURN))

        assert signature == f"svc_get(key: str) -> {_TYPED_RETURN_LINE}\n  svc_get description"

    def test_a_tool_without_an_output_schema_keeps_any(self) -> None:
        assert tool_to_signature(_entry("svc_get")) == "svc_get(key: str) -> any\n  svc_get description"


def _server() -> FastMCP:
    registry = ToolRegistry()
    registry.set_domain_description("svc", "Service")
    registry.register_tool(_entry("svc_typed", _TYPED_RETURN))
    registry.register_tool(_entry("svc_bare", {"type": "object"}))
    registry.register_tool(_entry("svc_plain"))
    mcp = FastMCP("test-gateway")
    with patch("fastmcp_gateway.client_manager.Client"):
        manager = UpstreamManager({"svc": "http://svc:8080/mcp"}, registry)
    register_meta_tools(mcp, registry, manager)
    return mcp


async def _schema(name: str) -> dict[str, Any]:
    async with Client(_server()) as client:
        return result_payload(await client.call_tool("get_tool_schema", {"tool_name": name}))


class TestGetToolSchemaReturns:
    @pytest.mark.asyncio
    async def test_get_tool_schema_returns_the_whole_output_schema(self) -> None:
        payload = await _schema("svc_typed")

        assert payload["returns"] == _TYPED_RETURN

    @pytest.mark.asyncio
    async def test_get_tool_schema_has_no_returns_key_without_one(self) -> None:
        payload = await _schema("svc_plain")

        assert set(payload) == {"name", "domain", "group", "description", "parameters"}

    @pytest.mark.asyncio
    async def test_get_tool_schema_carries_the_one_line_return(self) -> None:
        typed, bare, plain = await _schema("svc_typed"), await _schema("svc_bare"), await _schema("svc_plain")

        assert typed["returns_signature"] == _TYPED_RETURN_LINE
        assert bare["returns"] == {"type": "object"}
        assert "returns_signature" not in bare
        assert "returns_signature" not in plain


class TestSchemaListingReturnLine:
    @pytest.mark.asyncio
    async def test_the_schema_listing_adds_only_the_return_line(self) -> None:
        async with Client(_server()) as client:
            listing = result_payload(await client.call_tool("discover_tools", {"domain": "svc", "format": "schema"}))

        by_name = {tool["name"]: tool for tool in listing["tools"]}
        base = {"name", "original_name", "group", "description", "parameters"}
        assert set(by_name["svc_plain"]) == base
        assert set(by_name["svc_bare"]) == base
        assert set(by_name["svc_typed"]) == base | {"returns_signature"}
        assert by_name["svc_typed"]["returns_signature"] == _TYPED_RETURN_LINE

    @pytest.mark.asyncio
    async def test_the_signature_listing_ends_each_tool_with_its_return_type(self) -> None:
        async with Client(_server()) as client:
            result = await client.call_tool("discover_tools", {"domain": "svc"})

        text = result.content[0].text
        assert f"svc_typed(key: str) -> {_TYPED_RETURN_LINE}" in text
        assert "svc_bare(key: str) -> dict" in text
        assert "svc_plain(key: str) -> any" in text
