"""Small GitHub Actions client used by the hosted Discord control bot."""
from __future__ import annotations

import os
from urllib.parse import quote

import requests


class GitHubWorkflowClient:
    """Dispatch and inspect one repository workflow without exposing its token."""

    def __init__(
        self,
        token: str | None = None,
        repository: str | None = None,
        workflow: str | None = None,
        ref: str | None = None,
        session: requests.Session | None = None,
    ) -> None:
        self.token = (token if token is not None else os.getenv("GITHUB_TOKEN", "")).strip()
        self.repository = (
            repository if repository is not None else os.getenv(
                "GITHUB_REPOSITORY", "MagneticHydra/asus-outlet-tracker"
            )
        ).strip()
        self.workflow = (
            workflow if workflow is not None else os.getenv(
                "GITHUB_WORKFLOW_FILE", "test-scraper.yml"
            )
        ).strip()
        self.ref = (ref if ref is not None else os.getenv("GITHUB_REF", "main")).strip()
        self.session = session or requests.Session()

        if not self.token:
            raise ValueError("GITHUB_TOKEN is not configured.")
        if not self.repository or "/" not in self.repository:
            raise ValueError("GITHUB_REPOSITORY must use owner/repository format.")
        if not self.workflow or "/" in self.workflow:
            raise ValueError("GITHUB_WORKFLOW_FILE must be a workflow filename.")
        if not self.ref:
            raise ValueError("GITHUB_REF cannot be empty.")

        self.base_url = f"https://api.github.com/repos/{self.repository}"
        self.workflow_url = (
            f"{self.base_url}/actions/workflows/{quote(self.workflow, safe='')}"
        )

    def _headers(self) -> dict[str, str]:
        return {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def recent_runs(self, limit: int = 5) -> list[dict]:
        response = self.session.get(
            f"{self.workflow_url}/runs",
            headers=self._headers(),
            params={"branch": self.ref, "per_page": max(1, min(limit, 20))},
            timeout=20,
        )
        if response.status_code >= 400:
            raise RuntimeError(
                f"GitHub could not list workflow runs (HTTP {response.status_code}). "
                "Check the fine-grained token's Actions permission."
            )
        payload = response.json()
        runs = payload.get("workflow_runs", []) if isinstance(payload, dict) else []
        return runs if isinstance(runs, list) else []

    def dispatch_if_idle(self) -> dict:
        """Avoid queueing another poll while an earlier scrape is still running."""
        runs = self.recent_runs(limit=10)
        active = next(
            (
                run for run in runs
                if isinstance(run, dict)
                and run.get("status") in {"queued", "in_progress"}
            ),
            None,
        )
        if active:
            return {"dispatched": False, "reason": "already_running", "run": active}

        response = self.session.post(
            f"{self.workflow_url}/dispatches",
            headers=self._headers(),
            json={"ref": self.ref},
            timeout=20,
        )
        if response.status_code != 204:
            raise RuntimeError(
                f"GitHub rejected the workflow dispatch (HTTP {response.status_code}). "
                "Check the workflow_dispatch trigger and token's Actions: write permission."
            )
        return {"dispatched": True, "reason": "dispatched", "run": None}
