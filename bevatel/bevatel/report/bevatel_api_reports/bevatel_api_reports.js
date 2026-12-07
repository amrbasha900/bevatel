frappe.query_reports["Bevatel API Reports"] = {
  "filters": [
    {
      "fieldname": "company",
      "fieldtype": "Link",
      "options": "Company",
      "label": "Company",
      "reqd": 1
    },
    {
      "fieldname": "metric",
      "fieldtype": "Select",
      "options": "Broadcasts\nContacts\nConversations\nCSAT\nMessages\nResolution\nResponses\nUsers\nAgent Availability\nDistribution\nCall Search\nToday Summary",
      "label": "Report",
      "default": "Broadcasts",
      "reqd": 1
    },
    {
      "fieldname": "from_date",
      "fieldtype": "Date",
      "label": "From Date",
      "reqd": 1,
      "default": frappe.datetime.get_today()
    },
    {
      "fieldname": "to_date",
      "fieldtype": "Date",
      "label": "To Date",
      "reqd": 1,
      "default": frappe.datetime.get_today()
    },
    {
      "fieldname": "page",
      "fieldtype": "Int",
      "label": "Page",
      "default": 1
    }
  ]
};
