from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .accounts import router as accounts_router
from .chat import router as chat_router
from .db import engine
from .errors import Refusal
from .group import router as group_router
from .mcp_server import MCPAuth, mcp, mcp_app
from .oauth import router as oauth_router
from .routes import router
from .support import router as support_router
from .whatsapp import router as whatsapp_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    async with mcp.session_manager.run():
        yield
    await engine.dispose()


app = FastAPI(title="Twiggy API", version="1.0.0", lifespan=lifespan, redirect_slashes=False)
app.include_router(router)
app.include_router(accounts_router)
app.include_router(chat_router)
app.include_router(group_router)
app.include_router(support_router)
app.include_router(oauth_router)
app.include_router(whatsapp_router)

STATUS = {"NOT_FOUND": 404, "INVALID_INPUT": 400, "QUANTITY_INVALID": 400}


@app.exception_handler(Refusal)
async def refused(_: Request, no: Refusal):
    return JSONResponse({"ok": False, "error": no.as_dict()}, STATUS.get(no.code, 409))


class MCPRoute:
    """Serves /mcp and /mcp/ alike, with no redirect: clients drop the token on redirects."""

    def __init__(self, app):
        self.app, self.mcp = app, MCPAuth(mcp_app)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].rstrip("/") == "/mcp":
            scope = {**scope, "path": "/mcp", "raw_path": b"/mcp"}
            return await self.mcp(scope, receive, send)
        return await self.app(scope, receive, send)


app.add_middleware(MCPRoute)
# Any origin may call: auth is a bearer header, never a cookie, so this grants nothing by itself.
# It lets browser-based clients such as MCP Inspector connect.
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
    expose_headers=["Mcp-Session-Id", "WWW-Authenticate"],
)
