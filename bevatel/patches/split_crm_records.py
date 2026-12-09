import frappe
from bevatel.crm import project, scoped_key


def execute():
    for kind in ("Conversation", "Call", "Message"):
        last = ""
        while True:
            rows = frappe.get_all("Bevatel Activity", filters={"kind":kind, "name":[">", last]},
                                  fields=["name","company","provider_id"], order_by="name", page_length=300)
            if not rows:
                break
            lead_index = {}
            for row in rows:
                account = frappe.db.get_value("Bevatel Account", {"company":row.company}, ["name","workspace_id","company"], as_dict=True)
                if account and scoped_key(account, kind, row.provider_id) != row.name:
                    account = None
                project(row.name, account, lead_index=lead_index)
            last = rows[-1].name
