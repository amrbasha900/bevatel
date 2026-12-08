import frappe
from frappe.model.document import Document


class BevatelActivity(Document):
    def validate(self):
        if self.opportunity:
            opportunity = frappe.get_doc("Opportunity", self.opportunity)
            opportunity.check_permission("read")
            if opportunity.company != self.company:
                frappe.throw(frappe._("Select an opportunity for the same company."))
        if self.lead:
            lead = frappe.get_doc("Lead", self.lead)
            lead.check_permission("read")
            if lead.company != self.company:
                frappe.throw(frappe._("Select a lead for the same company."))

    def on_update(self):
        if not self.is_new() and frappe.db.exists("Bevatel " + self.kind, self.name):
            frappe.db.set_value("Bevatel " + self.kind, self.name,
                                {"lead":self.lead, "opportunity":self.opportunity})


@frappe.whitelist()
def messages(activity: str, offset: int = 0):
    doc = frappe.get_doc("Bevatel Activity", activity)
    doc.check_permission("read")
    if doc.kind != "Conversation":
        frappe.throw(frappe._("Select a conversation."))
    fields = ["name", "provider_time", "sender_type", "sender_name", "status"]
    if "message_text" in frappe.get_meta(doc.doctype).get_permitted_fieldnames():
        fields.append("message_text")
    return frappe.get_list(doc.doctype, fields=fields,
                           filters={"company": doc.company, "kind": "Message", "conversation": doc.name},
                           or_filters=[["sender_type", "not in", ["sessionDate", "log"]],
                                       ["sender_type", "is", "not set"]],
                           order_by="provider_time asc, name asc", start=max(offset, 0), page_length=50)


@frappe.whitelist(methods=["POST"])
def refresh_messages(activity: str, page: int = 1):
    import hashlib
    from frappe.utils import today
    from bevatel.sync import has_next, request, rows_from_response, store_rows, save_history_page

    frappe.only_for("System Manager")
    doc = frappe.get_doc("Bevatel Activity", activity)
    doc.check_permission("write")
    if doc.kind != "Conversation" or page < 1:
        frappe.throw(frappe._("Select a conversation."))
    account = frappe.get_doc("Bevatel Account", {"company": doc.company, "enabled": 1})
    account.check_permission("write")
    identity = f"{account.name}/{account.workspace_id}/Conversation/{doc.provider_id}"
    if hashlib.sha256(identity.encode()).hexdigest() != activity:
        frappe.throw(frappe._("The conversation belongs to another connection."))
    body = request(account, "POST", "/messages/by-conversation", json={
        "conversationId": doc.provider_id, "page": page, "limit": 50})
    rows = rows_from_response(body, "Message")
    store_rows(account, "Message", today(), rows, conversation=doc.provider_id, phone=doc.phone,
               contact_id=doc.contact_id)
    save_history_page(account, doc.provider_id, page, body)
    return {"count": len(rows), "more": has_next(body, page, rows)}
