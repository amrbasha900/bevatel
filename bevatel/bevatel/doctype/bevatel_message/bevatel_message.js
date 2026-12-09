frappe.ui.form.on("Bevatel Message", {
    refresh(frm) {
        if (!frappe.user_roles.includes("System Manager")) return;
        frm.add_custom_button(__("Assign Campaign"), () => frappe.prompt([{
            fieldname: "campaign", label: __("Campaign"), fieldtype: "Link", options: "Bevatel Campaign", reqd: 1,
            get_query: () => ({filters: {company: frm.doc.company, service: "Business Chat"}})
        }], values => frappe.call({method: "bevatel.crm.assign_campaign", args: {
            kind: "Message", activity: frm.doc.name, campaign_name: values.campaign
        }, callback: () => frm.reload_doc()})));
    }
});
