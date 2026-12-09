from jobhunter.answers import work_history

RESUME = """EXPERIENCE
Syracuse University iSchool | Student Technology Support | Syracuse, NY  Apr 2026 - Present
- Resolved 30+ tickets per week.

Tata Consultancy Services, TCS | System Engineer  Dec 2021 - Dec 2024
- Maintained transaction systems.
"""


def test_work_history_reads_the_location_when_the_header_has_one():
    a, b = work_history(RESUME)["jobs"]
    assert (a["company"], a["title"], a["location"], a["start"], a["current"]) == \
        ("Syracuse University iSchool", "Student Technology Support", "Syracuse, NY", "04/2026", True)
    assert (b["company"], b["title"], b["location"], b["start"], b["end"]) == \
        ("Tata Consultancy Services", "System Engineer", "", "12/2021", "12/2024")


def test_work_history_reads_a_location_in_brackets_and_the_end_of_a_degree_range():
    from jobhunter.answers import education
    text = """EXPERIENCE
Intuit Inc. | AI Engineer (Remote, Mountain View, CA)  May 2026 - Present
- Built an agent.

EDUCATION
Syracuse University  Jan 2025 - Dec 2026
Master of Information, Applied Data Science | GPA: 3.67/4.0
"""
    (job,) = work_history(text)["jobs"]
    assert (job["title"], job["location"], job["current"]) == ("AI Engineer", "Remote, Mountain View, CA", True)
    assert education(text)[0]["end"] == "Dec 2026"  # not "Jan 2025": "currently a student?" and graduation use it
