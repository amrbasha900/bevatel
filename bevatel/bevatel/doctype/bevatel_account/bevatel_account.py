from datetime import datetime, timezone
from uuid import UUID

import frappe
import requests
from frappe import _
from frappe.model.document import Document


API_ROOT = "https://api.bevatel.com/v1"
SUCCESS_CODES = (200, "200", "OK")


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

	def before_save(self):
		if self.is_new():
			self.calls_cursor = self.chat_cursor = None
			return
		previous = frappe.db.get_value(self.doctype, self.name,
			["workspace_id", "sync_from", "calls_cursor", "chat_cursor"], as_dict=True, for_update=True)
		self.chat_cursor = previous.chat_cursor if previous.workspace_id == self.workspace_id else None
		same_start = str(previous.sync_from or "") == str(self.sync_from or "")
		self.calls_cursor = previous.calls_cursor if previous.workspace_id == self.workspace_id and same_start else None


@frappe.whitelist(methods=["POST"])
def test_connection(account: str, show_diagnostics: bool = False):
	frappe.only_for("System Manager")
	doc = frappe.get_doc("Bevatel Account", account)
	doc.check_permission("write")
	if not doc.enabled:
		frappe.throw(_("Enable this connection before testing it."))

	authorization = "Bearer " + doc.get_password("api_token")
	now = datetime.now(timezone.utc)
	try:
		response = requests.post(
			f"{API_ROOT}/business-chat/reports/conversations/list",
			headers={
				"Authorization": authorization,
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
	if response.status_code == 404:
		message = _diagnose_report_not_found(authorization)
		# Only relay an opaque provider reference. Response bodies may contain customer data.
		reference = response.headers.get("request-id") or response.headers.get("x-request-id")
		if reference:
			try:
				reference = UUID(reference)
			except ValueError:
				reference = None
			if reference:
				message += " " + _("Bevatel request ID {0}.").format(reference)
		if show_diagnostics:
			return {"report_verified": False, "message": message}
		frappe.throw(message)
	if response.status_code == 429:
		frappe.throw(_("Bevatel rate limit reached. Try again later."))
	if response.status_code != 200:
		frappe.throw(_("Bevatel returned HTTP {0}.").format(response.status_code))

	try:
		result = response.json()
	except ValueError:
		result = None

	if not isinstance(result, dict) or "error_code" in result or result.get("success_code") not in SUCCESS_CODES:
		frappe.throw(_("Bevatel returned an unexpected response."))
	if result["success_code"] == "OK" and not isinstance(result.get("data"), dict):
		frappe.throw(_("Bevatel returned an unexpected response."))

	return _("Connection verified. Conversation reports are accessible for this workspace.")


def _diagnose_report_not_found(authorization):
	"""Compare the workspace report with a token-only read on the same Developer API."""
	try:
		channels = requests.get(
			f"{API_ROOT}/conversations/channels",
			headers={"Authorization": authorization},
			params={"page": 1, "limit": 1},
			timeout=(4, 10),
			allow_redirects=False,
		)
	except requests.RequestException:
		return _("The report returned HTTP 404. Could not reach the channels endpoint to compare.")

	if channels.status_code != 200:
		return _("The report returned HTTP 404 and channels returned HTTP {0}.").format(channels.status_code)

	try:
		result = channels.json()
	except ValueError:
		result = None
	if (
		isinstance(result, dict)
		and "error_code" not in result
		and result.get("success_code") in SUCCESS_CODES
		and isinstance(result.get("data"), list)
	):
		return _(
			"Channel access verified. The conversation report returned HTTP 404. "
			"Ask Bevatel to confirm the report URL and its availability for this workspace."
		)
	return _("The report returned HTTP 404. Channels returned HTTP 200 with an unexpected response.")
