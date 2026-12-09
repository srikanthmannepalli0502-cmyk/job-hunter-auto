"""Remote-only job boards with free public feeds (no key needed).

- Himalayas      https://himalayas.app/jobs/api        (search API, US filter)
- Jobicy         https://jobicy.com/api/jobs           (search API, US filter)
- Remote OK      https://remoteok.com/api              (latest ~100 remote jobs)
- We Work Remotely  RSS feeds                          (latest remote jobs per feed)

Each board asks API users to credit it and link back to the original posting; every job
keeps its board as `source` and its original URL as `job_url`, and applying always happens
on that page. Volume stays low: a few requests per run.

These boards list jobs from every country, so with search.country = "us" only postings open
to US-based people are kept (US, North America, the Americas, worldwide or no restriction),
and like the company boards, only titles matching your preferred titles are kept.
"""

import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from jobhunter.config import SearchConfig
from jobhunter.models import JobListing
from jobhunter.sources.base import _US_OK, JobSource, classify_job_type, us_eligible
from jobhunter.sources.remotive import strip_html


def remote_location(where: str | list[str] | None) -> str:
    """'Remote (United States)' style label; long country lists are shortened to the US part."""
    items = where if isinstance(where, list) else [where] if where else []
    items = [i.strip() for i in items if i and i.strip()]
    if not items:
        return "Remote (Anywhere)"
    us = [i for i in items if _US_OK.search(i)]
    shown = us if len(items) > 3 and us else items[:3]
    return f"Remote ({', '.join(shown)}{', ...' if len(items) > len(shown) else ''})"


def _title_ok(title: str, wanted: list[str]) -> bool:
    t = title.lower()
    return not wanted or any(w.lower() in t for w in wanted)


def _recent(when: datetime | None, days: int) -> bool:
    if not when or not days:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when >= datetime.now(timezone.utc) - timedelta(days=days)


def _iso(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


class _RemoteBoard(JobSource):
    """Shared filtering: preferred titles, US eligibility, age."""

    def __init__(self, wanted_titles: list[str] | None = None, **kwargs):
        super().__init__(**kwargs)
        self.wanted = wanted_titles or []

    def keep(self, job: JobListing, where, search: SearchConfig) -> bool:
        return (bool(job.title and job.job_url) and _title_ok(job.title, self.wanted)
                and (search.country.lower() != "us" or us_eligible(where))
                and _recent(job.date_posted, search.max_days_old))

    def fetch(self, search: SearchConfig) -> list[JobListing]:
        if not search.include_remote:
            return []
        jobs = self._fetch(search)
        self.logger.info(f"{self.name}: {len(jobs)} matching remote jobs")
        return jobs

    def _fetch(self, search: SearchConfig) -> list[JobListing]:
        raise NotImplementedError


class HimalayasSource(_RemoteBoard):
    name = "himalayas"
    URL = "https://himalayas.app/jobs/api/search"

    def _fetch(self, search: SearchConfig) -> list[JobListing]:
        jobs = []
        pages = max(1, min(3, -(-search.max_results // 20)))  # 20 per page
        for query in search.all_queries:
            for page in range(1, pages + 1):
                params = {"q": query, "page": page}
                if search.country.lower() == "us":
                    params["country"] = "US"
                resp = self.client.get(self.URL, params=params)
                resp.raise_for_status()
                items = resp.json().get("jobs", [])
                for item in items:
                    job, where = self._parse(item)
                    if self.keep(job, where, search):
                        jobs.append(job)
                if len(items) < 20:
                    break
        return jobs

    @staticmethod
    def _parse(item: dict) -> tuple[JobListing, list[str]]:
        where = item.get("locationRestrictions") or []
        pub = item.get("pubDate")
        title = (item.get("title") or "").strip()
        return JobListing(
            title=title,
            company=(item.get("companyName") or "Unknown").strip(),
            location=remote_location(where),
            job_url=item.get("applicationLink") or item.get("guid") or "",
            source="himalayas",
            description=strip_html(item.get("description") or item.get("excerpt") or ""),
            salary_min=item.get("minSalary"),
            salary_max=item.get("maxSalary"),
            date_posted=datetime.fromtimestamp(int(pub), timezone.utc) if str(pub or "").isdigit() else None,
            job_type=classify_job_type(title, item.get("employmentType") or ""),
        ), where


class JobicySource(_RemoteBoard):
    name = "jobicy"
    URL = "https://jobicy.com/api/jobs"

    def _fetch(self, search: SearchConfig) -> list[JobListing]:
        jobs = []
        for query in search.all_queries:
            params = {"count": min(search.max_results, 50), "tag": query}
            if search.country.lower() == "us":
                params["geo"] = "usa"
            resp = self.client.get(self.URL, params=params)
            resp.raise_for_status()
            for item in resp.json().get("jobs", []):
                job, where = self._parse(item)
                if self.keep(job, where, search):
                    jobs.append(job)
        return jobs

    @staticmethod
    def _parse(item: dict) -> tuple[JobListing, str]:
        where = item.get("jobGeo") or ""
        title = (item.get("jobTitle") or "").strip()
        kinds = item.get("jobType") or []

        def money(v):
            try:
                return float(v) if v not in (None, "") else None
            except (TypeError, ValueError):
                return None

        return JobListing(
            title=title,
            company=(item.get("companyName") or "Unknown").strip(),
            location=remote_location(where),
            job_url=item.get("url") or "",
            source="jobicy",
            description=strip_html(item.get("jobDescription") or item.get("jobExcerpt") or ""),
            salary_min=money(item.get("salaryMin") or item.get("annualSalaryMin")),
            salary_max=money(item.get("salaryMax") or item.get("annualSalaryMax")),
            date_posted=_iso(item.get("pubDate")),
            job_type=classify_job_type(title, " ".join(kinds) if isinstance(kinds, list) else str(kinds)),
        ), where


class RemoteOKSource(_RemoteBoard):
    """Remote OK asks for a followed link back to each posting and credit by name (not logo)."""

    name = "remoteok"
    URL = "https://remoteok.com/api"

    def _fetch(self, search: SearchConfig) -> list[JobListing]:
        resp = self.client.get(self.URL)
        resp.raise_for_status()
        jobs = []
        for item in resp.json():
            if not isinstance(item, dict) or "position" not in item:  # the first entry is the terms notice
                continue
            job, where = self._parse(item)
            if self.keep(job, where, search):
                jobs.append(job)
        return jobs

    @staticmethod
    def _parse(item: dict) -> tuple[JobListing, str]:
        where = item.get("location") or ""
        title = (item.get("position") or "").strip()
        return JobListing(
            title=title,
            company=(item.get("company") or "Unknown").strip(),
            location=remote_location(where),
            job_url=item.get("url") or item.get("apply_url") or "",
            source="remoteok",
            description=strip_html(item.get("description") or ""),
            salary_min=item.get("salary_min") or None,
            salary_max=item.get("salary_max") or None,
            date_posted=_iso(item.get("date")),
            job_type=classify_job_type(title, " ".join(item.get("tags") or [])),
        ), where


class WeWorkRemotelySource(_RemoteBoard):
    name = "weworkremotely"
    FEEDS = ("https://weworkremotely.com/remote-jobs.rss",
             "https://weworkremotely.com/categories/remote-programming-jobs.rss")

    def _fetch(self, search: SearchConfig) -> list[JobListing]:
        jobs = []
        for feed in self.FEEDS:
            resp = self.client.get(feed)
            resp.raise_for_status()
            for item in ET.fromstring(resp.content).iter("item"):
                job, where = self._parse(item)
                if self.keep(job, where, search):
                    jobs.append(job)
        return jobs

    @staticmethod
    def _parse(item: ET.Element) -> tuple[JobListing, str]:
        def text(tag: str) -> str:
            return (item.findtext(tag) or "").strip()

        company, _, title = text("title").partition(": ")
        if not title:  # no "Company: " prefix
            company, title = "Unknown", company
        where = text("region")
        try:
            posted = parsedate_to_datetime(text("pubDate")) if text("pubDate") else None
        except (TypeError, ValueError):
            posted = None
        return JobListing(
            title=title.strip(),
            company=company.strip() or "Unknown",
            location=remote_location(where),
            job_url=text("link").split("?utm_")[0] or text("guid"),
            source="weworkremotely",
            description=strip_html(text("description")),
            date_posted=posted,
            job_type=classify_job_type(title, text("type")),
        ), where


REMOTE_BOARDS = (HimalayasSource, JobicySource, RemoteOKSource, WeWorkRemotelySource)
REMOTE_BOARD_NAMES = {"himalayas": "Himalayas", "jobicy": "Jobicy", "remoteok": "Remote OK",
                      "weworkremotely": "We Work Remotely"}
