import json
import os
from datetime import datetime, time
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


def api_pages(path, collection, params=None):
    query = dict(params or {})
    query["per_page"] = 100
    page = 1
    while True:
        query["page"] = page
        request = Request(
            f"{os.environ['GITHUB_API_URL']}/repos/"
            f"{os.environ['GITHUB_REPOSITORY']}/{path}?{urlencode(query)}",
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with urlopen(request, timeout=30) as response:
            items = json.load(response)[collection]
        yield from items
        if len(items) < 100:
            return
        page += 1


def find_completion(now):
    midnight = datetime.combine(now.date(), time.min, tzinfo=now.tzinfo)
    runs = api_pages(
        "actions/workflows/deploy.yml/runs",
        "workflow_runs",
        {"branch": os.environ["GITHUB_REF_NAME"]},
    )
    for run in runs:
        if str(run["id"]) == os.environ["GITHUB_RUN_ID"]:
            continue
        if run["event"] not in {"schedule", "workflow_dispatch"}:
            continue
        updated = datetime.fromisoformat(run["updated_at"].replace("Z", "+00:00"))
        if updated < midnight:
            continue
        jobs = api_pages(f"actions/runs/{run['id']}/jobs", "jobs")
        for job in jobs:
            for step in job.get("steps", []):
                if step["name"] != "Run deployment script":
                    continue
                if step["conclusion"] != "success" or not step.get("completed_at"):
                    continue
                completed = datetime.fromisoformat(
                    step["completed_at"].replace("Z", "+00:00")
                )
                if completed.astimezone(now.tzinfo).date() == now.date():
                    return run["id"]
    return None


def main():
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    forced = (
        os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        and os.environ.get("FORCE_RUN") == "true"
    )
    previous = None if forced else find_completion(now)
    should_run = previous is None
    message = f"北京时间：{now.isoformat()}。"
    if previous is not None:
        message += f"当天已有成功阅读记录（run {previous}），跳过重复阅读。"
    elif forced:
        message += "手动强制运行，忽略当天成功记录。"
    else:
        message += "当天尚无成功阅读记录，开始执行。"
    print(message)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"should_run={str(should_run).lower()}\n")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write(f"## 每日运行检查\n\n{message}\n")


if __name__ == "__main__":
    main()
