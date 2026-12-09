import gzip
import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import urllib3

from bevatel import audio_files as audio


WAVE = b"RIFF" + b"\x00" * 4 + b"WAVEfmt "


def response(data=WAVE, status=200, **headers):
    return urllib3.response.HTTPResponse(body=io.BytesIO(data), status=status,
                                         headers=headers, preload_content=False)


class RecordingTests(unittest.TestCase):
    def test_download_formats(self):
        for exchange in (response(), response(gzip.compress(WAVE), **{"Content-Encoding": "gzip"}),
                         response(status=206, **{"Content-Range": "bytes 0-15/16"})):
            self.assertEqual(audio.read_audio(exchange, 512), ("wav", WAVE))

    def test_rejected_responses(self):
        for exchange, message in ((response(status=403), "403"), (response(b"<html>"), "HTML"),
                                  (response(status=206), "part"), (response(b""), "empty"),
                                  (response(gzip.compress(WAVE * 100), **{"Content-Encoding": "gzip"}), "limit")):
            with self.assertRaisesRegex(audio.RecordingDownloadError, message):
                audio.read_audio(exchange, 256)

    def test_second_resolved_address(self):
        with patch.object(audio.socket, "getaddrinfo", return_value=[
                (0, 0, 0, "", ("8.8.8.8", 443)), (0, 0, 0, "", ("8.8.4.4", 443))]), \
                patch.object(audio.urllib3, "HTTPSConnectionPool") as pools:
            pools.return_value.urlopen.side_effect = [urllib3.exceptions.ConnectTimeoutError(), response()]
            self.assertEqual(audio.fetch_audio("https://example.test/file", 512), ("wav", WAVE))
            self.assertEqual(pools.call_count, 2)

    def test_timeout_phase(self):
        with patch.object(audio.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("8.8.8.8", 443))]), \
                patch.object(audio.urllib3, "HTTPSConnectionPool") as pools:
            read_timeout = urllib3.exceptions.ReadTimeoutError(None, None, "timeout")
            body = response()
            for where, error in (("Connection to", urllib3.exceptions.ConnectTimeoutError()),
                                 ("response headers", read_timeout), ("response body", None)):
                pools.return_value.urlopen.side_effect = error
                pools.return_value.urlopen.return_value = body
                with patch.object(body, "read", side_effect=read_timeout), self.assertRaisesRegex(
                        audio.RecordingTimeout, where):
                    audio.fetch_audio("https://example.test/file", 512)

    def test_only_worker_retries_timeout(self):
        for retry in (True, False):
            with patch.object(audio, "fetch_audio", side_effect=audio.RecordingTimeout("timeout")) as fetch, \
                    patch.object(audio, "get_max_file_size", return_value=512):
                with self.assertRaises(audio.RecordingTimeout):
                    audio.download_and_attach("key", "https://example.test/file", retry)
                self.assertEqual(fetch.call_count, 2 if retry else 1)

    def test_archive_saves_private_file_once(self):
        doc = SimpleNamespace(kind="Call", recording_url="https://example.test/file", recording_file=None)
        with patch.object(audio, "frappe") as framework, patch.object(audio, "fetch_audio", return_value=("wav", WAVE)), \
                patch.object(audio, "get_max_file_size", return_value=512), patch.object(audio, "save_file") as save:
            framework.db.get_value.return_value = doc
            save.return_value.file_url = "/private/files/call.wav"
            self.assertEqual(audio.archive("key"), save.return_value.file_url)
            save.assert_called_once_with("call-key.wav", WAVE, "Bevatel Activity", "key",
                                         is_private=1, df="recording_file")
            doc.recording_file = save.return_value.file_url
            self.assertEqual(audio.archive("key"), doc.recording_file)
            self.assertEqual(save.call_count, 1)

    def test_browser_upload(self):
        with patch.object(audio, "frappe") as framework, patch.object(audio, "get_max_file_size", return_value=512), \
                patch.object(audio, "attach_recording", return_value="/private/files/test.wav") as attach:
            doc = framework.get_doc.return_value
            doc.kind, doc.recording_url, doc.recording_file = "Call", "https://example.test/audio", None
            upload = framework.request.files.get.return_value
            upload.stream = io.BytesIO(WAVE)
            self.assertEqual(audio.upload_recording("call"), "/private/files/test.wav")
            framework.only_for.assert_called_once_with("System Manager")
            doc.check_permission.assert_called_once_with("write")
            attach.assert_called_once_with("call", doc.recording_url, "wav", WAVE)
            doc.recording_file = "/private/files/test.wav"
            self.assertEqual(audio.upload_recording("call"), doc.recording_file)
            self.assertEqual(attach.call_count, 1)

    def test_browser_upload_rejects_invalid_files(self):
        with patch.object(audio, "frappe") as framework, patch.object(audio, "get_max_file_size", return_value=512), \
                patch.object(audio, "attach_recording") as attach:
            doc = framework.get_doc.return_value
            doc.kind, doc.recording_url, doc.recording_file = "Call", "https://example.test/audio", None
            framework.throw.side_effect = ValueError
            for data in (b"<html>", WAVE * 40):
                framework.request.files.get.return_value.stream = io.BytesIO(data)
                with self.assertRaises(ValueError):
                    audio.upload_recording("call")
            attach.assert_not_called()
