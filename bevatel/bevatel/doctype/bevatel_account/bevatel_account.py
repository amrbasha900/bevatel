from datetime import datetime, timezone
from uuid import UUID

import frappe
import requests
from frappe import _
from frappe.model.document import Document


class BevatelAccount(Document):
	def validate(self):
		try:
			self.workspace_id = str(UUID((self.workspace_id or "").strip()))
		except ValueError:
			frappe.throw(_("Enter a valid Bevatel Workspace ID (UUID)."))

		if self.api_token and self.is_dummy_password(self.api_token):
			if self.is_new() or not self.get_password("api_token", raise_exception=False):
				frappe.throw(_("Enter the Bevatel API token for this company."))
		elif self.api_token and not all("!" <= char <= "~" for char in self.api_token):
			frappe.throw(_("Enter the token without spaces or the Bearer prefix."))


@frappe.whitelist(methods=["POST"])
def test_connection(account: str):
	frappe.only_for("System Manager")
	doc = frappe.get_doc("Bevatel Account", account)
	doc.check_permission("write")
	if not doc.enabled:
		frappe.throw(_("Enable this connection before testing it."))

	now = datetime.now(timezone.utc)
	try:
		response = requests.post(
			"https://api.bevatel.com/v1/business-chat/reports/conversations/list",
			headers={
				"Authorization": "Bearer " + doc.get_password("api_token"),
				"x-workspace-id": doc.workspace_id,
			},
			json={
				"startDate": now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(),
				"endDate": now.isoformat(),
				"page": 1,
				"limit": 5,
			},
			timeout=(4, 10),
			allow_redirects=False,
		)
	except requests.RequestException:
		frappe.throw(_("Could not reach the Bevatel API. Try again."))

	if response.status_code == 401:
		frappe.throw(_("Bevatel rejected the API token."))
	if response.status_code == 403:
		frappe.throw(_("Check access to this workspace and the businesschat.reports.conversations scope."))
	if response.status_code == 429:
		frappe.throw(_("Bevatel rate limit reached. Try again later."))
	if response.status_code != 200:
		frappe.throw(_("Bevatel returned HTTP {0}.").format(response.status_code))

	try:
		result = response.json()
	except ValueError:
		result = None

	if not isinstance(result, dict) or result.get("success_code") != 200:
		frappe.throw(_("Bevatel returned an unexpected response."))

	return _("Connection verified. Conversation reports are accessible for this workspace.")
