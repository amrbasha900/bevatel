import json
from urllib.parse import quote

import frappe
from frappe.utils import today
from bevatel.crm import campaign, scoped_key, sync_contact, upsert
from bevatel.sync import request, rows_from_response, store_rows


DIRECTORIES = {"Contacts": ("Contact", "/contacts"), "Agents": ("Agent", "/settings/agents"), "Queues": ("Queue", "/settings/queues"),
               "Channels": ("Channel", "/conversations/channels"), "Campaigns": ("Campaign", "/campaigns")}


@frappe.whitelist(methods=["POST"])
def sync_directory(account: str, directory: str):
    frappe.only_for("System Manager")
    doc = frappe.get_doc("Bevatel Account", account)
    doc.check_permission("write")
    if not doc.enabled or directory not in DIRECTORIES:
        frappe.throw(frappe._("Select an enabled account and directory."))
    frappe.enqueue(load_directory, account=account, directory=directory, queue="long",
                   job_id=f"bevatel-dir-{account}-{directory}", deduplicate=True)


def pages(account, path, pagination):
    page = 1
    while True:
        params = {"page":page, pagination:50} if pagination else {}
        body = request(account, "GET", path, params=params)
        rows = rows_from_response(body, "Directory")
        yield rows
        last = (body.get("meta") or {}).get("last_page")
        if not pagination or not rows or (page >= int(last) if last is not None else len(rows) < 50):
            break
        page += 1


def load_directory(account, directory):
    doc = frappe.get_doc("Bevatel Account", account)
    if not doc.enabled:
        return
    kind, path = DIRECTORIES[directory]
    pagination = {"Channel":"limit", "Campaign":"per_page", "Contact":"per_page"}.get(kind)
    for rows in pages(doc, path, pagination):
        for row in rows:
            if kind == "Contact":
                frappe.db.get_value("Bevatel Account", account, "name", for_update=True)
                sync_contact(doc, row)
            elif kind == "Campaign":
                external = row["campaign_id"]
                campaign(doc, external, "Call Center", row.get("name"), raw=row)
                for calls in pages(doc, "/campaigns/" + quote(str(external), safe="") + "/calls", "per_page"):
                    for call in calls:
                        call_id = call.get("call_id")
                        if call_id:
                            store_rows(doc, "Call", today(), [dict(id=call_id, campaign_id=external,
                                number=call.get("phone_number"), date=call.get("date_time"),
                                event=call.get("call_outcome"), call_record_url=None if call.get("recording_expired")
                                else call.get("call_record_url"))], raw_payload=call)
                    frappe.db.commit()
            else:
                external = row["id"] if kind == "Channel" else row["number"]
                upsert("Bevatel " + kind, scoped_key(doc, kind, external), dict(
                    company=doc.company, provider_id=str(external), display_name=row.get("name"),
                    provider_json=json.dumps(row, ensure_ascii=False)))
        frappe.db.commit()
