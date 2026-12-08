"""Request and response shapes (validated by pydantic)."""

from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class PollCreate(BaseModel):
    question: str = Field(min_length=3, max_length=200)
    options: list[str] = Field(min_length=2, max_length=6)

    @field_validator("question")
    @classmethod
    def strip_question(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 3:
            raise ValueError("question is too short")
        return value

    @field_validator("options")
    @classmethod
    def clean_options(cls, values: list[str]) -> list[str]:
        cleaned = [" ".join(v.split()) for v in values]
        if any(not v or len(v) > 80 for v in cleaned):
            raise ValueError("every option needs 1-80 characters")
        if len({v.lower() for v in cleaned}) != len(cleaned):
            raise ValueError("options must be different from each other")
        return cleaned


class VoteIn(BaseModel):
    option_id: int
    # A random id the browser keeps in localStorage: one vote per browser per poll.
    voter_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class OptionOut(BaseModel):
    id: int
    label: str
    votes: int


class PollSummary(BaseModel):
    id: int
    question: str
    closed: bool
    created_at: datetime
    total_votes: int


class PollOut(PollSummary):
    options: list[OptionOut]
