# Bevatel for ERPNext

Configure a separate Bevatel workspace and API token for each ERPNext company.

### Installation (ERPNext v15)

From the bench directory, fetch the app and install it on an ERPNext site:

```bash
bench get-app https://github.com/amrbasha900/bevatel.git
bench --site SITE_NAME install-app bevatel
```

For a site that already has the app installed, run `bench --site SITE_NAME migrate` after updating the code.

### Company connections

1. Sign in as a System Manager and open **Bevatel → Company Connections → Add Bevatel Account**.
2. Select the ERPNext company and enter its Bevatel workspace UUID and API token. Each company and each workspace can appear once per site. Frappe stores the token as an encrypted Password field.
3. Save the enabled connection, then click **Test Connection**. The test reads a small Business Chat conversation report using that account's workspace and token. It requires the `businesschat.reports.conversations` scope and does not import conversations.
4. Repeat for another company. To rotate a token, edit the corresponding account, save, and test again.

If the report returns HTTP 404, the test reads one page of channels with the same company's token. Desk shows the two outcomes in a warning and includes the report request ID when Bevatel supplies a UUID. An HTTP 200 channel response with `success_code` of `200`, `"200"`, or `"OK"` and a list in `data` confirms channel access. Only a successful workspace report confirms report access.

### Contributing

This app uses `pre-commit` for code formatting and linting. Please [install pre-commit](https://pre-commit.com/#installation) and enable it for this repository:

```bash
cd apps/bevatel
pre-commit install
```

Pre-commit is configured to use the following tools for checking and formatting your code:

- ruff
- eslint
- prettier
- pyupgrade

### License

mit

### ERPNext CRM reporting

In Bevatel Account configure a dedicated workspace and API token per company.
Enable automatic calls, chat, or both and save. Choose a UTC start date for call
backfill before enabling it. Sync Now starts the enabled streams, and the Frappe
scheduler queues each stream every 15 minutes. Long workers must be running.
Each job processes up to 30 pages or contact-history steps. Progress commits
after each successful step. Failed jobs appear in Error Log and retry from the
last saved step on the next scheduled run.

Chat scans contacts, their conversations and message pages. It repeats the scan
after reaching the end to pick up changes. The conversation report endpoint is
only used by the separate manual report-page importer and connection diagnostic.
Allow Company User Permissions for the intended sales users. Verify access with
a restricted sales account before enabling imports. System Managers can review
message text and link an activity to a Lead or Opportunity of the same company.
Sales users can open Bevatel Activity Summary to group imported records by company,
type, agent and status. Date filters use the provider activity date. Blank provider
fields stay blank. Counts cover records imported so far.

For historical call recordings exported by Bevatel, use one directory per workspace.
Name each file with the exact provider call ID followed by the audio extension.
Run on the bench host with the Bevatel Account document name and the export directory:

    bench --site SITE execute bevatel.audio_files.import_exported_audio --kwargs '{"account":"ACCOUNT_NAME","directory":"/path/to/export","dry_run":true}'

Review matched, existing, unmatched and invalid counts. Repeat with JSON false to save private attachments.
To receive Business Chat events configure /api/method/bevatel.chat_events.receive?workspace=WORKSPACE_UUID
and the same company-specific BevatelWebhookSecret header as the call webhook.

### CRM workspace

After migrating, Bevatel Call, Conversation and Message have separate lists and document links.
The original activity keeps recording attachments and timeline links. Historical activities are projected
during migration. Calls and conversations with a valid phone create a Lead when no company Lead matches
the last nine digits in mobile_no, whatsapp_no or phone. Multiple matches require manual resolution.
Each Bevatel contact has a company-scoped mapping to a standard ERPNext Contact.
Automatic chat import updates contacts, or use Import from Bevatel > Contacts independently.
Import campaigns to process campaign call logs, including unexpired recording links when available.
The workspace cards and charts count stored records; the provider reports query the selected company
on demand, one page at a time. API reports require System Manager and the relevant Bevatel scopes.
