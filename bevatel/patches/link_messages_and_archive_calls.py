import hashlib

import frappe

from bevatel.audio_files import queue_recording


def execute():
    # Match the original account-scoped keys before linking existing history.
    for account in frappe.get_all("Bevatel Account", fields=["name", "company", "workspace_id"]):
        prefix = f"{account.name}/{account.workspace_id}/"
        last = ""
        while True:
            rows = frappe.get_all("Bevatel Activity", fields=["name", "provider_id", "conversation_id"],
                                  filters={"kind": "Message", "company": account.company, "name": [">", last]},
                                  order_by="name", limit_page_length=500)
            if not rows:
                break
            for row in rows:
                if not row.conversation_id or row.name != key(prefix, "Message", row.provider_id):
                    continue
                parent = key(prefix, "Conversation", row.conversation_id)
                if frappe.db.exists("Bevatel Activity", parent):
                    frappe.db.set_value("Bevatel Activity", row.name, "conversation", parent, update_modified=False)
            last = rows[-1].name
    for name in frappe.get_all("Bevatel Activity", filters={"kind": "Call", "recording_url": ["is", "set"],
                                                           "recording_file": ["is", "not set"]}, pluck="name"):
        queue_recording(name)


def key(prefix, kind, external):
    return hashlib.sha256(f"{prefix}{kind}/{external}".encode()).hexdigest()
