import unittest
from bevatel.message_data import message_fields


class MessageDataTests(unittest.TestCase):
    def test_history(self):
        row = {"senderType": "ai", "content": {"messageType": "text", "value": "أهلا"},
               "status": {"read": {"isCompleted": True}, "sent": {"isCompleted": True}}}
        self.assertEqual(message_fields(row), {"message_text": "أهلا", "sender_type": "ai",
                                               "status": "read", "sender_name": None})

    def test_webhook_and_attachment(self):
        self.assertEqual(message_fields({"content": "hello"})["message_text"], "hello")
        self.assertEqual(message_fields({"content": {"messageType": "audio"}})["message_text"], "[audio]")
