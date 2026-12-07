import frappe
from frappe import _


def execute(filters=None):
    filters = frappe._dict(filters or {})
    conditions = {field: filters[field] for field in ("company", "kind", "agent") if filters.get(field)}
    if filters.from_date and filters.to_date:
        conditions["activity_date"] = ["between", [filters.from_date, filters.to_date]]
    elif filters.from_date:
        conditions["activity_date"] = [">=", filters.from_date]
    elif filters.to_date:
        conditions["activity_date"] = ["<=", filters.to_date]
    fields = ["company", "kind", "agent", "status"]
    rows = frappe.get_list("Bevatel Activity", fields=fields + ["count(name) as activities"],
                           filters=conditions, group_by=", ".join(fields), order_by="company, kind, agent",
                           limit_page_length=0)
    columns = [dict(fieldname=k, label=_(label), fieldtype="Data", width=170)
               for k, label in zip(fields, ["Company", "Activity Type", "Provider Agent", "Provider Status"])]
    columns.append(dict(fieldname="activities", label=_("Activities"), fieldtype="Int", width=100))
    return columns, rows
