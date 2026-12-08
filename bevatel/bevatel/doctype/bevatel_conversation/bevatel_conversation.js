frappe.ui.form.on("Bevatel Conversation", {
    async refresh(frm) {
        const source = await frappe.db.get_doc("Bevatel Activity", frm.doc.activity);
        await frappe.require("/assets/bevatel/js/activity_actions.js");
        bevatel.render_conversation(frm);
        bevatel.activity_actions(frm, source);
        if (!frappe.user_roles.includes("System Manager")) return;
        frm.add_custom_button(__("Assign Campaign"), () => frappe.prompt([{
            fieldname: "campaign", label: __("Campaign"), fieldtype: "Link", options: "Bevatel Campaign", reqd: 1,
            get_query: () => ({filters: {company: frm.doc.company, service: "Business Chat"}})
        }], values => frappe.call({method: "bevatel.crm.assign_campaign", args: {
            kind: "Conversation", activity: frm.doc.name, campaign_name: values.campaign
        }, callback: () => frm.reload_doc()})));
    }
});
