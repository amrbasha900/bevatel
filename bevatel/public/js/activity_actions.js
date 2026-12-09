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
                method: "bevatel.audio_files.save_recording", args: {activity: source.name},
                freeze: true, freeze_message: __("Saving recording on the server…"),
                callback: () => {
                    frappe.show_alert(__("Recording saved as a private attachment"));
                    frm.reload_doc();
                }
            }));
        }
        if (source.recording_file && source.recording_file.startsWith("/private/files/")) {
            frm.add_custom_button(__("Download Saved Recording"), () => {
                const link = document.createElement("a");
                link.href = source.recording_file;
                link.download = "";
                link.click();
            });
        }
        let url;
        try { url = new URL(source.recording_file || source.recording_url, window.location.origin); } catch { return; }
        if ((url.origin !== location.origin && url.protocol !== "https:") || url.username || url.password) return;
        if (!source.recording_file && frappe.user_roles.includes("System Manager")) {
            frm.add_custom_button(__("Save Recording via Browser"), () => browser_recording(frm, source, url));
        }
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

async function browser_recording(frm, source, url) {
    let file;
    frappe.dom.freeze(__("Downloading recording in your browser…"));
    try {
        const response = await fetch(url.href, {credentials: "omit", referrerPolicy: "no-referrer"});
        if (response.status !== 200) throw new Error("download");
        file = await response.blob();
        if (!file.size || file.type.includes("text/html")) throw new Error("audio");
    } catch {
        file = null;
    } finally {
        frappe.dom.unfreeze();
    }
    if (file) return upload_browser_recording(frm, source.name, file);

    const dialog = new frappe.ui.Dialog({
        title: __("Save Recording via Browser"),
        fields: [{fieldtype: "HTML", fieldname: "picker"}]
    });
    const wrapper = dialog.fields_dict.picker.$wrapper;
    $("<p>").text(__("Open the recording, save the audio on your device, then select that file for this call."))
        .appendTo(wrapper);
    $("<a>").attr({href: url.href, target: "_blank", rel: "noopener noreferrer"})
        .text(__("Open recording")).appendTo(wrapper);
    $("<input>").attr({type: "file", accept: "audio/*,.wav,.mp3,.m4a,.ogg,.flac",
        "aria-label": __("Select an audio file.")}).addClass("form-control mt-3").appendTo(wrapper)
        .on("change", async function () {
            const selected = this.files[0];
            if (selected && await upload_browser_recording(frm, source.name, selected)) dialog.hide();
            this.value = "";
        });
    dialog.show();
}

async function upload_browser_recording(frm, activity, file) {
    const data = new FormData();
    data.append("activity", activity);
    data.append("file", file, "recording");
    frappe.dom.freeze(__("Saving recording on the server…"));
    try {
        const response = await fetch("/api/method/bevatel.audio_files.upload_recording", {
            method: "POST", headers: {"X-Frappe-CSRF-Token": frappe.csrf_token}, body: data
        });
        if (response.status === 413) throw new Error(__("Recording exceeds the site file size limit."));
        const body = await response.json();
        if (!response.ok || !body.message) {
            const messages = JSON.parse(body._server_messages || "[]");
            throw new Error(messages.length ? JSON.parse(messages[0]).message : __("Recording upload failed."));
        }
        frappe.show_alert(__("Recording saved as a private attachment"));
        await frm.reload_doc();
        return true;
    } catch (error) {
        frappe.msgprint(frappe.utils.escape_html(error.message || __("Recording upload failed.")));
        return false;
    } finally {
        frappe.dom.unfreeze();
    }
}

function show_messages(frm) {
    const dialog = new frappe.ui.Dialog({
        title: __("Conversation Messages"),
        fields: [{fieldtype: "HTML", fieldname: "history"}]
    });
    const history = dialog.fields_dict.history.$wrapper;
    dialog.show();
    render_messages(frm, history);
}

async function render_messages(frm, history, inline = false) {
    const thread = $("<div>").appendTo(history.empty());
    let offset = 0;
    async function load() {
        const {message: rows} = await frappe.call({
            method: "bevatel.bevatel.doctype.bevatel_activity.bevatel_activity.messages",
            args: {activity: frm.doc.activity || frm.doc.name, offset}
        });
        if (!thread[0].isConnected) return;
        for (const row of rows) {
            const incoming = row.sender_type === "contact";
            const bubble = $("<div>").addClass("rounded p-2 mb-2")
                .css({maxWidth: "85%", width: "fit-content", background: incoming ? "var(--subtle-fg)" : "var(--control-bg)",
                    marginInlineStart: incoming ? 0 : "auto"}).appendTo(thread);
            $("<a>").addClass("small text-muted").attr("href", frappe.utils.get_form_link("Bevatel Message", row.name))
                .text([row.sender_name || row.sender_type, row.provider_time, row.status].filter(Boolean).join(" · "))
                .appendTo(bubble);
            if (row.message_text) $("<div>").attr("dir", "auto").css("white-space", "pre-wrap")
                .text(row.message_text).appendTo(bubble);
        }
        offset += rows.length;
        if (!offset) thread.text(__("No messages imported yet."));
        if (rows.length === 50 && inline) return load();
        if (rows.length === 50) $("<button>").addClass("btn btn-default").text(__("More"))
            .one("click", function () { $(this).remove(); load(); }).appendTo(thread);
    }
    await load();
}

bevatel.render_conversation = function (frm) {
    const history = frm.fields_dict.messages_html.$wrapper;
    render_messages(frm, history, true);
    if (bevatel.chat_update) frappe.realtime.off("doc_update", bevatel.chat_update);
    bevatel.chat_update = (event) => {
        if (cur_frm === frm && event.doctype === frm.doctype && event.name === frm.doc.name
            && frappe.get_route()[2] === frm.doc.name) {
            clearTimeout(frm.bevatel_render_timer);
            frm.bevatel_render_timer = setTimeout(() => render_messages(frm, history, true), 200);
        }
    };
    frappe.realtime.on("doc_update", bevatel.chat_update);
};
