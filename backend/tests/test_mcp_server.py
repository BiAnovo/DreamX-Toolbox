from __future__ import annotations

import asyncio
import json
import os
import socketserver
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from resolve_multiversion.api import ApiState
from resolve_multiversion.mcp_bridge import (
    BackendRouter,
    McpToolError,
    build_compress_options,
)
from resolve_multiversion.mcp_server import create_mcp_server
from resolve_multiversion.runtime_registry import (
    read_runtime,
    register_runtime,
    unregister_runtime,
)


def _call_tool(server, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    async def _run():
        result = await server.call_tool(name, arguments or {})
        # FastMCP returns either (content_blocks, structured_dict) or list[TextContent]
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
            return result[1]
        blocks = result[0] if isinstance(result, tuple) else result
        assert blocks, f"Tool {name} returned empty content"
        return json.loads(blocks[0].text)

    return asyncio.run(_run())


def _list_tools(server) -> list[Any]:
    return asyncio.run(server.list_tools())


def _make_mock_router(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> BackendRouter:
    monkeypatch.setenv("RESOLVE_MV_BRIDGE", "mock")
    monkeypatch.setenv("RESOLVE_MV_DELIVERY_ROOT", str(tmp_path / "delivery"))
    monkeypatch.delenv("DREAMX_BACKEND_URL", raising=False)
    registry = tmp_path / "runtime.json"
    return BackendRouter(
        registry_path=registry,
        standalone_state_factory=lambda: ApiState(runtime_root=tmp_path / "runtime-root"),
    )


def test_runtime_registry_atomic_lifecycle(tmp_path: Path):
    reg_path = tmp_path / "runtime.json"
    register_runtime(port=18765, instance_id="inst-aaa", build_id="dreamx-toolbox-2.1.0", path=reg_path)
    rec = read_runtime(reg_path)
    assert rec is not None
    assert rec.url == "http://127.0.0.1:18765"
    assert rec.port == 18765
    assert rec.instance_id == "inst-aaa"
    assert rec.build_id == "dreamx-toolbox-2.1.0"

    # Unregistering with a mismatched instance_id must NOT delete newer record
    assert unregister_runtime(instance_id="inst-other", path=reg_path) is False
    assert read_runtime(reg_path) is not None

    # Matching instance_id cleans up the file
    assert unregister_runtime(instance_id="inst-aaa", path=reg_path) is True
    assert read_runtime(reg_path) is None


def test_mcp_tool_catalog_matches_design(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    router = _make_mock_router(tmp_path, monkeypatch)
    server = create_mcp_server(router)
    tools = _list_tools(server)
    names = {tool.name for tool in tools}
    expected = {
        "dreamx_environment",
        "dreamx_camera_preview",
        "dreamx_camera_apply",
        "dreamx_compress_plan",
        "dreamx_compress_start",
        "dreamx_compress_status",
        "dreamx_compress_cancel",
        "dreamx_deliver_inspect",
        "dreamx_deliver_apply_audio_roles",
        "dreamx_deliver_preflight",
        "dreamx_deliver_start",
        "dreamx_deliver_status",
        "dreamx_deliver_control",
    }
    assert names == expected
    by_name = {tool.name: tool for tool in tools}
    assert by_name["dreamx_environment"].annotations.readOnlyHint is True
    assert by_name["dreamx_camera_preview"].annotations.readOnlyHint is True
    assert by_name["dreamx_camera_apply"].annotations.readOnlyHint is False
    assert by_name["dreamx_compress_plan"].annotations.readOnlyHint is True
    assert by_name["dreamx_compress_start"].annotations.destructiveHint is True
    assert by_name["dreamx_deliver_preflight"].annotations.readOnlyHint is True
    assert by_name["dreamx_deliver_start"].annotations.destructiveHint is True


def test_compress_presets_and_overrides():
    opts = build_compress_options("720p_light")
    assert opts.encoder == "libx264"
    assert opts.max_short_edge == 720
    assert opts.max_fps is None
    assert opts.crf == 23

    # Alias and explicit None override to keep native resolution
    opts2 = build_compress_options("hd-1080p", {"max_short_edge": None, "max_fps": 25.0})
    assert opts2.max_short_edge is None
    assert opts2.max_fps == 25.0
    assert opts2.crf == 21

    with pytest.raises(McpToolError) as exc_info:
        build_compress_options("nonexistent_preset")
    assert exc_info.value.code == "INVALID_PRESET"


def test_compress_start_guardrails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    router = _make_mock_router(tmp_path, monkeypatch)
    server = create_mcp_server(router)

    # Missing output_dir in directory mode
    res_dir = _call_tool(
        server,
        "dreamx_compress_start",
        {"paths": [str(tmp_path)], "options": {"output_mode": "directory", "output_dir": ""}},
    )
    assert res_dir["ok"] is False
    assert res_dir["error_code"] == "OUTPUT_DIR_REQUIRED"

    # Replace mode without explicit confirm_replace=True must be rejected
    res_rep = _call_tool(
        server,
        "dreamx_compress_start",
        {"paths": [str(tmp_path)], "options": {"output_mode": "replace", "confirm_replace": False}},
    )
    assert res_rep["ok"] is False
    assert res_rep["error_code"] == "CONFIRM_REPLACE_REQUIRED"


def test_standalone_deliver_end_to_end_with_mock_resolve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    router = _make_mock_router(tmp_path, monkeypatch)
    server = create_mcp_server(router)

    # 1. Environment check
    env_res = _call_tool(server, "dreamx_environment", {})
    assert env_res["ok"] is True
    assert env_res["backend_mode"] == "standalone"
    assert env_res["data"]["resolve_mode"] == "mock"
    assert env_res["data"]["resolve_connected"] is True

    # 2. Deliver inspect
    inspect_res = _call_tool(server, "dreamx_deliver_inspect", {})
    assert inspect_res["ok"] is True
    timelines = inspect_res["data"]["inventory"]["timelines"]
    assert len(timelines) >= 1
    first_tl = timelines[0]
    assert len(inspect_res["data"]["profiles"]) >= 1

    # 3. Preflight using automatic profile & current project resolution
    pf_res = _call_tool(
        server,
        "dreamx_deliver_preflight",
        {
            "items": [
                {
                    "timeline_id": first_tl["timeline_id"],
                    "basename": "MCP_Test_EP01",
                    "versions": ["0_成片", "5_SRT"],
                }
            ]
        },
    )
    assert pf_res["ok"] is True
    assert pf_res["data"]["ok"] is True
    preflight_id = pf_res["data"]["preflight_id"]
    warning_codes = pf_res["data"].get("warning_codes") or []

    # 4. Start batch (acknowledge any warnings returned by preflight)
    start_res = _call_tool(
        server,
        "dreamx_deliver_start",
        {
            "preflight_id": preflight_id,
            "acknowledged_warning_codes": warning_codes,
        },
    )
    assert start_res["ok"] is True
    batch_id = start_res["data"]["id"]

    # 5. Poll until terminal using wait_seconds
    status_res = _call_tool(
        server,
        "dreamx_deliver_status",
        {"batch_id": batch_id, "wait_seconds": 10, "include_events": True},
    )
    assert status_res["ok"] is True
    assert status_res["data"]["batch"]["status"] == "completed"
    assert len(status_res["data"]["events"]) >= 1

    # 6. List batches
    list_res = _call_tool(server, "dreamx_deliver_status", {})
    assert list_res["ok"] is True
    assert any(b["id"] == batch_id for b in list_res["data"]["batches"])


def test_camera_preview_truncation_and_priority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    router = _make_mock_router(tmp_path, monkeypatch)

    fake_items = [
        {"file_name": f"clip_{i}.wav", "file_path": f"D:/a/{i}.wav", "current_value": "", "status": "audio_skipped"}
        for i in range(40)
    ] + [
        {"file_name": f"A00{i}.mov", "file_path": f"D:/v/A00{i}.mov", "current_value": "", "target_value": "A", "status": "will_change"}
        for i in range(5)
    ]

    monkeypatch.setattr(
        router,
        "camera_operation",
        lambda req, apply=False: (
            "standalone",
            {
                "mode": "resolve",
                "project": "DemoProject",
                "scope": req.scope,
                "pattern": req.pattern,
                "target_property": req.target_property,
                "applied": apply,
                "saved": None,
                "total_scanned": len(fake_items),
                "will_change": 5,
                "unchanged": 0,
                "unmatched": 0,
                "audio_skipped": 40,
                "duplicate_skipped": 0,
                "failed": 0,
                "camera_distribution": {"A": 5},
                "items": list(fake_items),
            },
        ),
    )

    server = create_mcp_server(router)
    res = _call_tool(server, "dreamx_camera_preview", {"max_items": 10})
    assert res["ok"] is True
    assert res["truncated"] is True
    assert res["total_items"] == 45
    assert len(res["data"]["items"]) == 10
    # Highest-priority will_change items must appear before audio_skipped items
    assert all(item["status"] == "will_change" for item in res["data"]["items"][:5])


def test_router_proxy_discovery_and_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("DREAMX_BACKEND_URL", raising=False)
    reg_path = tmp_path / "runtime.json"

    class _StubHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self):
            if self.path == "/api/maintenance/status":
                body = json.dumps({"instance_id": "live-inst-123"}).encode("utf-8")
            elif self.path == "/api/compress/capabilities":
                body = json.dumps({"ffmpeg_available": True, "available_encoders": ["libx264"]}).encode("utf-8")
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

    class _FastLocalServer(ThreadingHTTPServer):
        def server_bind(self) -> None:
            socketserver.TCPServer.server_bind(self)
            host, port = self.server_address[:2]
            self.server_name = str(host)
            self.server_port = int(port)

    httpd = _FastLocalServer(("127.0.0.1", 0), _StubHandler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        register_runtime(port=port, instance_id="live-inst-123", path=reg_path)
        router = BackendRouter(registry_path=reg_path, probe_timeout=1.0)
        assert router.resolve_proxy_url() == f"http://127.0.0.1:{port}"
        mode, caps = router.compress_capabilities()
        assert mode == "proxy"
        assert caps["available_encoders"] == ["libx264"]

        # Mismatched instance_id in runtime.json must fall back to standalone
        register_runtime(port=port, instance_id="stale-inst-999", path=reg_path)
        assert router.resolve_proxy_url() is None
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_stdio_subprocess_handshake_and_tool_call(tmp_path: Path):
    import sys
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    backend_src = str(Path(__file__).resolve().parents[1] / "src")
    env = dict(os.environ)
    env["PYTHONPATH"] = backend_src
    env["RESOLVE_MV_BRIDGE"] = "mock"
    env["DREAMX_RUNTIME_REGISTRY_PATH"] = str(tmp_path / "missing-runtime.json")
    env.pop("DREAMX_BACKEND_URL", None)

    async def _handshake() -> tuple[str, int, dict[str, Any]]:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "resolve_multiversion.mcp_server"],
            env=env,
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                tools_result = await session.list_tools()
                call_result = await session.call_tool("dreamx_environment", {})
                payload = json.loads(call_result.content[0].text)
                return init.serverInfo.name, len(tools_result.tools), payload

    server_name, tool_count, payload = asyncio.run(_handshake())
    assert server_name == "dreamx-toolbox"
    assert tool_count == 13
    assert payload["ok"] is True
    assert payload["backend_mode"] == "standalone"
    assert payload["data"]["resolve_mode"] == "mock"

