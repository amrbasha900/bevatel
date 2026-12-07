frappe.provide("bevatel");
bevatel.activity_actions = function (frm, source) {
        if (source.kind === "Conversation") {
            if (frappe.user_roles.includes("System Manager")) {
                frm.add_custom_button(__("Fetch Conversation Messages"), async () => {
                    let page = 1;
                    let more;
                    do {
                        const {message} = await frappe.call({
                            method: "bevatel.bevatel.doctype.bevatel_activity.bevatel_activity.refresh_messages",
                            args: {activity: frm.doc.name, page}, freeze: true
                        });
                        more = message.more && message.count > 0;
                        page++;
                    } while (more);
                    show_messages(frm);
                });
            }
            frm.add_custom_button(__("Conversation Messages"), () => show_messages(frm));
        }
        if (source.kind === "Call" && !source.recording_url && !source.recording_file) {
            frm.dashboard.set_headline_alert(__("No recording link received for this call."));
        }
        if (source.kind !== "Call" || !(source.recording_file || source.recording_url)) return;
        if (!source.recording_file && frappe.user_roles.includes("System Manager")) {
            frm.add_custom_button(__("Save Recording Attachment"), () => frappe.call({
                method: "bevatel.audio_files.retry", args: {activity: frm.doc.name},
                callback: () => frappe.show_alert(__("Recording download queued"))
            }));
        }
        let url;
        try { url = new URL(source.recording_file || source.recording_url, window.location.origin); } catch { return; }
        if ((url.origin !== location.origin && url.protocol !== "https:") || url.username || url.password) return;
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
};

function show_messages(frm) {
    const dialog = new frappe.ui.Dialog({
        title: __("Conversation Messages"),
        fields: [{fieldtype: "HTML", fieldname: "history"}]
    });
    const history = dialog.fields_dict.history.$wrapper;
    let offset = 0;
    async function load() {
        const {message: rows} = await frappe.call({
            method: "bevatel.bevatel.doctype.bevatel_activity.bevatel_activity.messages",
            args: {activity: frm.doc.name, offset}
        });
        for (const row of rows) {
            const section = $("<div>").addClass("py-2 border-bottom").appendTo(history);
            $("<a>").attr("href", frappe.utils.get_form_link("Bevatel Message", row.name))
                .text([row.provider_time, row.sender_name, row.sender_type, row.status].filter(Boolean).join(" · ") || __("Message"))
                .appendTo(section);
            if (row.message_text) $("<div>").css("white-space", "pre-wrap").text(row.message_text).appendTo(section);
        }
        offset += rows.length;
        if (!offset) history.text(__("No messages imported yet."));
        if (rows.length === 50) $("<button>").addClass("btn btn-default").text(__("More"))
            .one("click", function () { $(this).remove(); load(); }).appendTo(history);
    }
    dialog.show();
    load();
}
