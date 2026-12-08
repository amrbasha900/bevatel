from unittest import TestCase
from unittest.mock import patch

from bevatel.chat_events import event_records, parse_chat_event


class ChatIdentifiers(TestCase):
    def test_conversation_references(self):
        for ref in ({"conversation": {"id": 2}}, {"conversation": {"_id": "2"}},
                    {"conversation_id": 2}, {"conversationId": "2"}, {"conversation": "2"}):
            chat, msg = event_records("message_created", {"id": "1", **ref})
            self.assertEqual((chat["id"], msg["id"]), ("2", "1"))

    def test_nested_message(self):
        event, body = parse_chat_event({"event_type": "MessageCreated", "id": "delivery",
                                        "data": {"message": {"_id": "1", "conversationId": "2"}}})
        chat, msg = event_records(event, body)
        self.assertEqual((chat["id"], msg["id"]), ("2", "1"))

    def test_conversation_event(self):
        chat, _ = event_records("conversation_updated", {"conversation": {"_id": "abc"}})
        self.assertEqual(chat["id"], "abc")

    def test_wrong_or_missing_parent(self):
        with patch("bevatel.chat_events.frappe.throw", side_effect=ValueError):
            for body in ({"id": "message-only"}, {"id": "msg", "conversation": {"id": 2}, "conversationId": 3}):
                with self.assertRaises(ValueError):
                    event_records("message_created", body)
