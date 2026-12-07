import hashlib
import unicodedata

import frappe


def phone_suffix(value):
    digits = "".join(str(unicodedata.decimal(c)) for c in str(value or "") if c.isdecimal())
    return digits[-9:] if len(digits) >= 9 else ""


def resolve_lead(company, phone, index=None):
    suffix = phone_suffix(phone)
    if not suffix:
        return None
    index = {} if index is None else index
    if company not in index:
        fields = [f for f in ("mobile_no", "whatsapp_no", "phone") if frappe.get_meta("Lead").has_field(f)]
        by_number = {}
        start = 0
        while True:
            rows = frappe.get_all("Lead", filters={"company": company}, fields=["name", *fields],
                                  order_by="name", start=start, page_length=500)
            for row in rows:
                for number in {phone_suffix(row.get(f)) for f in fields} - {""}:
                    by_number.setdefault(number, set()).add(row.name)
            if len(rows) < 500:
                break
            start += len(rows)
        index[company] = by_number
    matches = index[company].get(suffix)
    if matches:
        return next(iter(matches)) if len(matches) == 1 else None
    lead = frappe.get_doc(dict(doctype="Lead", first_name=str(phone), company=company,
                               mobile_no=str(phone))).insert(ignore_permissions=True)
    index[company][suffix] = {lead.name}
    return lead.name


def scoped_key(account, kind, external):
    return hashlib.sha256(f"{account.name}/{account.workspace_id}/{kind}/{external}".encode()).hexdigest()


def upsert(doctype, key, values):
    values = {k:v for k,v in values.items() if v is not None}
    if frappe.db.exists(doctype, key):
        frappe.db.set_value(doctype, key, values)
    else:
        frappe.get_doc(dict(doctype=doctype, **values)).insert(ignore_permissions=True, set_name=key)
    return key


def campaign(account, external, family, title=None):
    if external is None or external == "":
        return None
    key = scoped_key(account, family + " Campaign", external)
    return upsert("Bevatel Campaign", key, dict(company=account.company, provider_id=str(external),
                  campaign_name=title or (None if frappe.db.exists("Bevatel Campaign", key) else str(external)), service=family))


def sync_contact(account, row):
    key = scoped_key(account, "Contact", row["id"])
    phone = row.get("phone_number") or row.get("phone")
    mapped = frappe.db.get_value("Bevatel Contact", key, "contact")
    contact = frappe.get_doc("Contact", mapped) if mapped else frappe.new_doc("Contact")
    contact.first_name = row.get("full_name") or contact.first_name or phone or str(row["id"])
    if phone and not any(r.phone == phone for r in contact.phone_nos):
        contact.append("phone_nos", dict(phone=phone, is_primary_mobile_no=int(not contact.mobile_no)))
    email = row.get("email")
    if email and not any(r.email_id == email for r in contact.email_ids):
        contact.append("email_ids", dict(email_id=email, is_primary=int(not contact.email_id)))
    contact.save(ignore_permissions=True)
    upsert("Bevatel Contact", key, dict(company=account.company, provider_id=str(row["id"]),
           contact=contact.name, phone=phone, display_name=contact.first_name))


def project(activity, account=None, row=None, lead_index=None):
    doc = frappe.get_doc("Bevatel Activity", activity)
    target = "Bevatel " + doc.kind
    fields = ("company", "provider_id", "provider_time", "activity_date", "status", "agent", "phone", "lead",
              "opportunity", "talk_time", "sender_name", "sender_type", "message_text", "conversation", "channel")
    values = {f:doc.get(f) for f in fields if frappe.get_meta(target).has_field(f)}
    if account and doc.kind in ("Call", "Conversation") and not doc.lead:
        lead = resolve_lead(doc.company, doc.phone, lead_index)
        if lead:
            frappe.db.set_value("Bevatel Activity", activity, "lead", lead, update_modified=False)
            values["lead"] = lead
    if account and row:
        identifier = row.get("campaign_id") or row.get("campaignId") or row.get("broadcastId")
        if identifier:
            values["campaign"] = campaign(account, identifier, "Call Center" if doc.kind=="Call" else "Business Chat")
    values["activity"] = activity
    # Older databases may contain orphan messages. Keep them available for reconciliation.
    if values.get("conversation") and not frappe.db.exists("Bevatel Conversation", values["conversation"]):
        values.pop("conversation")
    upsert(target, activity, values)


@frappe.whitelist(methods=["POST"])
def assign_campaign(kind: str, activity: str, campaign_name: str):
    frappe.only_for("System Manager")
    if kind not in ("Message", "Call", "Conversation"):
        frappe.throw(frappe._("Select an activity."))
    doc = frappe.get_doc("Bevatel Activity", activity)
    doc.check_permission("write")
    target = frappe.get_doc("Bevatel Campaign", campaign_name)
    target.check_permission("read")
    family = "Call Center" if kind == "Call" else "Business Chat"
    if doc.kind != kind or target.company != doc.company or target.service != family:
        frappe.throw(frappe._("Select a campaign for this company and service."))
    frappe.db.set_value("Bevatel " + kind, activity, "campaign", target.name)
