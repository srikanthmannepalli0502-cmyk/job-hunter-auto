import html
import re
from datetime import datetime

from jobhunter.config import SearchConfig
from jobhunter.models import JobListing
from jobhunter.sources.base import JobSource, us_eligible

API_URL = "https://remotive.com/api/remote-jobs"


def strip_html(text: str) -> str:
    text = re.sub(r"<(br|/p|/li|/h\d)\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


class RemotiveSource(JobSource):
    """Remotive public API for remote jobs (no key needed).

    Remotive asks API users to link back to the original posting and credit Remotive,
    and to keep request volume low; a few searches per run are well within that.
    """

    name = "remotive"

    def fetch(self, search: SearchConfig) -> list[JobListing]:
        if not search.include_remote:
            return []
        jobs = []
        for query in search.all_queries:
            resp = self.client.get(API_URL, params={"search": query, "limit": search.max_results})
            resp.raise_for_status()
            for item in resp.json().get("jobs", []):
                # Remotive lists jobs for every country; in a US search keep the ones open to the US.
                if search.country.lower() == "us" and not us_eligible(item.get("candidate_required_location")):
                    continue
                jobs.append(self._parse(item))
        self.logger.info(f"Remotive: {len(jobs)} jobs for {len(search.all_queries)} queries")
        return jobs

    @staticmethod
    def _parse(item: dict) -> JobListing:
        published = item.get("publication_date")
        return JobListing(
            title=item.get("title", "").strip(),
            company=item.get("company_name", "Unknown").strip(),
            location=f"Remote ({item.get('candidate_required_location') or 'Anywhere'})",
            job_url=item.get("url", ""),
            source="remotive",
            description=strip_html(item.get("description", "")),
            date_posted=datetime.fromisoformat(published) if published else None,
        )
