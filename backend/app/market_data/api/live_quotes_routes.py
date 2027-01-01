"""Latest prices, for the owner only: both providers allow personal use, not display to others."""

from fastapi import APIRouter, Depends, Request

from app.market_data.quotes.service import LiveQuotesResult
from app.security.dependencies import require_owner
from app.security.schemas import AuthenticatedPrincipal

router = APIRouter(prefix="/market-data/quotes", tags=["Live Prices"])


@router.get("/latest", response_model=LiveQuotesResult, summary="Latest Indian and US prices (owner only)")
async def latest_quotes(
    request: Request, principal: AuthenticatedPrincipal = Depends(require_owner)
) -> LiveQuotesResult:
    watched = request.app.state.surveillance_service.watchlists.get_priority_instrument_keys(
        owner_user_id=principal.user_id
    )
    return await request.app.state.live_quote_service.latest(watched=watched)
