import unittest
from datetime import date
from unittest.mock import Mock, patch

from bevatel import tasks
from bevatel.sync import rows_from_response


class HistoryTests(unittest.TestCase):
    def test_history_resume(self):
        doc, state, day = Mock(), {}, date(2026, 12, 7)
        responses = [
            [{"id": "contact", "phone_number": "+123"}],
            {"conversations": [{"id": "chat"}]},
            [{"id": str(i)} for i in range(50)],
            [],
            [],
        ]
        with patch.object(tasks, "save_history_page"), patch("bevatel.crm.sync_contact"), patch.object(tasks, "request") as request, patch.object(tasks, "store_rows") as store:
            request.side_effect = [{"success_code": "OK", "data": data} for data in responses]
            for _ in range(3):
                self.assertFalse(tasks.chat_step(doc, state, day))
            self.assertEqual(state["message_page"], 2)
            self.assertEqual(store.call_args.kwargs["phone"], "+123")
            self.assertFalse(tasks.chat_step(doc, state, day))
            self.assertTrue(tasks.chat_step(doc, state, day))
            self.assertEqual(state, {})

    def test_failed_message_retry(self):
        state = {"page": 2, "contacts": [], "conversations": ["abc"], "message_page": 4}
        with patch.object(tasks, "request", side_effect=RuntimeError("provider unavailable")):
            with self.assertRaises(RuntimeError):
                tasks.chat_step(Mock(), state, date.today())
        self.assertEqual(state["message_page"], 4)
        self.assertEqual(state["conversations"], ["abc"])

    def test_unknown_format_is_not_an_empty_page(self):
        with self.assertRaises(ValueError):
            rows_from_response({"success_code": 200, "data": {"unknown": []}}, "Conversation")
