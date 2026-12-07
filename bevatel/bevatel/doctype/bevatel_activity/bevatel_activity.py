import frappe
from frappe.model.document import Document


class BevatelActivity(Document):
    def validate(self):
        if self.opportunity:
            opportunity = frappe.get_doc("Opportunity", self.opportunity)
            opportunity.check_permission("read")
            if opportunity.company != self.company:
                frappe.throw(frappe._("Select an opportunity for the same company."))
