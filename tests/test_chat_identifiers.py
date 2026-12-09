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

    def test_template_webhook(self):
        from unittest.mock import Mock
        from bevatel import chat_events
        payload = {"workspace_id": "w", "event_type": "message.created", "event_id": "delivery",
                   "data": {"workspace_id": "w", "event": "message.created", "conversation_id": "c",
                            "contact": {"id": "person", "phone": "test-phone"},
                            "channel": {"id": "channel", "name": "Sales"},
                            "content": {"id": "m", "value": "hello\nworld", "message_type": "WhatsappTemplate"},
                            "timestamp": "2026-12-08T09:25:24.188Z", "sender_type": "agent",
                            "action_user": {"username": "Test Agent"}}}
        with patch.object(chat_events, "frappe") as f, patch.object(chat_events, "store_rows") as save:
            f.request.args = {"workspace": "w"}
            f.request.get_json.return_value = payload
            f.get_doc.return_value.get_password.return_value = f.get_request_header.return_value = "fixture"
            for delivery in ("first", "retry"):
                payload["event_id"] = delivery
                self.assertTrue(chat_events.receive()["received"])
                record = save.call_args.args[3][0]
                self.assertEqual((record["id"], record["content"]), ("m", "hello\nworld"))
                self.assertEqual((record["sender_name"], record["sender_type"]), ("Test Agent", "agent"))
                self.assertEqual(record["created_at"], payload["data"]["timestamp"])
                self.assertEqual(save.call_args.kwargs, dict(conversation="c", phone="test-phone", contact_id="person", raw_payload=payload))
