"""Archive provider audio under the permissions of its Bevatel Activity."""
import gzip
import ipaddress
import re
import ssl
import socket
from urllib.parse import urljoin, urlsplit

import frappe
import urllib3
from frappe.utils.file_manager import get_max_file_size, save_file

from bevatel.recordings import recording_url


class RecordingDownloadError(ValueError):
    """A diagnostic that is safe to display without the signed URL."""


class RecordingTimeout(RecordingDownloadError):
    pass


def read_audio(response, limit):
    if response.status not in (200, 206):
        raise RecordingDownloadError(f"Bevatel returned HTTP {response.status} for the recording.")
    expected = None
    if response.status == 206:
        match = re.fullmatch(r"bytes 0-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
        if not match or int(match[1]) + 1 != int(match[2]):
            raise RecordingDownloadError("Bevatel returned only part of the recording (HTTP 206).")
        expected = int(match[2])
    encoding = response.headers.get("Content-Encoding", "identity").lower()
    if encoding in ("", "identity"):
        length = response.headers.get("Content-Length", "")
        if length.isdecimal():
            expected = int(length) if expected is None else expected
        if expected is not None and expected > limit:
            raise RecordingDownloadError(f"Recording exceeds the site's {limit:,}-byte file limit.")
        content = response.read(limit + 1, decode_content=False)
    elif encoding == "gzip" and response.status == 200:
        response.decode_content = False
        with gzip.GzipFile(fileobj=response) as stream:
            content = stream.read(limit + 1)
    else:
        raise RecordingDownloadError("Unsupported HTTP content encoding on the recording.")
    if len(content) > limit:
        raise RecordingDownloadError(f"Recording exceeds the site's {limit:,}-byte file limit.")
    if expected is not None and len(content) != expected:
        raise RecordingDownloadError("The recording download was incomplete.")
    if not content:
        raise RecordingDownloadError("Bevatel returned an empty recording.")
    return audio_format(content), content


def fetch_audio(url, limit, connect_timeout=10, read_timeout=45):
    for _ in range(4):
        if not recording_url(url):
            raise RecordingDownloadError("Invalid recording address.")
        target = urlsplit(url)
        if target.port not in (None, 443):
            raise RecordingDownloadError("Unsupported recording port.")
        try:
            addresses = socket.getaddrinfo(target.hostname, 443, type=socket.SOCK_STREAM)
        except socket.gaierror:
            raise RecordingDownloadError("DNS could not resolve the recording host.") from None
        ips = list(dict.fromkeys(ipaddress.ip_address(entry[4][0]) for entry in addresses))
        if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
            raise RecordingDownloadError("Recording host did not resolve to public addresses.")
        path = target.path or "/"
        if target.query:
            path += "?" + target.query
        failure = "Could not connect to the recording host."
        failure_type = RecordingDownloadError
        for ip in ips:
            failure_type = RecordingDownloadError
            phase = "waiting for response headers"
            pool = urllib3.HTTPSConnectionPool(str(ip), port=443, server_hostname=target.hostname,
                                               assert_hostname=target.hostname, cert_reqs="CERT_REQUIRED")
            try:
                response = pool.urlopen("GET", path, headers={"Host": target.hostname,
                    "Accept": "audio/*, application/octet-stream, */*", "Accept-Encoding": "identity"},
                    timeout=urllib3.Timeout(connect=connect_timeout, read=read_timeout), preload_content=False, retries=False, redirect=False)
                try:
                    if response.status in (301, 302, 303, 307, 308) and response.headers.get("Location"):
                        url = urljoin(url, response.headers["Location"])
                        break
                    phase = "reading the response body"
                    return read_audio(response, limit)
                finally:
                    response.close()
            except (urllib3.exceptions.SSLError, ssl.SSLError):
                failure = "TLS verification or handshake failed for the recording host."
            except urllib3.exceptions.NewConnectionError:
                failure = f"Could not establish a connection to {target.hostname}:443 (IPv{ip.version})."
            except urllib3.exceptions.ConnectTimeoutError:
                failure_type = RecordingTimeout
                failure = f"Connection to {target.hostname}:443 timed out after {connect_timeout}s (IPv{ip.version})."
            except (urllib3.exceptions.ReadTimeoutError, socket.timeout):
                failure_type = RecordingTimeout
                failure = f"Timeout {phase} from {target.hostname} ({read_timeout}s, IPv{ip.version})."
            except (gzip.BadGzipFile, EOFError):
                raise RecordingDownloadError("Bevatel returned an invalid compressed recording.") from None
            except (urllib3.exceptions.HTTPError, OSError):
                failure = "The connection to the recording host failed or was interrupted."
            finally:
                pool.close()
        else:
            raise failure_type(failure)
    raise RecordingDownloadError("Too many recording redirects.")


def audio_format(content):
    if content.startswith((b"RIFF", b"RF64", b"RIFX")) and content[8:12] == b"WAVE":
        return "wav"
    if content.startswith(b"ID3") or (len(content) > 1 and content[0] == 255 and content[1] & 224 == 224):
        return "mp3"
    if content.startswith(b"OggS"):
        return "ogg"
    if content[4:8] == b"ftyp":
        return "m4a"
    if content.startswith(b"fLaC"):
        return "flac"
    if content.lstrip().lower().startswith((b"<!doctype html", b"<html")):
        raise RecordingDownloadError("Bevatel returned an HTML page instead of audio.")
    raise RecordingDownloadError("The downloaded file has an unrecognized audio format.")


def queue_recording(name):
    frappe.enqueue("bevatel.audio_files.archive", queue="long", name_of_activity=name,
                   job_id="bevatel-audio-" + name, deduplicate=True, enqueue_after_commit=True)


def archive(name_of_activity, retry_timeout=True):
    doc = frappe.db.get_value("Bevatel Activity", name_of_activity,
                              ["recording_url", "recording_file", "kind"], as_dict=True)
    if not doc or doc.kind != "Call" or not doc.recording_url or doc.recording_file:
        return doc.recording_file if doc else None
    # Keep signed URLs and audio bytes out of Frappe's traceback-with-variables.
    try:
        return download_and_attach(name_of_activity, doc.recording_url, retry_timeout)
    except RecordingDownloadError as exc:
        reason = str(exc)
    except Exception as exc:
        reason = f"Recording archive failed ({type(exc).__name__})."
    del doc
    raise RecordingDownloadError(reason) from None


def download_and_attach(activity, url, retry_timeout=True):
    limit = get_max_file_size()
    try:
        ext, content = fetch_audio(url, limit)
    except RecordingTimeout:
        if not retry_timeout:
            raise
        ext, content = fetch_audio(url, limit, connect_timeout=20, read_timeout=90)
    return attach_recording(activity, url, ext, content)


def attach_recording(activity, url, ext, content):
    current = frappe.db.get_value("Bevatel Activity", activity, ["recording_file", "recording_url"],
                                  as_dict=True, for_update=True)
    if not current or current.recording_url != url:
        return None
    if current.recording_file:
        return current.recording_file
    file = save_file(f"call-{activity}.{ext}", content, "Bevatel Activity",
                     activity, is_private=1, df="recording_file")
    frappe.db.set_value("Bevatel Activity", activity, "recording_file", file.file_url)
    return file.file_url


@frappe.whitelist(methods=["POST"])
def upload_recording(activity: str):
    frappe.only_for("System Manager")
    doc = frappe.get_doc("Bevatel Activity", activity)
    doc.check_permission("write")
    if doc.kind != "Call" or not doc.recording_url:
        frappe.throw(frappe._("Select a call with a recording link."))
    if doc.recording_file:
        return doc.recording_file
    upload = frappe.request.files.get("file")
    if upload is None:
        frappe.throw(frappe._("Select an audio file."))
    limit = get_max_file_size()
    content = upload.stream.read(limit + 1)
    if len(content) > limit:
        frappe.throw(frappe._("Recording exceeds the site file size limit."))
    try:
        ext = audio_format(content)
    except RecordingDownloadError:
        frappe.throw(frappe._("Select a supported audio recording."))
    result = attach_recording(activity, doc.recording_url, ext, content)
    if not result:
        frappe.throw(frappe._("The recording link changed or is unavailable. Reload the call and retry."))
    return result


@frappe.whitelist(methods=["POST"])
def save_recording(activity: str):
    frappe.only_for("System Manager")
    frappe.get_doc("Bevatel Activity", activity).check_permission("write")
    try:
        file_url = archive(activity, retry_timeout=False)
    except RecordingDownloadError as exc:
        frappe.throw(str(exc))
    if not file_url:
        frappe.throw(frappe._("The recording link changed or is unavailable. Reload the call and retry."))
    return file_url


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
