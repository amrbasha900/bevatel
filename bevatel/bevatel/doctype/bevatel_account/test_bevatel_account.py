from unittest.mock import patch
from uuid import uuid4

import frappe
import requests
from frappe.tests.utils import FrappeTestCase

from bevatel.bevatel.doctype.bevatel_account.bevatel_account import test_connection as check_connection

POST = "bevatel.bevatel.doctype.bevatel_account.bevatel_account.requests.post"
GET = "bevatel.bevatel.doctype.bevatel_account.bevatel_account.requests.get"


def make_account(company, workspace=None, token="test-token"):
	return frappe.get_doc(
		{
			"doctype": "Bevatel Account",
			"company": company,
			"workspace_id": workspace or str(uuid4()),
			"api_token": token,
			"enabled": 1,
		}
	).insert()


class TestBevatelAccount(FrappeTestCase):
	def setUp(self):
		frappe.db.savepoint("bevatel_account_test")
		self.addCleanup(frappe.db.rollback, save_point="bevatel_account_test")

	@patch(POST)
	def test_two_companies_use_their_own_saved_credentials(self, post):
		long_token = "x" * 391
		token_field = frappe.get_meta("Bevatel Account").get_field("api_token")
		self.assertGreaterEqual(token_field.length or 140, len(long_token))
		first = make_account("_Test Company", token=long_token)
		second = make_account("_Test Company 1", token="second-token")
		post.return_value.status_code = 200
		post.return_value.json.return_value = {"success_code": 200}
		self.assertNotEqual(first.reload().api_token, long_token)
		self.assertEqual(first.get_password("api_token"), long_token)
		first.save()
		second.api_token = "rotated-token"
		second.save()

		for account, token in [(first, long_token), (second, "rotated-token")]:
			check_connection(account.name)
			args = post.call_args.kwargs
			self.assertEqual(args["headers"]["x-workspace-id"], account.workspace_id)
			self.assertEqual(args["headers"]["Authorization"], "Bearer " + token)
			self.assertFalse(args["allow_redirects"])

	def test_unique_company_and_normalized_workspace(self):
		account = make_account("_Test Company")
		with self.assertRaises(frappe.UniqueValidationError):
			make_account("_Test Company")
		with self.assertRaises(frappe.UniqueValidationError):
			make_account("_Test Company 1", account.workspace_id.upper())

	def test_invalid_workspace_and_placeholder_token(self):
		with self.assertRaises(frappe.ValidationError):
			make_account("_Test Company", workspace="not-a-uuid")
		with self.assertRaises(frappe.ValidationError):
			make_account("_Test Company", token="*****")

	@patch(POST)
	def test_disabled_and_unauthorized_do_not_contact_bevatel(self, post):
		account = make_account("_Test Company")
		account.enabled = 0
		account.save()
		with self.assertRaises(frappe.ValidationError):
			check_connection(account.name)
		self.addCleanup(frappe.set_user, frappe.session.user)
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			check_connection(account.name)
		post.assert_not_called()

	@patch(POST)
	def test_failed_probe_does_not_expose_remote_body(self, post):
		account = make_account("_Test Company")
		post.return_value.status_code = 403
		post.return_value.text = "private response content"
		with self.assertRaises(frappe.ValidationError) as error:
			check_connection(account.name)
		self.assertNotIn(post.return_value.text, str(error.exception))
		post.return_value.status_code = 200
		post.return_value.json.return_value = {}
		with self.assertRaises(frappe.ValidationError):
			check_connection(account.name)

	@patch(GET)
	@patch(POST)
	def test_desk_reports_actual_channel_envelope_when_report_is_missing(self, post, get):
		account = make_account("_Test Company")
		post.return_value.status_code = 404
		post.return_value.headers = {"Content-Type": "text/plain"}
		get.return_value.status_code = 200
		for code in (200, "200", "OK"):
			for items in ([], [{"name": "private channel name"}]):
				with self.subTest(code=code, empty=not items):
					get.return_value.json.return_value = {
						"success_code": code,
						"data": items,
						"message": "private provider message",
					}
					result = check_connection(account.name, show_diagnostics=True)
					self.assertIs(result["report_verified"], False)
					self.assertIn("Channel access verified", result["message"])
					self.assertIn("HTTP 404", result["message"])
					self.assertNotIn("private", result["message"])

		for invalid in (
			{"success_code": "unknown", "data": []},
			{"success_code": "OK", "data": {}},
			{"success_code": "OK", "error_code": 401, "data": []},
		):
			get.return_value.json.return_value = invalid
			result = check_connection(account.name, show_diagnostics=True)
			self.assertNotIn("Channel access verified", result["message"])

		post.return_value.status_code = 200
		post.return_value.json.return_value = {"success_code": "OK", "data": {}}
		self.assertIn("Conversation reports are accessible", check_connection(account.name))
		post.return_value.json.return_value = {"success_code": "OK"}
		with self.assertRaises(frappe.ValidationError):
			check_connection(account.name)

	@patch(GET)
	@patch(POST)
	def test_report_not_found_compares_channels_without_certifying_reports(self, post, get):
		account = make_account("_Test Company")
		reference = str(uuid4())
		post.return_value.status_code = 404
		post.return_value.headers = {"request-id": reference}
		get.return_value.status_code = 200
		get.return_value.json.return_value = {"success_code": 200, "data": []}
		with self.assertRaisesRegex(frappe.ValidationError, "Channel access verified") as error:
			check_connection(account.name)
		self.assertIn(reference, str(error.exception))
		get.assert_called_once_with(
			"https://api.bevatel.com/v1/conversations/channels",
			headers={"Authorization": "Bearer test-token"},
			params={"page": 1, "limit": 1},
			timeout=(4, 10),
			allow_redirects=False,
		)

		post.return_value.headers = {"request-id": "private provider details"}
		for status in (401, 403, 404, 429):
			with self.subTest(status=status):
				get.return_value.status_code = status
				with self.assertRaisesRegex(frappe.ValidationError, f"channels returned HTTP {status}") as error:
					check_connection(account.name)
				self.assertNotIn("private provider details", str(error.exception))
		get.return_value.status_code = 200
		get.return_value.json.side_effect = ValueError()
		with self.assertRaisesRegex(frappe.ValidationError, "unexpected response"):
			check_connection(account.name)
		get.side_effect = requests.Timeout()
		with self.assertRaisesRegex(frappe.ValidationError, "Could not reach the channels"):
			check_connection(account.name)
