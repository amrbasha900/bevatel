import json

import frappe
from frappe.utils import getdate
from bevatel.sync import request

REPORTS = {
    "Outbound": "/reports/outbound/detailed-calls", "Unanswered": "/reports/unanswered/detailed-calls",
    "Answered": "/reports/answered/detailed-calls", "Distribution": "/reports/distribution/detailed-calls",
    "Agent Availability": "/reports/agents/availability/metrics", "Today Summary": "/reports/summary/calls",
    "Call Search": "/reports/calls", "Broadcasts": "/business-chat/reports/broadcast/list",
    "Contacts": "/business-chat/reports/contacts/overview", "Conversations": "/business-chat/reports/conversations/overview",
    "CSAT": "/business-chat/reports/csat/overview", "Messages": "/business-chat/reports/messages/list",
    "Resolution": "/business-chat/reports/resolutions/average-resolution-time",
    "Responses": "/business-chat/reports/responses/average-response-time", "Users": "/business-chat/reports/users/list",
}


def execute_provider(filters, report=None):
    key = report or (filters or {}).get("metric")
    detail = key in {"Users", "Broadcasts", "Messages"} or not report
    frappe.only_for("System Manager" if detail else ["System Manager", "Sales Manager"])
    if not filters or not filters.get("company"):
        return [], []
    if not frappe.get_list("Company", filters={"name": filters.company}, pluck="name", limit_page_length=1):
        raise frappe.PermissionError
    account = frappe.db.get_value("Bevatel Account", {"company": filters.company, "enabled": 1}, "name")
    if not account:
        return [], [], frappe._("Enable a Bevatel Account for the selected company.")
    doc = frappe.get_doc("Bevatel Account", account)
    path = REPORTS[key]
    page = max(1, int(filters.get("page") or 1))
    first, last = getdate(filters.from_date), getdate(filters.to_date)
    if first > last:
        frappe.throw(frappe._("Check the date range."))
    if path.startswith("/business-chat"):
        body = request(doc, "POST", path, allow_not_found=True, json={"startDate":first.isoformat()+"T00:00:00.000Z",
            "endDate":last.isoformat()+"T23:59:59.999Z", "page":page, "limit":50})
    else:
        params = {} if key == "Today Summary" else {"from_date":first.strftime("%d-%m-%Y"),
            "to_date":last.strftime("%d-%m-%Y"), "page":page, "per_page":50}
        body = request(doc, "GET", path, params=params)
    if body is None:
        return unavailable_report(key, filters.company, first, last, page)
    data = body.get("data")
    if isinstance(data, dict):
        data = next((data[k] for k in ("items","rows","list","data") if isinstance(data.get(k), list)), [data])
    records = [row for row in (data or []) if isinstance(row,dict)]
    keys = list(dict.fromkeys(k for row in records for k in row
                              if k not in ("tags","call_record_url") and not k.lower().startswith("ai")))
    columns = [dict(fieldname="v"+str(i), label=k.replace("_"," ").title(), fieldtype="Data", width=160)
               for i,k in enumerate(keys)]
    rows = [{"v"+str(i):json.dumps(row[k],ensure_ascii=False) if isinstance(row.get(k),(dict,list))
             else row.get(k) for i,k in enumerate(keys)} for row in records]
    return columns, rows

def unavailable_report(key, company, first, last, page):
    explanation = frappe._("Bevatel returned HTTP 404 for this report.")
    scope = {"company": company, "activity_date": ["between", [first, last]]}
    if key == "Messages":
        columns = [dict(fieldname=f, label=frappe._(label), fieldtype=t, width=w) for f, label, t, w in (
            ("provider_time", "Time", "Data", 175), ("sender_name", "Sender", "Data", 150),
            ("conversation", "Conversation", "Data", 170), ("message_text", "Message", "Data", 320))]
        rows = frappe.get_list("Bevatel Message", filters=scope, fields=[c["fieldname"] for c in columns],
                               order_by="provider_time desc, name desc", start=(page-1)*50, page_length=50)
        return columns, rows, explanation + " " + frappe._("Showing locally imported messages only.")
    if key == "Users":
        scope.update(sender_type=["in", ["agent", "user"]], sender_name=["is", "set"])
        rows = frappe.get_list("Bevatel Message", filters=scope, fields=["sender_name", "count(name) as total"],
                               group_by="sender_name", order_by="total desc, sender_name asc",
                               start=(page-1)*50, page_length=50)
        return [{"fieldname":"sender_name","label":frappe._("Sender"),"fieldtype":"Data","width":200},
                {"fieldname":"total","label":frappe._("Imported messages"),"fieldtype":"Int","width":160}], rows, (
            explanation + " " + frappe._("Local counts of imported messages with an identified agent."))
    return [], [], explanation + " " + frappe._("The provider metric is unavailable for this workspace.")
