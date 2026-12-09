from datetime import datetime, timedelta, timezone

import httpx

from jobhunter.config import SearchConfig
from jobhunter.models import JobListing
from jobhunter.sources import RemotiveSource
from jobhunter.sources.base import is_remote, us_eligible
from jobhunter.sources.remote_boards import (
    HimalayasSource,
    JobicySource,
    RemoteOKSource,
    WeWorkRemotelySource,
    remote_location,
)

TITLES = ["ai engineer", "machine learning"]
NOW = datetime.now(timezone.utc)


def search(**kw) -> SearchConfig:
    return SearchConfig(**{"queries": ["ai engineer"], "max_results": 20, "max_days_old": 14, **kw})


def client(payload=None, text=None, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if text is not None:
            return httpx.Response(200, content=text.encode())
        return httpx.Response(200, json=payload)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_us_eligible():
    for ok in ["", None, "USA", "USA Only", "United States", "North America", "Americas", "Worldwide",
               "Anywhere in the World", ["Canada", "United States"], "US, Canada"]:
        assert us_eligible(ok), ok
    for no in ["Europe Only", "UK", "Asia Only", ["Germany", "France"], "LATAM", "India"]:
        assert not us_eligible(no), no


def test_remote_location_shortens_long_country_lists():
    assert remote_location(None) == "Remote (Anywhere)"
    assert remote_location("USA Only") == "Remote (USA Only)"
    assert remote_location(["Albania", "Brazil", "Canada", "United States", "Mexico"]) == "Remote (United States, ...)"


def test_is_remote():
    def job(location, title="AI Engineer"):
        return JobListing(title=title, company="Acme", location=location, job_url="u", source="s")

    assert is_remote(job("Remote - US"))
    assert is_remote(job("United States (Remote)"))
    assert is_remote(job("New York, NY", title="AI Engineer (Remote)"))
    assert not is_remote(job("New York, NY"))
    assert not is_remote(job("Hybrid - Remote 2 days, Austin"))
    assert not is_remote(job("San Francisco, CA (On-site)"))


HIMALAYAS = {"jobs": [
    {"title": "AI Engineer", "companyName": "Acme", "employmentType": "Full Time", "minSalary": 150000,
     "maxSalary": 190000, "locationRestrictions": ["United States"], "pubDate": str(int(NOW.timestamp())),
     "applicationLink": "https://himalayas.app/companies/acme/jobs/ai-engineer", "description": "<p>Build RAG</p>"},
    {"title": "Senior React Developer", "companyName": "Web Co", "locationRestrictions": [],
     "pubDate": str(int(NOW.timestamp())), "applicationLink": "https://h/2"},           # title not wanted
    {"title": "Machine Learning Engineer", "companyName": "EU Co", "locationRestrictions": ["Germany", "Spain"],
     "pubDate": str(int(NOW.timestamp())), "applicationLink": "https://h/3"},           # not open to the US
    {"title": "AI Engineer", "companyName": "Old Co", "locationRestrictions": [],
     "pubDate": str(int((NOW - timedelta(days=40)).timestamp())), "applicationLink": "https://h/4"},  # too old
]}


def test_himalayas_keeps_wanted_recent_us_jobs():
    seen = []
    jobs = HimalayasSource(TITLES, client=client(HIMALAYAS, seen=seen)).fetch(search())
    assert [(j.company, j.location, j.source) for j in jobs] == [("Acme", "Remote (United States)", "himalayas")]
    assert (jobs[0].salary_min, jobs[0].description) == (150000, "Build RAG")
    assert seen[0].url.params["q"] == "ai engineer" and seen[0].url.params["country"] == "US"


def test_remote_boards_respect_include_remote():
    assert HimalayasSource(TITLES, client=client(HIMALAYAS)).fetch(search(include_remote=False)) == []


JOBICY = {"jobs": [
    {"jobTitle": "Generative AI Engineer", "companyName": "Gen Co", "jobGeo": "USA", "jobType": ["Full-Time"],
     "url": "https://jobicy.com/jobs/1", "jobDescription": "<p>LLMs</p>", "pubDate": NOW.isoformat(),
     "salaryMin": "140000", "salaryMax": ""},
    {"jobTitle": "AI Engineer", "companyName": "Contract Co", "jobGeo": "Anywhere", "jobType": ["Contract"],
     "url": "https://jobicy.com/jobs/2", "pubDate": NOW.isoformat()},
]}


def test_jobicy_parses_and_classifies():
    seen = []
    jobs = JobicySource(TITLES, client=client(JOBICY, seen=seen)).fetch(search())
    assert [(j.title, j.job_type, j.location) for j in jobs] == [
        ("Generative AI Engineer", "full_time", "Remote (USA)"), ("AI Engineer", "contract", "Remote (Anywhere)")]
    assert (jobs[0].salary_min, jobs[0].salary_max) == (140000.0, None)
    assert seen[0].url.params["geo"] == "usa"


REMOTEOK = [
    {"legal": "API Terms of Service: please link back"},
    {"position": "Machine Learning Engineer", "company": "ML Co", "location": "", "url": "https://remoteOK.com/1",
     "date": NOW.isoformat(), "tags": ["ml"], "description": "<p>PyTorch</p>"},
    {"position": "AI Engineer", "company": "Asia Co", "location": "Asia", "url": "https://remoteOK.com/2",
     "date": NOW.isoformat()},
]


def test_remoteok_skips_the_terms_entry_and_non_us_jobs():
    jobs = RemoteOKSource(TITLES, client=client(REMOTEOK)).fetch(search())
    assert [(j.company, j.location, j.source) for j in jobs] == [("ML Co", "Remote (Anywhere)", "remoteok")]


WWR = f"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
<item><title>Acme AI: Senior AI Engineer</title><region>USA Only</region><type>Full-Time</type>
<pubDate>{NOW.strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate>
<link>https://weworkremotely.com/remote-jobs/acme-ai-engineer?utm_source=rss</link>
<description>&lt;p&gt;Agents&lt;/p&gt;</description></item>
<item><title>Euro Ltd: AI Engineer</title><region>Europe Only</region>
<pubDate>{NOW.strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate><link>https://weworkremotely.com/x</link></item>
</channel></rss>"""


def test_weworkremotely_splits_company_and_title():
    jobs = WeWorkRemotelySource(TITLES, client=client(text=WWR)).fetch(search())
    assert len(jobs) == 2  # the same posting from both feeds; dedupe() merges them later
    job = jobs[0]
    assert (job.company, job.title, job.location) == ("Acme AI", "Senior AI Engineer", "Remote (USA Only)")
    assert job.job_url == "https://weworkremotely.com/remote-jobs/acme-ai-engineer"
    assert job.description == "Agents"


def test_remotive_drops_jobs_closed_to_the_us():
    payload = {"jobs": [
        {"title": "AI Engineer", "company_name": "A", "candidate_required_location": "USA", "url": "u1"},
        {"title": "AI Engineer", "company_name": "B", "candidate_required_location": "Europe", "url": "u2"},
    ]}
    jobs = RemotiveSource(client=client(payload)).fetch(search())
    assert [j.company for j in jobs] == ["A"]
