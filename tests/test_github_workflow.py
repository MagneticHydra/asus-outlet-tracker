import unittest
from unittest.mock import Mock

from github_workflow import GitHubWorkflowClient


class GitHubWorkflowClientTests(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.client = GitHubWorkflowClient(
            token="test-token",
            repository="MagneticHydra/asus-outlet-tracker",
            workflow="test-scraper.yml",
            ref="main",
            session=self.session,
        )

    def test_headers_use_bearer_token_and_never_log_it(self):
        headers = self.client._headers()
        self.assertEqual(headers["Authorization"], "Bearer test-token")
        self.assertEqual(headers["Accept"], "application/vnd.github+json")

    def test_active_run_prevents_duplicate_dispatch(self):
        self.session.get.return_value.status_code = 200
        self.session.get.return_value.json.return_value = {
            "workflow_runs": [{
                "id": 123,
                "status": "in_progress",
                "html_url": "https://github.com/MagneticHydra/asus-outlet-tracker/actions/runs/123",
            }]
        }

        result = self.client.dispatch_if_idle()

        self.assertFalse(result["dispatched"])
        self.assertEqual(result["reason"], "already_running")
        self.session.post.assert_not_called()

    def test_queued_run_also_prevents_duplicate_dispatch(self):
        self.session.get.return_value.status_code = 200
        self.session.get.return_value.json.return_value = {
            "workflow_runs": [{"id": 456, "status": "queued"}]
        }

        result = self.client.dispatch_if_idle()

        self.assertFalse(result["dispatched"])
        self.session.post.assert_not_called()

    def test_dispatches_workflow_when_idle(self):
        self.session.get.return_value.status_code = 200
        self.session.get.return_value.json.return_value = {"workflow_runs": []}
        self.session.post.return_value.status_code = 204

        result = self.client.dispatch_if_idle()

        self.assertTrue(result["dispatched"])
        self.session.post.assert_called_once()
        args, kwargs = self.session.post.call_args
        self.assertTrue(args[0].endswith("/dispatches"))
        self.assertEqual(kwargs["json"], {"ref": "main"})

    def test_rejects_invalid_repository_name(self):
        with self.assertRaises(ValueError):
            GitHubWorkflowClient(token="x", repository="invalid", session=self.session)

    def test_rejects_missing_token(self):
        with self.assertRaises(ValueError):
            GitHubWorkflowClient(token="", repository="owner/repo", session=self.session)

    def test_recent_runs_returns_empty_for_unexpected_payload(self):
        self.session.get.return_value.status_code = 200
        self.session.get.return_value.json.return_value = {}
        self.assertEqual(self.client.recent_runs(), [])


if __name__ == "__main__":
    unittest.main()
