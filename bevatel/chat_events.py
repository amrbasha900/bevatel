from datetime import datetime, timezone
import hmac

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
    body = frappe.request.get_json()
    event = body.get("event") if isinstance(body, dict) else None
    if event not in ("message_created", "message_updated", "conversation_created",
                     "conversation_updated", "conversation_status_changed"):
        frappe.throw(frappe._("Unsupported chat event."))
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
