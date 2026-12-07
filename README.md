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
