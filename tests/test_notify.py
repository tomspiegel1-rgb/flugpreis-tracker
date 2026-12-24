import os
import unittest
from unittest import mock

from flugtracker import notify

from helpers import cfg

ENV = {"GITHUB_TOKEN": "t", "GITHUB_REPOSITORY": "wer/repo", "TELEGRAM_BOT_TOKEN": "", "SMTP_USER": ""}
VIEW = {"today": "2027-01-02", "travelers": 2, "tracks": {}, "alerts": []}


class GithubMailTest(unittest.TestCase):
    def send(self, issues, alerts=(), mode="live"):
        calls = []

        def fake(url, method="GET", data=None, **kw):
            calls.append((method, url, data))
            return issues if method == "GET" else {"html_url": "x"}
        with mock.patch.dict(os.environ, ENV), mock.patch.object(notify, "request_json", fake):
            res = notify.send_daily(cfg(), {**VIEW, "alerts": list(alerts)}, {"status": "ok", "mode": mode})
        return res, calls

    def issue(self, login, n=1):
        return {"title": notify.REPORT_TITLE, "number": n, "user": {"login": login}}

    def test_first_report_opens_issue_then_comments(self):
        res, calls = self.send([])
        self.assertEqual(res, "github-mail")
        self.assertEqual(calls[-1][2]["title"], notify.REPORT_TITLE)
        self.assertIn("@wer", calls[-1][2]["body"])
        _, calls = self.send([self.issue(notify.BOT, 7)])
        self.assertTrue(calls[-1][1].endswith("/repos/wer/repo/issues/7/comments"))

    def test_foreign_issue_with_same_title_is_ignored(self):
        _, calls = self.send([self.issue("fremder")])
        self.assertTrue(calls[-1][1].endswith("/repos/wer/repo/issues"))

    def test_alert_gets_own_mail_and_mock_sends_nothing(self):
        _, calls = self.send([self.issue(notify.BOT)], ["590 €"])
        self.assertIn("Preisalarm", calls[-1][2]["title"])
        self.assertEqual(self.send([], mode="mock")[1], [])


if __name__ == "__main__":
    unittest.main()
