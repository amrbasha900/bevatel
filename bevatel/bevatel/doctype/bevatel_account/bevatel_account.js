frappe.ui.form.on("Bevatel Account", {
	refresh(frm) {
		if (frm.is_new() || !frm.doc.enabled || !frm.perm[0].write) return;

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
