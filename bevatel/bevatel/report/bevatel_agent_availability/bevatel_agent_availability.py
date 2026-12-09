from bevatel.provider_reports import execute_provider


def execute(filters=None):
    return execute_provider(filters, 'Agent Availability')
