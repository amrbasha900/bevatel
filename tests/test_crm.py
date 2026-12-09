import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from bevatel import crm


class LeadTests(unittest.TestCase):
    def test_formats(self):
        for number in ("966597629699", "0597629699", "+966 59-762-9699", "٠٥٩٧٦٢٩٦٩٩"):
            self.assertEqual(crm.phone_suffix(number), "597629699")
        self.assertEqual(crm.phone_suffix("1001"), "")

    def test_three_fields_and_conflict(self):
        for field in ("mobile_no", "whatsapp_no", "phone"):
            row = Mock()
            row.name = "Matched"
            row.get.side_effect = {field:"0597629699"}.get
            with patch.object(crm, "frappe") as framework:
                framework.get_all.return_value = [row]
                self.assertEqual(crm.resolve_lead("Company", "+966597629699"), "Matched")
                other = Mock()
                other.name = "Other"
                other.get.side_effect = row.get.side_effect
                framework.get_all.return_value = [row, other]
                self.assertIsNone(crm.resolve_lead("Company", "+966597629699"))
                framework.get_doc.assert_not_called()

    def test_new_lead_reused_in_batch(self):
        with patch.object(crm, "frappe") as framework:
            framework.get_all.return_value = []
            framework.get_doc.return_value.insert.return_value = SimpleNamespace(name="new")
            index = {}
            self.assertEqual(crm.resolve_lead("A", "0597629699", index), "new")
            self.assertEqual(crm.resolve_lead("A", "966597629699", index), "new")
            framework.get_doc.assert_called_once()

    def test_source_and_profile_only_for_new_lead(self):
        with patch.object(crm, "frappe") as framework:
            framework.get_all.return_value = []
            self.assertIsNone(crm.resolve_lead("A", "0597629699", create=False))
            framework.get_doc.assert_not_called()
            crm.resolve_lead("A", "0597629699", source="Bevatel call",
                             profile={"full_name": "Customer", "email": "customer@example.test"})
            data = framework.get_doc.call_args.args[0]
            self.assertEqual((data["source"], data["first_name"], data["email_id"]),
                             ("Bevatel call", "Customer", "customer@example.test"))
