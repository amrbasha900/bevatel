"""Archive provider audio under the permissions of its Bevatel Activity."""
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import frappe
import urllib3
from frappe.utils.file_manager import get_max_file_size, save_file

from bevatel.recordings import recording_url


def fetch_audio(url, limit):
    for _ in range(4):
        if not recording_url(url):
            raise ValueError("Invalid recording address")
        target = urlsplit(url)
        if target.port not in (None, 443):
            raise ValueError("Unsupported recording port")
        addresses = socket.getaddrinfo(target.hostname, 443, type=socket.SOCK_STREAM)
        ips = [ipaddress.ip_address(entry[4][0]) for entry in addresses]
        if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
            raise ValueError("Invalid recording host")
        # Pin the verified address while validating TLS for the original host.
        pool = urllib3.HTTPSConnectionPool(str(ips[0]), port=443, server_hostname=target.hostname,
                                           assert_hostname=target.hostname, cert_reqs="CERT_REQUIRED")
        try:
            path = target.path or "/"
            if target.query:
                path += "?" + target.query
            response = pool.urlopen("GET", path, headers={"Host": target.hostname},
                                    timeout=urllib3.Timeout(connect=5, read=25),
                                    preload_content=False, retries=False, redirect=False)
            try:
                if response.status in (301, 302, 303, 307, 308) and response.headers.get("Location"):
                    url = urljoin(url, response.headers["Location"])
                    continue
                if response.status != 200:
                    raise ValueError("Recording HTTP error")
                content = response.read(limit + 1, decode_content=False)
                if len(content) > limit:
                    raise ValueError("Recording exceeds site file size limit")
                return audio_format(content), content
            finally:
                response.close()
        finally:
            pool.close()
    raise ValueError("Too many recording redirects")


def audio_format(content):
    if content.startswith(b"RIFF") and content[8:12] == b"WAVE":
        return "wav"
    if content.startswith(b"ID3") or (len(content) > 1 and content[0] == 255 and content[1] & 224 == 224):
        return "mp3"
    if content.startswith(b"OggS"):
        return "ogg"
    if content[4:8] == b"ftyp":
        return "m4a"
    if content.startswith(b"fLaC"):
        return "flac"
    raise ValueError("Unrecognized recording format")


def queue_recording(name):
    frappe.enqueue("bevatel.audio_files.archive", queue="long", name_of_activity=name,
                   job_id="bevatel-audio-" + name, deduplicate=True, enqueue_after_commit=True)


def archive(name_of_activity):
    doc = frappe.db.get_value("Bevatel Activity", name_of_activity,
                              ["recording_url", "recording_file", "kind"], as_dict=True)
    if not doc or doc.kind != "Call" or not doc.recording_url or doc.recording_file:
        return
    try:
        ext, content = fetch_audio(doc.recording_url, get_max_file_size())
    except Exception:
        raise ValueError("Recording download failed. Check link expiry, format and site file size limit.") from None
    current = frappe.db.get_value("Bevatel Activity", name_of_activity, ["recording_file", "recording_url"],
                                  as_dict=True, for_update=True)
    if current and not current.recording_file and current.recording_url == doc.recording_url:
        file = save_file(f"call-{name_of_activity}.{ext}", content, "Bevatel Activity",
                         name_of_activity, is_private=1, df="recording_file")
        frappe.db.set_value("Bevatel Activity", name_of_activity, "recording_file", file.file_url)


@frappe.whitelist(methods=["POST"])
def retry(activity: str):
    frappe.only_for("System Manager")
    frappe.get_doc("Bevatel Activity", activity).check_permission("write")
    queue_recording(activity)


def import_exported_audio(account, directory, dry_run=True):
    """Bench-only import of Bevatel exports named with the exact provider call ID."""
    import hashlib
    from pathlib import Path

    doc = frappe.get_doc("Bevatel Account", account)
    folder = Path(directory).resolve(strict=True)
    if not folder.is_dir():
        raise ValueError("Expected an export directory")
    counts = dict(matched=0, saved=0, existing=0, unmatched=0, invalid=0)
    for path in sorted(folder.iterdir()):
        if path.is_symlink() or not path.is_file():
            continue
        name = hashlib.sha256(f"{doc.name}/{doc.workspace_id}/Call/{path.stem}".encode()).hexdigest()
        row = frappe.db.get_value("Bevatel Activity", {"name": name, "company": doc.company, "kind": "Call"},
                                  ["name", "recording_file"], as_dict=True)
        if not row:
            counts["unmatched"] += 1
            continue
        if row.recording_file:
            counts["existing"] += 1
            continue
        with path.open("rb") as source:
            content = source.read(get_max_file_size() + 1)
        try:
            extension = audio_format(content)
        except ValueError:
            counts["invalid"] += 1
            continue
        if len(content) > get_max_file_size():
            counts["invalid"] += 1
            continue
        counts["matched"] += 1
        if not dry_run:
            current = frappe.db.get_value("Bevatel Activity", name, ["name", "recording_file"],
                                          as_dict=True, for_update=True)
            if current and not current.recording_file:
                file = save_file(f"call-{name}.{extension}", content, "Bevatel Activity", name,
                                 is_private=1, df="recording_file")
                frappe.db.set_value("Bevatel Activity", name, "recording_file", file.file_url)
                frappe.db.commit()
                counts["saved"] += 1
    return counts
