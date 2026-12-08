"""Incremental polling; commit each page together with its next cursor."""
import json
from datetime import datetime, timedelta, timezone

import frappe
from frappe.utils import getdate

from bevatel.sync import call_report, has_next, request, rows_from_response, store_rows, save_history_page


def schedule():
    for stream in ("calls", "chat"):
        accounts = frappe.get_all("Bevatel Account", filters={"enabled": 1, "sync_" + stream: 1}, pluck="name")
        for account in accounts:
            frappe.enqueue(run, queue="long", account=account, stream=stream,
                           job_id=f"bevatel-{account}-{stream}", deduplicate=True)


def run(account, stream):
    for _ in range(30):
        # Serialize public imports and workers. Re-read settings after acquiring the row lock.
        state_field = stream + "_cursor"
        settings = frappe.db.get_value("Bevatel Account", account,
                                       ["enabled", "sync_" + stream, state_field], as_dict=True, for_update=True)
        if not settings or not settings.enabled or not settings["sync_" + stream]:
            return
        doc = frappe.get_doc("Bevatel Account", account)
        state = json.loads(settings[state_field] or "{}")
        today = datetime.now(timezone.utc).date()
        if stream == "calls":
            day = getdate(state.get("day") or doc.sync_from or today)
            if day > today:
                return
            page = state.get("page", 1)
            body = call_report(doc, day, day, page)
            rows = rows_from_response(body, "Call")
            store_rows(doc, "Call", day, rows)
            if has_next(body, page, rows):
                state = {"day": day.isoformat(), "page": page + 1}
                finished = False
            else:
                finished = day == today
                state = {"day": (day if finished else day + timedelta(days=1)).isoformat()}
        else:
            finished = chat_step(doc, state, today)
        frappe.db.set_value("Bevatel Account", account, state_field, json.dumps(state), update_modified=False)
        frappe.db.commit()
        if finished:
            return


def chat_step(doc, state, today):
    page = state.setdefault("page", 1)
    if state.get("conversations"):
        conversation = state["conversations"][0]
        msg_page = state.get("message_page", 1)
        body = request(doc, "POST", "/messages/by-conversation", json={
            "conversationId": conversation, "page": msg_page, "limit": 50})
        rows = rows_from_response(body, "Message")
        store_rows(doc, "Message", today, rows, conversation=conversation, phone=state.get("phone"),
                   contact_id=state.get("contact_id"))
        save_history_page(doc, conversation, msg_page, body)
        if has_next(body, msg_page, rows):
            state["message_page"] = msg_page + 1
        else:
            state["conversations"].pop(0)
            state.pop("message_page", None)
    elif state.get("contacts"):
        contact = state["contacts"][0]
        body = request(doc, "GET", "/conversations/conversation/previous-conversation", params={"id": contact["id"]})
        rows = rows_from_response(body, "Conversation")
        store_rows(doc, "Conversation", today, rows, phone=contact.get("phone"), contact_id=contact["id"])
        state["phone"] = contact.get("phone")
        state["contact_id"] = contact["id"]
        state["conversations"] = [row.get("id") or row.get("_id") or row["conversationId"] for row in rows]
        state["contacts"].pop(0)
    else:
        body = request(doc, "GET", "/contacts", params={"page": page, "per_page": 25})
        rows = rows_from_response(body, "Contact")
        if not rows:
            state.clear()
            return True
        from bevatel.crm import sync_contact
        for row in rows:
            sync_contact(doc, row)
        state.update(page=page + 1, contacts=[{"id": row["id"], "phone": row.get("phone_number") or row.get("phone")} for row in rows])
    return False


def fetch_history(account, conversation):
    from bevatel.crm import scoped_key
    doc = frappe.get_doc("Bevatel Account", account)
    if not doc.enabled:
        return
    activity = frappe.get_doc("Bevatel Activity", scoped_key(doc, "Conversation", conversation))
    state = {"conversations": [conversation], "phone": activity.phone, "contact_id": activity.contact_id}
    while state["conversations"]:
        chat_step(doc, state, datetime.now(timezone.utc).date())
        frappe.db.commit()


@frappe.whitelist(methods=["POST"])
def sync_now(account: str):
    frappe.only_for("System Manager")
    doc = frappe.get_doc("Bevatel Account", account)
    doc.check_permission("write")
    streams = [stream for stream in ("calls", "chat") if doc.get("sync_" + stream)]
    if not doc.enabled or not streams:
        frappe.throw(frappe._("Enable the account and select at least one sync option."))
    for stream in streams:
        frappe.enqueue(run, queue="long", account=account, stream=stream,
                       job_id=f"bevatel-{account}-{stream}", deduplicate=True)
