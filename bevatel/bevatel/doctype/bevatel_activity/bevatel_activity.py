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
                           order_by="provider_time asc, name asc", start=max(offset, 0), page_length=50)
