import asyncio
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Thread
from urllib.parse import urlencode

import pytest

from agentviz.research_resume_io import read_settings
from agentviz.research_resume_server import make_server


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "research_resume"
OPTIONS = ["--catalog", str(EXAMPLE / "catalog.json"), "--fixed-dir", str(EXAMPLE / "resources")]


def _command(module, *arguments):
    return [sys.executable, "-B", "-X", "utf8", "-m", module, *OPTIONS, *arguments]


def _cli(cwd, *arguments):
    return subprocess.run(
        _command("agentviz.research_resume_io", *arguments),
        cwd=cwd, capture_output=True, encoding="utf-8", timeout=15, check=False,
    )


def test_example_cli_pins_exact_edition_and_stages_history(tmp_path):
    summary = _cli(tmp_path, "summary", "DEMO-1")
    assert summary.returncode == 0, summary.stderr
    body = json.loads(summary.stdout)
    assert body["edition"] == 2 and body["previous_edition"] == 1
    assert body["evidence"]["count"]["pointer"] == "/reading/count"
    assert body["candidates"]["execution_authorized"] is False
    assert body["candidates"]["items"][0]["evidence_key"] == "decision"

    old = _cli(tmp_path, "evidence", "DEMO-1", "count", "--edition", "1")
    assert old.returncode == 0 and json.loads(old.stdout)["value"] == 3
    missing = _cli(tmp_path, "summary", "DEMO-1", "--edition", "99")
    assert missing.returncode == 2
    assert json.loads(missing.stdout)["reason"]["code"] == "edition_unavailable"

    output = tmp_path / "history"
    exported = _cli(tmp_path, "export-history", "DEMO-1", str(output))
    checked = _cli(tmp_path, "verify-history", "DEMO-1", str(output))
    assert exported.returncode == checked.returncode == 0
    assert json.loads(exported.stdout) == json.loads(checked.stdout)
    assert json.loads(checked.stdout)["editions"] == [1, 2]
    projection = json.loads((output / "projection.json").read_text(encoding="utf-8"))
    relations = {row["edge"]["id"]: row for row in projection["relations"]}
    support = relations["repeatability-samples"]
    challenge = relations["sample-counterexample"]
    assert support["source"] == challenge["source"] == body["evidence"]["count"]["source"]
    assert support["discourse"]["direction"] == "reverse-reference"
    assert challenge["discourse"]["direction"] == "same"


def test_cli_has_no_default_catalog_or_data_source(tmp_path):
    for options, expected_message in [([], "--catalog"), (OPTIONS[:2], "--fixed-dir")]:
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "agentviz.research_resume_io", *options, "summary", "DEMO-1"],
            cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=15, check=False,
        )
        assert result.returncode == 2 and expected_message in result.stderr
        assert not result.stdout


def test_stdio_uses_same_catalog_and_exposes_only_read_tools(tmp_path):
    mcp = pytest.importorskip("mcp")
    from mcp.client.stdio import stdio_client

    command, *args = _command("agentviz.research_resume_server", "mcp")
    env = {"PYTHONPATH": os.environ["PYTHONPATH"]} if "PYTHONPATH" in os.environ else None
    params = mcp.StdioServerParameters(command=command, args=args, cwd=tmp_path, env=env)
    expected_summary = json.loads(_cli(tmp_path, "summary", "DEMO-1", "--edition", "2").stdout)
    expected_evidence = json.loads(_cli(tmp_path, "evidence", "DEMO-1", "relation", "--edition", "2").stdout)

    async def compare():
        async with stdio_client(params) as (read_stream, write_stream):
            async with mcp.ClientSession(read_stream, write_stream) as client:
                await client.initialize()
                tools = await client.list_tools()
                assert {tool.name for tool in tools.tools} == {"research_summary", "research_evidence"}
                assert all(tool.annotations.readOnlyHint and not tool.annotations.openWorldHint for tool in tools.tools)
                request = {"issue": "DEMO-1", "edition": 2}
                summary = await client.call_tool("research_summary", request)
                detail = await client.call_tool("research_evidence", {**request, "key": "relation"})
                assert not summary.isError and not detail.isError
                assert summary.structuredContent == expected_summary
                assert detail.structuredContent == expected_evidence
                assert detail.structuredContent["relationship"]["from"] == "repeatability"

    asyncio.run(asyncio.wait_for(compare(), timeout=20))


def test_loopback_dashboard_discovers_catalog_and_returns_same_summary(tmp_path):
    from argparse import Namespace

    catalog, reader = read_settings(Namespace(
        catalog=EXAMPLE / "catalog.json", fixed_dir=EXAMPLE / "resources", archive=None, db=None,
    ))
    with make_server(catalog, reader) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)

        def get(path, *, headers=None, method="GET"):
            connection.request(method, path, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read()

        try:
            assert json.loads(get("/api/issues")[1]) == {"status": "ok", "issues": ["DEMO-1"]}
            for asset in ("/", "/resume.css", "/resume.js"):
                status, content = get(asset)
                assert status == 200 and content
            url = "/api/resume?" + urlencode({"issue": "DEMO-1", "edition": 2})
            assert json.loads(get(url)[1]) == json.loads(_cli(tmp_path, "summary", "DEMO-1", "--edition", "2").stdout)
            assert get(url, headers={"Host": "example.invalid"})[0] == 403
            assert get(url, headers={"Origin": "http://example.invalid"})[0] == 403
            assert get(url, method="POST")[0] == 405
        finally:
            connection.close()
            server.shutdown()
            worker.join()
