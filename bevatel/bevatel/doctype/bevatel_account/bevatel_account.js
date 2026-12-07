frappe.ui.form.on("Bevatel Account", {
	refresh(frm) {
		if (frm.is_new() || !frm.doc.enabled || !frm.perm[0].write) return;

		if (frm.doc.sync_calls || frm.doc.sync_chat) {
			frm.add_custom_button(__("Sync Now"), () => {
				if (frm.is_dirty()) return frappe.msgprint(__("Save this account before syncing."));
				frappe.call({method: "bevatel.tasks.sync_now", args: {account: frm.doc.name},
					callback: () => frappe.show_alert(__("Sync queued"))});
			});
		}
		frm.add_custom_button(__("Import Activity Page"), () => {
			if (frm.is_dirty()) return frappe.msgprint(__("Save this account before importing."));
			frappe.prompt([
				{fieldname: "kind", label: __("Activity Type"), fieldtype: "Select", options: "Call\nConversation", reqd: 1},
				{fieldname: "start", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1},
				{fieldname: "end", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1},
				{fieldname: "page", label: __("Page"), fieldtype: "Int", default: 1, reqd: 1}
			], values => frappe.call({
				method: "bevatel.sync.import_page",
				args: {account: frm.doc.name, ...values},
				freeze: true,
				callback: r => frappe.msgprint(__("Processed {0} rows.", [r.message]))
			}), __("Import Activity Page"));
		});

		frm.add_custom_button(__("Test Connection"), () => {
			if (frm.is_dirty()) {
				frappe.msgprint(__("Save your changes before testing the connection."));
				return;
			}

			frappe.call({
				method: "bevatel.bevatel.doctype.bevatel_account.bevatel_account.test_connection",
				args: { account: frm.doc.name, show_diagnostics: true },
				freeze: true,
				freeze_message: __("Testing the Bevatel connection…"),
				callback: ({ message }) => {
					const reportUnavailable = message?.report_verified === false;
					frappe.msgprint({
						title: __("Test Connection"),
						indicator: reportUnavailable ? "orange" : "green",
						message: reportUnavailable ? message.message : message,
					});
				},
			});
		});
	},
});

frappe.ui.form.on("Bevatel Account", {
    refresh(frm) {
        if (frm.is_new() || !frm.doc.enabled) return;
        for (const directory of ["Contacts", "Agents", "Queues", "Channels", "Campaigns"]) {
            frm.add_custom_button(__(directory), () => frappe.call({
                method: "bevatel.directories.sync_directory", args: {account: frm.doc.name, directory},
                callback: () => frappe.show_alert(__("Sync queued"))
            }), __("Import from Bevatel"));
        }
    }
});
