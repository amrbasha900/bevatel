import hmac
from urllib.parse import urlsplit

import frappe
from frappe.utils import today


def recording_url(value):
    if not isinstance(value, str) or any(ord(char) < 33 for char in value) or "\\" in value:
        return None
    try:
        url = urlsplit(value)
        if url.scheme == "https" and url.hostname and not url.username and not url.password:
            return value
    except ValueError:
        pass
    return None


@frappe.whitelist(allow_guest=True, methods=["POST"])
def call_ended():
    from bevatel.sync import store_rows

    body = frappe.request.get_json()
    if not isinstance(body, dict) or not isinstance(body.get("workspace_id"), str):
        frappe.throw(frappe._("Invalid webhook payload."))
    account = frappe.db.get_value("Bevatel Account", {"workspace_id": body["workspace_id"], "enabled": 1})
    doc = frappe.get_doc("Bevatel Account", account) if account else None
    secret = doc.get_password("recording_webhook_secret", raise_exception=False) if doc else None
    supplied = (frappe.get_request_header("BevatelWebhookSecret")
                or frappe.get_request_header("X-Bevatel-Webhook-Secret") or "")
    if not secret or not hmac.compare_digest(secret.encode(), supplied.encode()):
        raise frappe.PermissionError
    row = body.get("data")
    if body.get("service") != "call-center" or not isinstance(row, dict) or not row.get("id"):
        frappe.throw(frappe._("Invalid webhook payload."))
    event = {"id": row["id"], "date": row.get("ended_at"), "agent": row.get("extension"),
             "status": row.get("dial_status"), "number": row.get("connected_line_num")}
    if row.get("call_record_url"):
        url = recording_url(row["call_record_url"])
        if not url:
            frappe.throw(frappe._("Invalid recording URL."))
        event["call_record_url"] = url
    store_rows(doc, "Call", today(), [dict(row, **event)], raw_payload=body)
    return {"received": True}
