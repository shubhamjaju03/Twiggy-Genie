"""Stateless MCP Streamable HTTP, JSON response mode."""

import json

from pydantic import ValidationError

from commerce import READS, TOOLS, Placement, execute
from store import RuleError

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")


def describe_tool(name):
    fn, args, result = TOOLS[name]
    output = result.model_json_schema()
    if result is Placement:
        output = {
            "type": "object",
            "$defs": output["$defs"],
            **output["properties"]["result"],
        }
    return {
        "name": name,
        "description": fn.__doc__,
        "inputSchema": args.model_json_schema(),
        "outputSchema": output,
        "annotations": {
            "readOnlyHint": name in READS,
            "destructiveHint": name in ("place_order", "cancel_order"),
            "openWorldHint": False,
        },
    }


SCHEMAS = [describe_tool(name) for name in TOOLS]


def rpc(uid, packet):
    if not isinstance(packet, dict):
        packet = {}
    method = packet.get("method")
    args = packet.get("params", {})
    response = {"id": packet.get("id"), "jsonrpc": "2.0"}

    def error(code, message):
        return {**response, "error": {"code": code, "message": message}}

    if packet.get("jsonrpc") != "2.0" or not isinstance(method, str):
        return error(-32600, "Invalid request")
    if "id" not in packet:
        return None
    if not isinstance(args, dict):
        return error(-32602, "Invalid params")
    if method == "initialize":
        version = args.get("protocolVersion")
        result = {
            "protocolVersion": version if version in VERSIONS else VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "twiggy-genie", "version": "1.0.0"},
            "instructions": "Use preview_order and obtain a separate explicit yes before place_order.",
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": SCHEMAS}
    elif method == "tools/call":
        name = args.get("name")
        if not isinstance(name, str) or name not in TOOLS:
            return error(-32602, "Unknown tool")
        try:
            data = execute(uid, name, args.get("arguments", {}))
            result = {
                "structuredContent": data,
                "isError": False,
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
            }
        except (RuleError, ValidationError) as exc:
            message = str(exc) if isinstance(exc, RuleError) else exc.errors()[0]["msg"]
            result = {"isError": True, "content": [{"type": "text", "text": message}]}
    else:
        return error(-32601, "Unknown method")
    return {**response, "result": result}
