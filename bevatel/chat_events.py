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
    if event == "webwidget_triggered":
        return {"received": True, "ignored": event}
    is_message = event.startswith("message_")
    chat = body.get("conversation") if is_message else body
    if not isinstance(chat, dict) or not chat.get("id"):
        frappe.throw(frappe._("Missing conversation ID."))
    parent = {"id": chat["id"], "status": chat.get("status"), "channel": chat.get("channel"),
              "created_at": event_time(chat.get("created_at"))}
    contact = (chat.get("meta") or {}).get("sender") or {}
    phone = contact.get("phone_number") or contact.get("phone")
    store_rows(account, "Conversation", today(), [parent], phone=phone, contact_id=contact.get("id"))
    if is_message:
        sender = body.get("sender") or {}
        message = dict(campaign_id=body.get("campaign_id") or body.get("broadcastId"), id=body.get("id"), content=body.get("content"), status=body.get("status"),
                       created_at=event_time(body.get("created_at")), sender_type=sender.get("type"),
                       sender_name=sender.get("name"))
        store_rows(account, "Message", today(), [message], conversation=str(chat["id"]))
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
    # Preserve flat chat payloads even when they include extra data.
    payload = envelope
    if "id" not in envelope and "conversation" not in envelope and isinstance(envelope.get("data"), dict):
        payload = envelope["data"]
    return event, payload
