frappe.ui.form.on("Bevatel Activity", {
    async refresh(frm) {
        await frappe.require("/assets/bevatel/js/activity_actions.js");
        bevatel.activity_actions(frm, frm.doc);
    }
});
