"""Slack webhook integration."""

from __future__ import annotations

import logging

from convmd.constants import DEFAULT_TIMEOUT
from convmd.core.http import get_client

logger = logging.getLogger(__name__)


def send_to_slack(webhook_url: str, text: str) -> None:
    """POST a plain-text message to a Slack incoming webhook."""
    if not webhook_url:
        return

    logger.info("Sending message to Slack...")
    try:
        with get_client(timeout=DEFAULT_TIMEOUT) as client:
            response = client.post(webhook_url, json={"text": text})
            response.raise_for_status()
        logger.info("Successfully sent message to Slack.")
    except Exception as e:
        logger.error(f"Failed to send message to Slack: {e}")
