frappe.ui.form.on("Bevatel Activity", {
    refresh(frm) {
        if (frm.doc.kind !== "Call" || !frm.doc.recording_url) return;
        let url;
        try { url = new URL(frm.doc.recording_url); } catch { return; }
        if (url.protocol !== "https:" || url.username || url.password) return;
        frm.add_custom_button(__("Listen to Recording"), () => {
            const dialog = new frappe.ui.Dialog({
                title: __("Call Recording"),
                fields: [{fieldtype: "HTML", fieldname: "player"}]
            });
            const player = document.createElement("audio");
            player.controls = true;
            player.preload = "none";
            player.src = url.href;
            dialog.fields_dict.player.$wrapper.empty().append(player);
            dialog.onhide = () => player.pause();
            dialog.show();
        });
    }
});
