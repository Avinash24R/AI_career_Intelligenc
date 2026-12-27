"""Contracts between agents. Model output is validated against these; list
sizes and string lengths are capped so one bad reply cannot grow without limit."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class Source(Model):
    id: str
    url: str
    title: str = ""
    text: str = ""
    kind: Literal["job", "page", "snippet"] = "snippet"
    suspicious: bool = False


class JobLead(Model):
    company: str = Field(max_length=100)
    title: str = Field(max_length=150)
    location: str = Field(default="", max_length=100)
    url: str = Field(max_length=600)


class JobList(Model):
    jobs: list[JobLead] = Field(default_factory=list, max_length=40)


class CompanyLead(Model):
    company: str = Field(max_length=100)
    url: str = Field(max_length=600)
    why: str = Field(default="", max_length=300)


class CompanyList(Model):
    companies: list[CompanyLead] = Field(default_factory=list, max_length=30)


Category = Literal["A_public_challenge", "B_job_requirement", "C_inferred", "D_insufficient"]
Topic = Literal["cost", "latency", "model_routing", "caching", "rate_limiting", "token_budgets",
                "multi_tenancy", "concurrency", "scalability", "observability", "reliability",
                "provider_dependency", "rag_documents", "backend", "other"]


class Finding(Model):
    claim: str = Field(max_length=300)
    topic: Topic = "other"
    category: Category = "C_inferred"
    source_id: str = ""
    quote: str = Field(default="", max_length=300)

    @field_validator("topic", mode="before")
    @classmethod
    def _topic(cls, value):
        return value if value in Topic.__args__ else "other"


class CompanyProject(Model):
    name: str = Field(max_length=120)
    summary: str = Field(default="", max_length=300)
    source_id: str = ""


class Research(Model):
    company_summary: str = Field(default="", max_length=800)
    uses_llms: bool = False
    stack: list[str] = Field(default_factory=list, max_length=20)
    offerings: list[str] = Field(default_factory=list, max_length=12)
    projects: list[CompanyProject] = Field(default_factory=list, max_length=10)
    findings: list[Finding] = Field(default_factory=list, max_length=12)
    missing_information: list[str] = Field(default_factory=list, max_length=8)


class ProjectMatch(Model):
    project: str
    features: list[str] = Field(default_factory=list, max_length=8)
    matched_need: str = Field(default="", max_length=400)
    value_to_demonstrate: str = Field(default="", max_length=400)


class MatchJudgement(Model):
    technical_alignment: int = 0      # 0-30
    ai_infra_relevance: int = 0       # 0-25
    capability_alignment: int = 0     # 0-20
    role_compatibility: int = 0       # 0-15
    company_builds: str = Field(default="", max_length=500)
    team_appears_to_need: str = Field(default="", max_length=500)
    matches: list[ProjectMatch] = Field(default_factory=list, max_length=4)
    missing_skills: list[str] = Field(default_factory=list, max_length=12)


class Pitch(Model):
    subject: str = Field(max_length=150)
    email: str = Field(max_length=2500)
    linkedin_note: str = Field(max_length=600)
    linkedin_followup: str = Field(max_length=1200)


class Contact(Model):
    name: str = Field(max_length=100)
    position: str = Field(max_length=150)
    url: str = Field(max_length=600)
    reason: str = Field(default="", max_length=300)
    approach: str = Field(default="", max_length=300)


class ContactList(Model):
    contacts: list[Contact] = Field(default_factory=list, max_length=8)


class Replacement(Model):
    index: int
    new_text: str = Field(max_length=900)


class ResumePlan(Model):
    replacements: list[Replacement] = Field(default_factory=list, max_length=25)
    keywords_added: list[str] = Field(default_factory=list, max_length=25)
    claims_to_verify: list[str] = Field(default_factory=list, max_length=15)
