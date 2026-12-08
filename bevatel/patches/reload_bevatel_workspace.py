import frappe


def execute():
    # Older releases shipped different workspace layouts with the same timestamp.
    frappe.reload_doc("bevatel", "workspace", "bevatel", force=True)
    frappe.clear_cache(doctype="Workspace")
