#!/usr/bin/env python3
"""CI failure alert script for freesandboxes.dev."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
import sys
import urllib.request

IST = timezone(timedelta(hours=5, minutes=30))


def notify_slack(token: str, channel: str, text: str) -> None:
    try:
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=utf-8"}
        payload = json.dumps({"channel": channel, "text": text}).encode("utf-8")
        req = urllib.request.Request("https://slack.com/api/chat.postMessage", data=payload, headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode())
            if not data.get("ok"):
                print(f"[alert] Slack API error: {data.get('error')}", file=sys.stderr)
    except Exception as e:
        print(f"[alert] Failed to send Slack alert: {e}", file=sys.stderr)


def notify_github_issue(token: str, repo: str, run_url: str, run_number: str, commit_sha: str, now_str: str) -> None:
    if not token or not repo:
        return
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "free-sandboxes-bot",
    }
    label = "ci-failure"
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}/issues?state=open&labels={label}", headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            issues = json.loads(resp.read().decode())
        body_text = (
            f"### 🚨 Nightly 3-Route Verification Run #{run_number} Failed\n\n"
            f"- **Run:** [{run_number}]({run_url})\n"
            f"- **Commit:** `{commit_sha}`\n"
            f"- **Time:** {now_str}\n"
        )
        if issues:
            issue_num = issues[0]["number"]
            payload = json.dumps({"body": body_text}).encode("utf-8")
            req = urllib.request.Request(f"https://api.github.com/repos/{repo}/issues/{issue_num}/comments", data=payload, headers=headers)
            urllib.request.urlopen(req, timeout=15).close()
        else:
            payload = json.dumps({
                "title": f"[CI Failure] Nightly 3-route run failed on {now_str.split(' ')[0]}",
                "body": body_text,
                "labels": [label, "automated"],
            }).encode("utf-8")
            req = urllib.request.Request(f"https://api.github.com/repos/{repo}/issues", data=payload, headers=headers)
            urllib.request.urlopen(req, timeout=15).close()
    except Exception as e:
        print(f"[alert] Failed to manage GitHub issue: {e}", file=sys.stderr)


def main():
    token = os.environ.get("SLACK_BOT_TOKEN")
    channel = os.environ.get("SLACK_CHANNEL_ID", "C0BLW648J3T")
    gh_token = os.environ.get("GITHUB_TOKEN")
    repo = os.environ.get("REPO", "surendranb/free-sandboxes")
    run_id = os.environ.get("RUN_ID", "")
    run_number = os.environ.get("RUN_NUMBER", "manual")
    run_url = os.environ.get("RUN_URL", f"https://github.com/{repo}/actions/runs/{run_id}" if run_id else f"https://github.com/{repo}/actions")
    sha = os.environ.get("SHA", "")
    now_ist = datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")
    sha_short = sha[:7] if sha else "local"
    slack_text = (
        f"🚨 *FreeSandboxes Nightly Run FAILED*\n"
        f"• *Run:* <{run_url}|#{run_number}>\n"
        f"• *Repository:* `{repo}`\n"
        f"• *Commit:* <https://github.com/{repo}/commit/{sha}|{sha_short}>\n"
        f"• *Time:* `{now_ist}`"
    )
    if token:
        notify_slack(token, channel, slack_text)
    if gh_token:
        notify_github_issue(gh_token, repo, run_url, run_number, sha, now_ist)


if __name__ == "__main__":
    main()
