import hmac
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse

from app.config import Settings, get_settings

logger = logging.getLogger("medbridge.webhooks")

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])


def _extract_message_ids(payload: Dict[str, Any]) -> List[str]:
    """Collect inbound message IDs from a Meta WhatsApp Cloud API payload for diagnostics."""
    message_ids: List[str] = []
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            for msg in value.get("messages") or []:
                if isinstance(msg, dict) and msg.get("id"):
                    message_ids.append(str(msg["id"]))
    return message_ids


@router.get("/whatsapp", response_class=PlainTextResponse)
def verify_whatsapp_webhook(
    request: Request,
    hub_mode: Optional[str] = Query(None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(None, alias="hub.challenge"),
    settings: Settings = Depends(get_settings),
) -> PlainTextResponse:
    """
    Meta WhatsApp Cloud API webhook verification handshake.
    Echoes `hub.challenge` when `hub.mode` is 'subscribe' and `hub.verify_token` matches.
    """
    client_host = request.client.host if request.client else "unknown"
    logger.info(
        "Inbound WhatsApp webhook verification attempt: mode=%s has_challenge=%s client=%s",
        hub_mode,
        bool(hub_challenge),
        client_host,
    )

    if not hub_mode or not hub_verify_token or hub_challenge is None:
        logger.warning("WhatsApp webhook verification missing required query parameters")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required hub.mode, hub.verify_token, or hub.challenge query parameters.",
        )

    token_matches = hmac.compare_digest(hub_verify_token, settings.whatsapp_verify_token)
    if hub_mode != "subscribe" or not token_matches:
        logger.warning("WhatsApp webhook verification failed: invalid mode or token (mode=%s)", hub_mode)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Webhook verification failed.",
        )

    logger.info("WhatsApp webhook verification succeeded for client=%s", client_host)
    return PlainTextResponse(content=hub_challenge, status_code=status.HTTP_200_OK)


@router.post("/whatsapp", status_code=status.HTTP_200_OK)
async def ingest_whatsapp_event(request: Request) -> Dict[str, Any]:
    """
    Receive inbound WhatsApp Cloud API webhook events and return an immediate acknowledgment.
    """
    client_host = request.client.host if request.client else "unknown"
    content_length = request.headers.get("content-length")

    try:
        payload = await request.json()
    except Exception:
        logger.warning("Inbound WhatsApp webhook rejected: invalid JSON payload (client=%s)", client_host)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON webhook payload.",
        )

    if not isinstance(payload, dict):
        logger.warning("Inbound WhatsApp webhook rejected: non-object payload (client=%s)", client_host)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook payload must be a JSON object.",
        )

    obj_type = payload.get("object", "unknown")
    entries = payload.get("entry") or []
    message_ids = _extract_message_ids(payload)

    logger.info(
        "Inbound WhatsApp event received: object=%s entries=%d messages=%d message_ids=%s content_length=%s client=%s",
        obj_type,
        len(entries) if isinstance(entries, list) else 0,
        len(message_ids),
        message_ids,
        content_length,
        client_host,
    )

    return {
        "status": "received",
        "object": obj_type,
        "messages_count": len(message_ids),
    }
