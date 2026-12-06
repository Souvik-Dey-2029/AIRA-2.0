"""FastAPI local bridge for the AIRA Python Desktop Automation Engine.

Binds strictly to 127.0.0.1 and authenticates requests using X-Aira-Local-Token.
Run on Windows with:
    python -m automation.server
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from automation.config import AutomationConfig, load_config, verify_local_token
from automation.engine import AutomationEngine


class ExecuteRequest(BaseModel):
    command_id: str | None = Field(default=None, max_length=100)
    action: str = Field(..., min_length=1, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)
    confirmed: bool = False


class ConfirmRequest(BaseModel):
    approve: bool
    confirmation_id: str | None = Field(default=None, max_length=100)


def create_app(
    config: AutomationConfig | None = None,
    engine: AutomationEngine | None = None,
) -> FastAPI:
    cfg = config or load_config()
    automation_engine = engine or AutomationEngine(config=cfg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await automation_engine.shutdown()

    app = FastAPI(
        title="AIRA Local Desktop Automation Engine",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.allowed_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Aira-Local-Token"],
    )

    def require_local_auth(
        x_aira_local_token: str | None = Header(default=None, alias="X-Aira-Local-Token"),
    ) -> None:
        if not verify_local_token(cfg.auth_token, x_aira_local_token):
            raise HTTPException(status_code=401, detail="Invalid or missing local automation token.")

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return automation_engine.health()

    @app.get("/capabilities", dependencies=[Depends(require_local_auth)])
    async def get_capabilities() -> dict[str, Any]:
        return automation_engine.capabilities()

    @app.get("/diagnostics", dependencies=[Depends(require_local_auth)])
    async def get_diagnostics() -> dict[str, Any]:
        return automation_engine.diagnostics()

    @app.get("/context", dependencies=[Depends(require_local_auth)])
    async def get_context() -> dict[str, Any]:
        return automation_engine.get_context()

    @app.post("/execute", dependencies=[Depends(require_local_auth)])
    async def execute_action(req: ExecuteRequest) -> dict[str, Any]:
        result = await automation_engine.execute(
            action=req.action,
            params=req.params,
            command_id=req.command_id,
            confirmed=req.confirmed,
        )
        return result.to_dict()

    @app.post("/interrupt", dependencies=[Depends(require_local_auth)])
    async def interrupt_action() -> dict[str, Any]:
        return automation_engine.interrupt()

    @app.post("/confirm", dependencies=[Depends(require_local_auth)])
    async def confirm_action(req: ConfirmRequest) -> dict[str, Any]:
        result = await automation_engine.confirm_pending(
            approve=req.approve,
            confirmation_id=req.confirmation_id,
        )
        return result.to_dict()

    return app


def main() -> None:
    import uvicorn

    cfg = load_config()
    app = create_app(config=cfg)
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="info")


if __name__ == "__main__":
    main()
