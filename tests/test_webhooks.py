import logging
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app


@pytest.fixture
def client(monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "test-verify-secret")
    with TestClient(app) as test_client:
        yield test_client
    get_settings.cache_clear()


def test_whatsapp_webhook_verification_succeeds(client, caplog):
    caplog.set_level(logging.INFO, logger="medbridge.webhooks")

    res = client.get(
        "/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "test-verify-secret",
            "hub.challenge": "challenge-98765",
        },
    )

    assert res.status_code == 200
    assert res.text == "challenge-98765"
    assert "WhatsApp webhook verification succeeded" in caplog.text


def test_whatsapp_webhook_verification_rejects_bad_token(client, caplog):
    caplog.set_level(logging.WARNING, logger="medbridge.webhooks")

    res = client.get(
        "/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong-token",
            "hub.challenge": "challenge-98765",
        },
    )

    assert res.status_code == 403
    assert "verification failed" in caplog.text.lower()


def test_whatsapp_webhook_verification_requires_parameters(client):
    res = client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe"})
    assert res.status_code == 400


def test_whatsapp_webhook_ingestion_acknowledges_and_logs(client, caplog):
    caplog.set_level(logging.INFO, logger="medbridge.webhooks")

    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "1029384756",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "messages": [
                                {
                                    "from": "923001234567",
                                    "id": "wamid.HBgMTest123",
                                    "timestamp": "1733210000",
                                    "text": {"body": "Augmentin 625 10 boxes"},
                                    "type": "text",
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }

    res = client.post("/webhooks/whatsapp", json=payload)

    assert res.status_code == 200
    assert res.json() == {
        "status": "received",
        "object": "whatsapp_business_account",
        "messages_count": 1,
    }
    assert "Inbound WhatsApp event received" in caplog.text
    assert "wamid.HBgMTest123" in caplog.text


def test_whatsapp_webhook_ingestion_rejects_invalid_json(client):
    res = client.post(
        "/webhooks/whatsapp",
        content="not-json",
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 400
