"""Opt-in local, read-only HTTP and MCP entrypoints for fixed research records."""
import argparse
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import research_resume as core
from .research_resume_io import add_reader_options, canonical, parse_edition, read_bytes, read_settings, resume_view

DASHBOARD = Path(__file__).with_name("research_resume_assets")
ASSETS = {
    "/": ("resume.html", "text/html; charset=utf-8"),
    "/resume.html": ("resume.html", "text/html; charset=utf-8"),
    "/resume.js": ("resume.js", "text/javascript; charset=utf-8"),
    "/resume.css": ("resume.css", "text/css; charset=utf-8"),
}


def _dispatch(catalog, reader, path, query):
    allowed = {"issue", "edition", "key"} if path == "/api/evidence" else {"issue", "edition"}
    try:
        values = parse_qs(query, keep_blank_values=True, max_num_fields=3, strict_parsing=True)
        if set(values) - allowed or any(len(entry) != 1 for entry in values.values()):
            raise ValueError
        issue = values["issue"][0]
        edition = parse_edition(values["edition"][0]) if "edition" in values else None
        if path == "/api/resume":
            return 200, resume_view(catalog, issue, reader, edition=edition)
        return 200, core.evidence(catalog, issue, values["key"][0], reader, edition=edition)
    except (KeyError, ValueError):
        return 400, {"status": "held", "reason": {"code": "invalid_request", "message": "照会条件が不正です"}}


class ResumeHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, catalog, reader, **kwargs):
        self.catalog, self.reader = catalog, reader
        super().__init__(*args, **kwargs)

    def _respond(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                         "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, value):
        self._respond(status, "application/json; charset=utf-8", canonical(value).encode("utf-8"))

    def do_GET(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in hosts:
            self._json(403, {"status": "held", "code": "outside_loopback"})
            return
        origin = self.headers.get("Origin")
        if origin and origin not in {f"http://{host}" for host in hosts}:
            self._json(403, {"status": "held", "code": "outside_origin"})
            return
        try:
            target = urlsplit(self.path)
        except ValueError:
            self._json(400, {"status": "held", "code": "invalid_request"})
            return
        if target.path == "/api/issues":
            self._json(200, {"status": "ok", "issues": sorted(core.catalog_issues(self.catalog))})
            return
        if target.path in {"/api/resume", "/api/evidence"}:
            status, result = _dispatch(self.catalog, self.reader, target.path, target.query)
            self._json(status, result)
            return
        if target.path in ASSETS:
            name, media = ASSETS[target.path]
            try:
                body = read_bytes(DASHBOARD / name)
            except OSError:
                self._json(404, {"status": "held", "code": "asset_unavailable"})
                return
            self._respond(200, media, body)
        else:
            self._json(404, {"status": "held", "code": "unknown_endpoint"})

    def do_POST(self):
        self._json(405, {"status": "held", "code": "read_only"})

    def log_message(self, _format, *_args):
        return


def make_server(catalog, reader, port=0):
    create = partial(ResumeHandler, catalog=catalog, reader=reader)
    return ThreadingHTTPServer(("127.0.0.1", port), create)


def make_mcp(catalog, reader):
    from mcp.server.fastmcp import FastMCP
    from mcp.types import CallToolResult, TextContent, ToolAnnotations

    mcp = FastMCP("agentviz-research")
    read_only = ToolAnnotations(readOnlyHint=True, openWorldHint=False)

    def response(body):
        return CallToolResult(
            content=[TextContent(type="text", text=canonical(body))], structuredContent=body,
        )

    @mcp.tool(annotations=read_only)
    def research_summary(issue: str, edition: int | None = None) -> CallToolResult:
        """Get short research restart context, frozen source pins and unresolved questions."""
        return response(resume_view(catalog, issue, reader, edition=edition))

    @mcp.tool(annotations=read_only)
    def research_evidence(issue: str, key: str, edition: int | None = None) -> CallToolResult:
        """Read an evidence pointer listed by research_summary, with its exact edition and relation."""
        return response(core.evidence(catalog, issue, key, reader, edition=edition))

    return mcp


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agentviz-research-server", description=__doc__)
    add_reader_options(parser)
    mode = parser.add_subparsers(dest="mode", required=True)
    web = mode.add_parser("http")
    web.add_argument("--port", type=int, default=0)
    mode.add_parser("mcp")
    args = parser.parse_args(argv)
    try:
        catalog, reader = read_settings(args)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.mode == "mcp":
        try:
            server = make_mcp(catalog, reader)
        except ModuleNotFoundError as exc:
            if exc.name != "mcp":
                raise
            parser.error("install AgentViz with the research extra to use MCP")
        server.run(transport="stdio")
    else:
        with make_server(catalog, reader, args.port) as server:
            print(f"http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()


if __name__ == "__main__":
    main()
