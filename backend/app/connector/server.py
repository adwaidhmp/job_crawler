"""The MCP server that Claude connects to, protected by the OAuth server in provider.py."""
from fastapi import FastAPI
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.routing import Route

from app.connector.provider import MCP_PATH, SCOPE, Provider
from app.connector.tools import INSTRUCTIONS, register_tools
from app.core.config import Settings


def create_mcp_app(settings: Settings) -> tuple[MCPServer, Starlette]:
    provider = Provider(settings)
    server = MCPServer(
        "JobHunter AI", instructions=INSTRUCTIONS, version="1.0.0", auth_server_provider=provider, log_level=None,
        auth=AuthSettings(
            issuer_url=settings.public_url, resource_server_url=provider.resource, required_scopes=[SCOPE], scopes_supported=[SCOPE], validate_token_resource=True,
            client_registration_options=ClientRegistrationOptions(enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]),
            revocation_options=RevocationOptions(enabled=True)))
    register_tools(server)
    app = server.streamable_http_app(
        streamable_http_path=MCP_PATH, stateless_http=True, json_response=True,  # no session in memory, so any number of API processes can answer
        # Every request needs a token, so the Host header (which proxies may rewrite) is not checked.
        transport_security=TransportSecuritySettings(validate_host=False, allowed_origins=[
            settings.public_url, *(f"https://{h}" for h in settings.oauth_redirect_hosts), "http://localhost:*", "http://127.0.0.1:*"]))
    return server, app


def mount(app: FastAPI, settings: Settings) -> MCPServer:
    """Serve the connector's paths (/mcp, /authorize, /token, /register, /revoke and /.well-known/…) from the API."""
    server, mcp_app = create_mcp_app(settings)
    for path in dict.fromkeys(route.path for route in mcp_app.routes):
        app.router.routes.append(Route(path, endpoint=mcp_app, include_in_schema=False))
    return server

