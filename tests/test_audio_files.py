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
