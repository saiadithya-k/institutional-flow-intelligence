"""Global Terminal API. Every outside address is fixed on the server; users send only commands and symbols."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.exceptions import IFIException
from app.global_terminal.panels import FUNCTIONS
from app.security.dependencies import get_current_user, require_owner
from app.security.schemas import AuthenticatedPrincipal

router = APIRouter(prefix="/global-terminal", tags=["Global Terminal"])

Command = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Symbol = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=24)]


class LayoutChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    commands: list[Command] | None = Field(default=None, max_length=12)
    watch: list[Symbol] | None = Field(default=None, max_length=40)


class NewAlert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: Symbol
    kind: Literal["above", "below", "up", "down", "funding"]
    value: float = Field(gt=0, le=1e12, allow_inf_nan=False)


class AlertView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    symbol: str
    kind: str
    value: float
    base: float
    state: str
    created_at: datetime
    fired_at: datetime | None
    fired_price: float | None
    seen_at: datetime | None


@router.get("/commands", summary="List the terminal commands")
async def commands() -> list[dict[str, Any]]:
    return [{"code": c, "title": t, "group": g, "needs_symbol": s} for c, (t, g, s) in FUNCTIONS.items()]


@router.get("/panel", summary="Run one terminal command")
async def panel(
    request: Request,
    command: Annotated[str, Query(min_length=1, max_length=80)],
    option: Annotated[list[str] | None, Query(max_length=8)] = None,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    """`option` is a repeated `name:value`, such as `iv:1h`."""
    options: dict[str, str] = {}
    for item in option or []:
        name, _, value = item.partition(":")
        if len(item) > 540 or not name.isidentifier():
            raise IFIException(status_code=400, error_code="GLOBAL_TERMINAL_REQUEST", message="An option is not valid.")
        options[name] = value
    return await request.app.state.global_terminal.show(command, options, user_id=principal.user_id, is_owner=principal.is_super_admin)


@router.get("/layout", summary="Your open panels and world watchlist")
async def layout(request: Request, principal: AuthenticatedPrincipal = Depends(get_current_user)) -> dict[str, list[str]]:
    return await request.app.state.global_terminal.layout(principal.user_id)


@router.put("/layout", summary="Save your open panels or world watchlist")
async def save_layout(request: Request, body: LayoutChange, principal: AuthenticatedPrincipal = Depends(get_current_user)) -> dict[str, list[str]]:
    return await request.app.state.global_terminal.save_layout(principal.user_id, commands=body.commands, watch=body.watch)


# Price sources allow personal use only, so price alerts are for the owner.


@router.get("/alerts", response_model=list[AlertView], summary="Your price alerts (owner only)")
async def alerts(request: Request, principal: AuthenticatedPrincipal = Depends(require_owner)) -> Any:
    return await request.app.state.global_terminal.alerts(principal.user_id)


@router.post("/alerts", response_model=AlertView, status_code=201, summary="Add a price alert (owner only)")
async def add_alert(request: Request, body: NewAlert, principal: AuthenticatedPrincipal = Depends(require_owner)) -> Any:
    return await request.app.state.global_terminal.add_alert(principal.user_id, symbol=body.symbol, kind=body.kind, value=body.value)


@router.post("/alerts/seen", status_code=204, summary="Mark price alerts as seen (owner only)")
async def seen(request: Request, principal: AuthenticatedPrincipal = Depends(require_owner)) -> None:
    await request.app.state.global_terminal.mark_seen(principal.user_id)


@router.delete("/alerts/{alert_id}", status_code=204, summary="Delete a price alert (owner only)")
async def delete_alert(request: Request, alert_id: UUID, principal: AuthenticatedPrincipal = Depends(require_owner)) -> None:
    await request.app.state.global_terminal.delete_alert(principal.user_id, alert_id)
