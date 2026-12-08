"""Import one explicit provider page. The user can re-read any page safely."""
import hashlib
import json

from bevatel.message_data import message_fields
from datetime import timedelta

import frappe
import requests
from frappe.utils import getdate

from bevatel.recordings import recording_url

from bevatel.bevatel.doctype.bevatel_account.bevatel_account import API_ROOT, SUCCESS_CODES


def rows_from_response(body, kind):
    if not isinstance(body, dict) or body.get("success_code") not in SUCCESS_CODES or "error_code" in body:
        raise ValueError("Unsupported provider response")
    rows = body.get("data")
    if isinstance(rows, dict) and kind == "Conversation":
        rows = rows.get("conversations", rows.get("items", rows.get("data")))
    if not isinstance(rows, list):
        raise ValueError("Unsupported provider rows")
    return rows


@frappe.whitelist(methods=["POST"])
def import_page(account: str, kind: str, start: str, end: str, page: int = 1):
    frappe.only_for("System Manager")
    doc = frappe.get_doc("Bevatel Account", account)
    doc.check_permission("write")
    if not doc.enabled or kind not in ("Call", "Conversation") or page < 1:
        frappe.throw(frappe._("Check the account, activity type and page."))
    first, last = getdate(start), getdate(end)
    if not start or not end or not timedelta(0) <= last - first <= timedelta(days=30):
        frappe.throw(frappe._("Select a period of up to 31 days."))
    rows = report_rows(doc, kind, first, last, page)
    store_rows(doc, kind, first, rows)
    if kind == "Conversation":
        from bevatel.tasks import fetch_history
        for row in rows:
            external = row.get("id") or row.get("_id") or row.get("conversationId")
            frappe.enqueue(fetch_history, queue="long", enqueue_after_commit=True, account=account,
                           conversation=str(external))
    return len(rows)


def request(doc, method, path, allow_not_found=False, **kwargs):
    headers = {"Authorization": "Bearer " + doc.get_password("api_token"),
               "Accept": "application/json", "x-workspace-id": doc.workspace_id}
    try:
        response = requests.request(method, API_ROOT + path, headers=headers,
                                    timeout=(5, 25), allow_redirects=False, **kwargs)
    except requests.RequestException:
        response = None
    finally:
        headers.clear()
    if response is None:
        frappe.throw(frappe._("Could not reach Bevatel. Retry this page."))
    if allow_not_found and response.status_code == 404:
        return None
    if response.status_code != 200:
        frappe.throw(frappe._("Bevatel returned HTTP {0}.").format(response.status_code))
    body = response.json()
    if not isinstance(body, dict) or body.get("success_code") not in SUCCESS_CODES or "error_code" in body:
        frappe.throw(frappe._("Unexpected Bevatel response."))
    return body


def report_rows(doc, kind, first, last, page):
    if kind == "Call":
        body = call_report(doc, first, last, page)
    else:
        body = request(doc, "POST", "/business-chat/reports/conversations/list", json={
            "startDate": first.isoformat() + "T00:00:00.000Z", "endDate": last.isoformat() + "T23:59:59.999Z",
            "page": page, "limit": 50})
    return rows_from_response(body, kind)


def call_report(doc, first, last, page):
    return request(doc, "GET", "/reports/calls", params={
        "from_date": first.strftime("%d-%m-%Y"), "to_date": last.strftime("%d-%m-%Y"),
        "page": page, "per_page": 50})


def has_next(body, page, rows):
    last_page = (body.get("meta") or {}).get("last_page")
    if last_page is not None:
        return page < int(last_page)
    return len(rows) == 50


def store_rows(doc, kind, first, rows, conversation=None, phone=None, contact_id=None, raw_payload=None):
    account = doc.name
    frappe.db.get_value("Bevatel Account", account, "name", for_update=True)
    lead_index = {}
    for row in rows:
        external = row.get("id", row.get("_id", row.get("conversationId") if kind == "Conversation" else None)) if isinstance(row, dict) else None
        if not isinstance(external, (str, int)) or not str(external).strip():
            frappe.throw(frappe._("A row has no stable provider ID. This page was not imported."))
        key = hashlib.sha256(f"{account}/{doc.workspace_id}/{kind}/{external}".encode()).hexdigest()
        values = dict(provider_json=json.dumps(raw_payload if raw_payload is not None else row, ensure_ascii=False),
                      provider_time=row.get("timestamp") or row.get("date") or row.get("created_at") or row.get("createdAt"),
                      status=row.get("event") or row.get("status"), agent=row.get("agent_number") or row.get("agent"),
                      phone=row.get("number") or phone, talk_time=row.get("talk_time"),
                      conversation_id=conversation, sender_type=row.get("sender_type"),
                      message_text=row.get("content") if kind == "Message" else None)
        if kind in ("Conversation", "Message"):
            values.update(channel=row.get("channel_name") or row.get("channel") or row.get("channelId"),
                          contact_id=contact_id or row.get("contactId"),
                          sender_name=row.get("sender_name") or row.get("senderName"))
        if kind == "Message":
            values.update(message_fields(row))
        if kind == "Call" and recording_url(row.get("call_record_url")):
            values["recording_url"] = row["call_record_url"]
        if kind == "Message" and conversation:
            values["conversation"] = hashlib.sha256(f"{account}/{doc.workspace_id}/Conversation/{conversation}".encode()).hexdigest()
        timestamp = values["provider_time"]
        if timestamp:
            try:
                values["activity_date"] = getdate(timestamp).isoformat()
            except (ValueError, TypeError):
                pass
        values = {k: str(v) for k, v in values.items() if isinstance(v, (int, str))}
        if frappe.db.exists("Bevatel Activity", key):
            if values:
                frappe.db.set_value("Bevatel Activity", key, values)
        else:
            frappe.get_doc(dict(doctype="Bevatel Activity", company=doc.company, kind=kind,
                                provider_id=str(external), period_start=first, **values)).insert(
                                    ignore_permissions=True, set_name=key)
        from bevatel.crm import project
        project(key, doc, row, lead_index)
        if values.get("recording_url") and not frappe.db.get_value("Bevatel Activity", key, "recording_file"):
            from bevatel.audio_files import queue_recording
            queue_recording(key)
    if kind == "Message" and conversation and rows:
        from bevatel.crm import scoped_key
        frappe.get_doc("Bevatel Conversation", scoped_key(doc, "Conversation", conversation)).notify_update()
    return len(rows)


def save_history_page(account, conversation, page, body):
    from bevatel.crm import scoped_key
    key = scoped_key(account, "Conversation", conversation)
    previous = frappe.db.get_value("Bevatel Conversation", key, "messages_json", for_update=True)
    pages = json.loads(previous) if previous and page != 1 else {}
    pages[str(page)] = body
    frappe.db.set_value("Bevatel Conversation", key, "messages_json",
                        json.dumps(pages, ensure_ascii=False), update_modified=False)
