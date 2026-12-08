from datetime import datetime, timezone
import hmac
import re

import frappe
from frappe.utils import today

from bevatel.sync import store_rows


def event_time(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc).isoformat()
    return value


@frappe.whitelist(allow_guest=True, methods=["POST"])
def receive(workspace: str | None = None):
    query_workspace = frappe.request.args.get("workspace")
    if workspace and query_workspace and query_workspace != workspace:
        raise frappe.PermissionError
    workspace = query_workspace or workspace
    if not workspace:
        frappe.throw(frappe._("Add the workspace parameter to the chat webhook URL."))
    name = frappe.db.get_value("Bevatel Account", {"workspace_id": workspace, "enabled": 1})
    account = frappe.get_doc("Bevatel Account", name) if name else None
    secret = account.get_password("recording_webhook_secret", raise_exception=False) if account else None
    header = frappe.get_request_header("BevatelWebhookSecret") or ""
    authorized = bool(secret) and hmac.compare_digest(secret.encode(), header.encode())
    del secret, header
    if not authorized:
        raise frappe.PermissionError
    envelope = frappe.request.get_json()
    if isinstance(envelope, dict) and envelope.get("workspace_id") not in (None, workspace):
        raise frappe.PermissionError
    event, body = parse_chat_event(envelope)
    if body.get("workspace_id") not in (None, workspace):
        raise frappe.PermissionError
    if event == "webwidget_triggered":
        return {"received": True, "ignored": event}
    is_message = event.startswith("message_")
    chat, message_body = event_records(event, body)
    channel = chat.get("channel") or body.get("channel")
    if isinstance(channel, dict):
        channel = channel.get("name") or channel.get("id")
    parent = {"id": chat["id"], "status": chat.get("status"), "channel": channel,
              "created_at": event_time(chat.get("created_at"))}
    contact = (chat.get("meta") or {}).get("sender") or body.get("contact") or {}
    phone = contact.get("phone_number") or contact.get("phone")
    parent["contact"] = contact
    store_rows(account, "Conversation", today(), [parent], phone=phone, contact_id=contact.get("id"), raw_payload=envelope)
    if is_message:
        body = message_body
        sender = body.get("sender") or body.get("action_user") or {}
        message = dict(campaign_id=body.get("campaign_id") or body.get("broadcastId"), id=body.get("id"), content=body.get("content"), status=body.get("status"),
                       created_at=event_time(body.get("created_at") or body.get("timestamp")),
                       sender_type=body.get("sender_type") or sender.get("type"),
                       sender_name=sender.get("name") or sender.get("username"), channel=channel)
        store_rows(account, "Message", today(), [message], conversation=str(chat["id"]),
                   phone=phone, contact_id=contact.get("id"), raw_payload=envelope)
    return {"received": True}

def parse_chat_event(envelope):
    if not isinstance(envelope, dict):
        frappe.throw(frappe._("Expected a JSON object from Bevatel Business Chat."))
    name = envelope.get("event") or envelope.get("event_type")
    if not isinstance(name, str) or not name.strip():
        frappe.throw(frappe._("Missing chat event name. Check event or event_type in the webhook request."))
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 _.:-]{0,63}", name):
        frappe.throw(frappe._("Invalid chat event name."))
    event = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", name.strip())
    event = re.sub(r"[ .:-]+", "_", event).lower()
    if event.startswith("call_") or envelope.get("service") == "call-center":
        frappe.throw(frappe._("Call Center event sent to Business Chat. Configure Call Ended on bevatel.recordings.call_ended."))
    if event not in {"message_created", "message_updated", "conversation_created",
                     "conversation_updated", "conversation_status_changed", "webwidget_triggered"}:
        frappe.throw(frappe._("Unsupported Business Chat event: {0}.").format(event))
    payload = envelope
    data = envelope.get("data")
    if isinstance(data, dict) and (
        "id" not in envelope or "event_id" in envelope or "event_type" in envelope
    ) and any(k in data for k in ("message", "conversation", "id", "_id", "conversationId", "conversation_id")):
        payload = data
    return event, payload


def identifier(value):
    if type(value) in (int, str) and str(value).strip():
        return str(value).strip()
    return None


def event_records(event, body):
    is_message = event.startswith("message_")
    message = body.get("message") if isinstance(body.get("message"), dict) else body
    entity = message if is_message else body
    ref = entity.get("conversation") or body.get("conversation")
    chat = ref if isinstance(ref, dict) else ({} if is_message else body)
    candidates = [chat.get("id"), chat.get("_id"), identifier(ref), chat.get("conversationId"),
                  chat.get("conversation_id"), entity.get("conversationId"), entity.get("conversation_id"),
                  body.get("conversationId"), body.get("conversation_id")]
    ids = {identifier(v) for v in candidates if identifier(v)}
    if len(ids) != 1:
        frappe.throw(frappe._("Missing or conflicting conversation ID for {0}. Check the conversation fields in the request body.").format(event))
    if is_message:
        mid = next((identifier(entity.get(k)) for k in ("id", "_id", "message_id", "messageId")
                    if identifier(entity.get(k))), None)
        content = entity.get("content")
        if isinstance(content, dict):
            mid = identifier(content.get("id")) or mid
            message = dict(message, content=content.get("value"))
        if mid is None:
            frappe.throw(frappe._("Missing message ID for {0}.").format(event))
        message = dict(message, id=mid)
    return dict(chat, id=ids.pop()), message
