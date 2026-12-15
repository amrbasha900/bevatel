import unittest
from datetime import datetime, time
from zoneinfo import ZoneInfo

from bevatel.provider_reports import metrics, unwrap, utc_iso, utc_offset


class ProviderReportTests(unittest.TestCase):
    def test_local_day_bounds_in_utc(self):
        riyadh = ZoneInfo("Asia/Riyadh")
        start = datetime.combine(datetime(2026, 12, 8).date(), time.min, riyadh)
        end = datetime.combine(datetime(2026, 12, 14).date(), time.max, riyadh)
        self.assertEqual(utc_iso(start), "2026-12-07T21:00:00.000Z")
        self.assertEqual(utc_iso(end), "2026-12-14T20:59:59.999Z")
        self.assertEqual(utc_offset(start), "+03:00")

    def test_unwrap_nested_business_chat_rows(self):
        body = {"data": {"data": [{"id": 1}], "meta": {"last_page": 2}}}
        self.assertEqual(unwrap(body), ([{"id": 1}], {"last_page": 2}))
        body = {"data": {"data": {"summary": {"added": 3}}, "status": 200}}
        self.assertEqual(unwrap(body)[0], {"summary": {"added": 3}})
        self.assertEqual(unwrap({"data": [{"id": 2}], "meta": {}}), ([{"id": 2}], {}))

    def test_overview_becomes_metric_rows(self):
        columns, rows = metrics({
            "period": {"startDate": "x"}, "summary": {"added": 13},
            "metrics": {"averageResolutionTime": {"current": "01:00:00", "prev": "00:30:00", "percentage": 100}},
            "breakdowns": [{"label": "<5m", "value": "0.00%"}],
            "breakdown": {"bySource": [{"key": "Salla", "count": 2}]},
        })
        self.assertEqual([c["fieldname"] for c in columns], ["metric", "value", "previous", "change"])
        self.assertIn({"metric": "Summary › Added", "value": 13}, rows)
        self.assertIn({"metric": "Metrics › Average Resolution Time", "value": "01:00:00",
                       "previous": "00:30:00", "change": 100}, rows)
        self.assertIn({"metric": "Breakdowns › <5m", "value": "0.00%"}, rows)
        self.assertIn({"metric": "Breakdown › By Source › Salla", "value": 2}, rows)
        self.assertFalse(any("Start Date" in r["metric"] for r in rows))
