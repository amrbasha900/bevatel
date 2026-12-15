import json
from datetime import datetime, time

import frappe
from frappe.utils import get_system_timezone, getdate
from zoneinfo import ZoneInfo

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
# Endpoints that accept page/limit (or page/per_page). The overview endpoints reject them with HTTP 400.
PAGED = {"Outbound", "Unanswered", "Answered", "Distribution", "Call Search", "Broadcasts", "CSAT", "Messages", "Users"}
PAGE_SIZE = 50
# Provider bookkeeping that is not report data.
SKIP_KEYS = {"tags", "call_record_url", "details", "timestamp", "message", "status", "period",
             "comparisonPeriod", "chart", "sort", "meta", "totalRecords", "startDate", "endDate"}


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
    zone = ZoneInfo(get_system_timezone())
    if path.startswith("/business-chat"):
        # Report days are the site's local days, sent to the provider as UTC instants.
        body = {"startDate": utc_iso(datetime.combine(first, time.min, zone)),
                "endDate": utc_iso(datetime.combine(last, time.max, zone))}
        if key in PAGED:
            body.update(page=page, limit=PAGE_SIZE)
        body = request(doc, "POST", path, allow_not_found=True, json=body)
    else:
        # Without time_zone the provider uses UTC days and returns UTC times.
        params = {"time_zone": utc_offset(datetime.combine(last, time(12), zone))}
        if key != "Today Summary":
            params.update(from_date=first.strftime("%d-%m-%Y"), to_date=last.strftime("%d-%m-%Y"))
        if key in PAGED:
            params.update(page=page, per_page=PAGE_SIZE)
        body = request(doc, "GET", path, params=params)
    if body is None:
        return unavailable_report(key, filters.company, first, last, page)
    data, meta = unwrap(body)
    if isinstance(data, list):
        columns, rows = table(data)
    else:
        columns, rows = metrics(data)
    return columns, rows, page_note(meta, page)


def utc_iso(moment):
    return moment.astimezone(ZoneInfo("UTC")).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def utc_offset(moment):
    minutes = int(moment.utcoffset().total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    return "{}{:02d}:{:02d}".format(sign, abs(minutes) // 60, abs(minutes) % 60)


def unwrap(body):
    """Business Chat nests the payload as data.data and keeps rows and meta beside it."""
    data, meta = body.get("data"), body.get("meta")
    while isinstance(data, dict):
        meta = data.get("meta") if isinstance(data.get("meta"), dict) else meta
        rows = next((data[k] for k in ("items", "rows", "list", "data") if isinstance(data.get(k), list)), None)
        if rows is not None:
            return rows, meta
        if isinstance(data.get("data"), dict):
            data = data["data"]
            continue
        return data, meta
    return data or [], meta


def table(records):
    records = [row for row in records if isinstance(row, dict)]
    keys = list(dict.fromkeys(k for row in records for k in row
                              if k not in SKIP_KEYS and not k.lower().startswith("ai")))
    columns = [dict(fieldname=frappe.scrub(k), label=label(k), fieldtype="Data", width=160) for k in keys]
    rows = [{frappe.scrub(k): display(row.get(k)) for k in keys} for row in records]
    return columns, rows


def metrics(data):
    """Flatten an overview object into metric/value rows."""
    rows = []

    def walk(value, trail):
        if isinstance(value, dict):
            if set(value) >= {"current", "prev"}:
                rows.append(dict(metric=" › ".join(trail), value=display(value.get("current")),
                                 previous=display(value.get("prev")), change=display(value.get("percentage"))))
                return
            for k, v in value.items():
                if k not in SKIP_KEYS and k not in ("showLabel", "type"):
                    walk(v, trail + [label(k)])
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict) and ("label" in item or "key" in item):
                    name = str(item.get("label", item.get("key")))
                    shown = item.get("count", item.get("value"))
                    rows.append(dict(metric=" › ".join(trail + [name]), value=display(shown)))
        else:
            rows.append(dict(metric=" › ".join(trail), value=display(value)))

    walk(data or {}, [])
    columns = [dict(fieldname="metric", label=frappe._("Metric"), fieldtype="Data", width=300),
               dict(fieldname="value", label=frappe._("Value"), fieldtype="Data", width=140)]
    if any("previous" in row for row in rows):
        columns += [dict(fieldname="previous", label=frappe._("Previous Period"), fieldtype="Data", width=140),
                    dict(fieldname="change", label=frappe._("Change %"), fieldtype="Data", width=110)]
    return columns, rows


def label(key):
    spaced = "".join(" " + c if c.isupper() and i else c for i, c in enumerate(key))
    return spaced.replace("_", " ").strip().title()


def display(value):
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value


def page_note(meta, page):
    if not isinstance(meta, dict) or int(meta.get("last_page") or 1) <= 1:
        return None
    total = meta.get("total", meta.get("totalItems"))
    if isinstance(total, dict):
        total = total.get("value")
    return frappe._("Page {0} of {1} ({2} records). Change the Page filter to see more.").format(
        page, meta["last_page"], total)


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
