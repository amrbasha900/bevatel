frappe.query_reports["Bevatel Activity Summary"] = {
    filters: [
        {fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company"},
        {fieldname: "from_date", label: __("From Date"), fieldtype: "Date"},
        {fieldname: "to_date", label: __("To Date"), fieldtype: "Date"},
        {fieldname: "kind", label: __("Activity Type"), fieldtype: "Select", options: "\nCall\nConversation\nMessage"},
        {fieldname: "agent", label: __("Provider Agent"), fieldtype: "Data"}
    ]
};
