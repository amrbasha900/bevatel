import hashlib
import json
from urllib.parse import quote
import unicodedata

import frappe


def phone_suffix(value):
    digits = "".join(str(unicodedata.decimal(c)) for c in str(value or "") if c.isdecimal())
    return digits[-9:] if len(digits) >= 9 else ""


def resolve_lead(company, phone, index=None, create=True, source=None, profile=None):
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
    if not create:
        return None
    profile = profile or {}
    lead = frappe.get_doc(dict(doctype="Lead", first_name=profile.get("full_name") or str(phone),
                               company=company, mobile_no=str(phone), source=source,
                               email_id=profile.get("email"), company_name=profile.get("company_name")
                               )).insert(ignore_permissions=True)
    index[company][suffix] = {lead.name}
    return lead.name


def lock_account(account):
    """Serialize Bevatel writers on the account row and read data committed by the previous holder.

    MariaDB REPEATABLE READ pins a snapshot at the first plain read of a transaction. If that read
    happened before we waited for the lock, later reads return stale rows and Document.save() fails
    with TimestampMismatchError (or inserts duplicates). When nothing was written or queued yet,
    restart the transaction so the snapshot starts after the lock.
    """
    if not frappe.db.transaction_writes and not frappe.db.after_commit._functions:
        frappe.db.rollback()
    frappe.db.get_value("Bevatel Account", account, "name", for_update=True)


def scoped_key(account, kind, external):
    return hashlib.sha256(f"{account.name}/{account.workspace_id}/{kind}/{external}".encode()).hexdigest()


def upsert(doctype, key, values):
    values = {k:v for k,v in values.items() if v is not None}
    if frappe.db.get_value(doctype, key, "name", for_update=True):
        frappe.db.set_value(doctype, key, values)
    else:
        frappe.get_doc(dict(doctype=doctype, **values)).insert(ignore_permissions=True, set_name=key)
    return key


def campaign(account, external, family, title=None, raw=None):
    if external is None or external == "":
        return None
    key = scoped_key(account, family + " Campaign", external)
    return upsert("Bevatel Campaign", key, dict(company=account.company, provider_id=str(external),
                  provider_json=json.dumps(raw, ensure_ascii=False) if raw else None,
                  campaign_name=title or (None if frappe.db.exists("Bevatel Campaign", key) else str(external)), service=family))


def sync_contact(account, row, lead=None):
    key = scoped_key(account, "Contact", row["id"])
    phone = row.get("phone_number") or row.get("phone")
    mapped = frappe.db.get_value("Bevatel Contact", key, "contact", for_update=True)
    if not mapped and lead:
        linked = frappe.get_all("Dynamic Link", filters={"parenttype": "Contact", "link_doctype": "Lead",
                                "link_name": lead}, pluck="parent", limit_page_length=2)
        if len(linked) == 1:
            mapped = linked[0]
    if mapped and not frappe.db.exists("Contact", mapped):
        mapped = None
    # Locking read: always the latest committed version, so save() cannot hit a timestamp mismatch.
    contact = frappe.get_doc("Contact", mapped, for_update=True) if mapped else frappe.new_doc("Contact")
    contact.first_name = row.get("full_name") or contact.first_name or phone or str(row["id"])
    if phone and not any(r.phone == phone for r in contact.phone_nos):
        contact.append("phone_nos", dict(phone=phone, is_primary_mobile_no=int(not contact.mobile_no)))
    email = row.get("email")
    if email and not any(r.email_id == email for r in contact.email_ids):
        contact.append("email_ids", dict(email_id=email, is_primary=int(not contact.email_id)))
    if lead and not any(link.link_doctype == "Lead" and link.link_name == lead for link in contact.links):
        contact.append("links", {"link_doctype": "Lead", "link_name": lead})
    if row.get("company_name"):
        contact.company_name = row["company_name"]
    contact.save(ignore_permissions=True)
    upsert("Bevatel Contact", key, dict(company=account.company, provider_id=str(row["id"]),
           contact=contact.name, phone=phone, display_name=contact.first_name,
           provider_json=json.dumps(row, ensure_ascii=False)))
    return contact.name


def project(activity, account=None, row=None, lead_index=None):
    doc = frappe.get_doc("Bevatel Activity", activity)
    target = "Bevatel " + doc.kind
    fields = ("company", "provider_id", "provider_time", "activity_date", "status", "agent", "phone", "lead",
              "opportunity", "talk_time", "sender_name", "sender_type", "message_text", "conversation", "channel", "provider_json")
    values = {f:doc.get(f) for f in fields if frappe.get_meta(target).has_field(f)}
    if account and doc.kind in ("Call", "Conversation"):
        incoming = (row or {}).get("contact")
        profile = dict(incoming) if isinstance(incoming, dict) else {}
        cid = doc.contact_id or profile.get("id")
        if not cid and phone_suffix(doc.phone):
            # Local-format call numbers can still match a previously imported directory contact.
            matches = frappe.get_all("Bevatel Contact", filters={"company": doc.company,
                "phone": ["like", "%" + phone_suffix(doc.phone)], "provider_id": ["not like", "phone-%"]},
                fields=["name", "provider_id"], limit_page_length=2)
            if len(matches) == 1 and matches[0].name == scoped_key(account, "Contact", matches[0].provider_id):
                cid = matches[0].provider_id
        cached = None
        if cid:
            cached = frappe.db.get_value("Bevatel Contact", scoped_key(account, "Contact", cid), "provider_json")
        if cached:
            profile = {**json.loads(cached), **{k:v for k,v in profile.items() if v}}
        phone = profile.get("phone_number") or profile.get("phone") or doc.phone
        profile["full_name"] = profile.get("full_name") or profile.get("name") or (row or {}).get("contact_name")
        if phone:
            profile["phone_number"] = phone
            values["phone"] = phone
        if (cid and cid != doc.contact_id) or (phone and phone != doc.phone):
            frappe.db.set_value("Bevatel Activity", activity, {"contact_id": cid, "phone": phone},
                                update_modified=False)
        source = "Bevatel call" if doc.kind == "Call" else "Bevatel conversion"
        setting = "create_leads_calls" if doc.kind == "Call" else "create_leads_chat"
        lead = doc.lead or resolve_lead(doc.company, phone, lead_index, account.get(setting), source, profile)
        if lead:
            values["lead"] = lead
            frappe.db.set_value("Bevatel Activity", activity, "lead", lead, update_modified=False)
            apply_lead_profile(lead, phone, profile)
        if cid or (lead and phone):
            profile["id"] = cid or "phone-" + phone_suffix(phone)
            values["contact"] = sync_contact(account, profile, lead)
        if (not cached or not json.loads(cached).get("full_name")) and (cid or phone_suffix(phone)):
            frappe.enqueue(enrich_contact, queue="short", enqueue_after_commit=True,
                           account_name=account.name, activity=activity)
    if account and row:
        identifier = row.get("campaign_id") or row.get("campaignId") or row.get("broadcastId")
        if identifier:
            values["campaign"] = campaign(account, identifier, "Call Center" if doc.kind=="Call" else "Business Chat")
    values["activity"] = activity
    # Older databases may contain orphan messages. Keep them available for reconciliation.
    if values.get("conversation") and not frappe.db.exists("Bevatel Conversation", values["conversation"]):
        values.pop("conversation")
    upsert(target, activity, values)


def apply_lead_profile(lead, phone, profile):
    doc = frappe.get_doc("Lead", lead, for_update=True)
    changed = False
    for field, key in (("first_name", "full_name"), ("email_id", "email"), ("company_name", "company_name")):
        if profile.get(key) and (not doc.get(field) or (field == "first_name" and phone_suffix(doc.first_name)
                                                       and phone_suffix(doc.first_name) == phone_suffix(phone))):
            changed = True
            doc.set(field, profile[key])
    if changed:
        doc.save(ignore_permissions=True)


def enrich_contact(account_name, activity):
    from bevatel.sync import request
    account = frappe.get_doc("Bevatel Account", account_name)
    doc = frappe.get_doc("Bevatel Activity", activity)
    if not account.enabled or scoped_key(account, doc.kind, doc.provider_id) != activity:
        return
    digits = "".join(c for c in str(doc.phone or "") if c.isdecimal())
    identifiers = [doc.contact_id]
    if digits.startswith("00"):
        digits = digits[2:]
    if digits and not digits.startswith("0"):
        identifiers.append("+" + digits)
    for identifier in filter(None, identifiers):
        body = request(account, "GET", "/contacts/" + quote(str(identifier), safe=""), allow_not_found=True)
        if body:
            break
    else:
        return
    profile = body["data"]
    # Nothing was written yet: take the lock on a fresh snapshot and re-read what we use.
    lock_account(account.name)
    account = frappe.get_doc("Bevatel Account", account_name)
    doc = frappe.get_doc("Bevatel Activity", activity)
    if not account.enabled:
        return
    phone = profile.get("phone_number") or doc.phone
    lead = frappe.db.get_value("Bevatel Activity", activity, "lead")
    if not lead:
        call = doc.kind == "Call"
        lead = resolve_lead(doc.company, phone, create=account.get("create_leads_calls" if call else "create_leads_chat"),
                            source="Bevatel call" if call else "Bevatel conversion", profile=profile)
    if lead:
        apply_lead_profile(lead, phone, profile)
    contact = sync_contact(account, profile, lead)
    values = {"contact_id": profile["id"], "phone": phone, "lead": lead}
    frappe.db.set_value("Bevatel Activity", activity, values)
    frappe.db.set_value("Bevatel " + doc.kind, activity, {"contact": contact, "lead": lead, "phone": phone})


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
