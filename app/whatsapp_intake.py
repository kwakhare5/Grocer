import json
import re

from app.queue import Intake, WorkQueue
from app.webhook import InvalidWebhookPayload


class WhatsAppIntake:
    def __init__(self, queue: WorkQueue, phone_number_id: str) -> None:
        if not re.fullmatch(r"[0-9]+", phone_number_id):
            raise ValueError("Invalid WhatsApp destination ID")
        self._queue = queue
        self._phone_number_id = phone_number_id

    async def __call__(self, raw: bytes) -> None:
        payload = json.loads(raw)
        if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
            raise InvalidWebhookPayload
        entries = payload.get("entry")
        if not isinstance(entries, list) or not entries:
            raise InvalidWebhookPayload
        batch = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise InvalidWebhookPayload
            changes = entry.get("changes")
            if not isinstance(changes, list) or not changes:
                raise InvalidWebhookPayload
            for change in changes:
                if not isinstance(change, dict) or change.get("field") != "messages":
                    raise InvalidWebhookPayload
                value = change.get("value")
                if (
                    not isinstance(value, dict)
                    or value.get("messaging_product") != "whatsapp"
                    or "errors" in value
                ):
                    raise InvalidWebhookPayload
                metadata = value.get("metadata")
                if not isinstance(metadata, dict) or metadata.get("phone_number_id") != self._phone_number_id:
                    raise InvalidWebhookPayload
                statuses = value.get("statuses", [])
                messages = value.get("messages", [])
                if (
                    not isinstance(statuses, list)
                    or not isinstance(messages, list)
                    or not (statuses or messages)
                ):
                    raise InvalidWebhookPayload
                for status in statuses:
                    if (
                        not isinstance(status, dict)
                        or not isinstance(status.get("id"), str)
                        or not status["id"]
                        or not isinstance(status.get("status"), str)
                        or status.get("status") not in {"sent", "delivered", "read", "failed", "deleted"}
                    ):
                        raise InvalidWebhookPayload
                for message in messages:
                    if not isinstance(message, dict):
                        raise InvalidWebhookPayload
                    event_id = message.get("id")
                    shopper_id = message.get("from")
                    if (
                        not isinstance(event_id, str)
                        or not event_id
                        or not isinstance(shopper_id, str)
                        or not shopper_id
                    ):
                        raise InvalidWebhookPayload
                    context = message.get("context")
                    if context is not None and (
                        not isinstance(context, dict)
                        or not isinstance(context.get("id"), str)
                        or not context["id"]
                    ):
                        raise InvalidWebhookPayload
                    if message.get("type") == "text":
                        text = message.get("text")
                        if not isinstance(text, dict) or not isinstance(text.get("body"), str):
                            raise InvalidWebhookPayload
                        item = {"type": "text", "text": {"body": text["body"]}}
                    elif message.get("type") == "interactive":
                        interactive = message.get("interactive")
                        if not isinstance(interactive, dict):
                            raise InvalidWebhookPayload
                        subtype = interactive.get("type")
                        if subtype not in ("button_reply", "list_reply"):
                            raise InvalidWebhookPayload
                        reply = interactive.get(subtype)
                        if (
                            not isinstance(reply, dict)
                            or not isinstance(reply.get("id"), str)
                            or not reply["id"]
                            or context is None
                        ):
                            raise InvalidWebhookPayload
                        if subtype == "button_reply":
                            item = {"type": "interactive", "interactive": {
                                "type": "button_reply", "button_reply": {"id": reply["id"]}
                            }}
                        else:
                            item = {"type": "unsupported", "original_type": "interactive"}
                    elif message.get("type") == "unsupported":
                        errors = message.get("errors")
                        if errors is not None and (
                            not isinstance(errors, list)
                            or not errors
                            or any(
                                not isinstance(error, dict)
                                or type(error.get("code")) is not int
                                for error in errors
                            )
                        ):
                            raise InvalidWebhookPayload
                        item = {"type": "unsupported", "original_type": "unsupported"}
                    elif (
                        isinstance(message.get("type"), str)
                        and message["type"] in {"image", "audio", "video", "document", "sticker"}
                    ):
                        media_type = message["type"]
                        media = message.get(media_type)
                        if (
                            not isinstance(media, dict)
                            or not isinstance(media.get("id"), str)
                            or not media["id"]
                        ):
                            raise InvalidWebhookPayload
                        item = {"type": "unsupported", "original_type": media_type}
                    elif (
                        isinstance(message.get("type"), str)
                        and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", message["type"])
                    ):
                        message_type = message["type"]
                        content = message.get(message_type)
                        if not isinstance(content, (dict, list)) or not content:
                            raise InvalidWebhookPayload
                        item = {"type": "unsupported", "original_type": message_type}
                    else:
                        raise InvalidWebhookPayload
                    if context is not None:
                        item["context"] = {"id": context["id"]}
                    batch.append(Intake(event_id, shopper_id, item))
        if batch:
            await self._queue.enqueue_batch(batch)
