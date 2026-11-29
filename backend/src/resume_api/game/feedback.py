"""Bug reports and feedback from players.

A report is kept in Postgres first, then sent on as an email. Kept, so one
is never lost to a mail problem and so there is something to count: a
player, and everyone together, can only send so many a day.

Nothing a player writes goes anywhere but the body of the email, as plain
text. The subject and the headers are made here, except Reply-To, which is
the address they gave if it is shaped like one.
"""

import logging
from datetime import datetime
from functools import lru_cache
from typing import Annotated, Any, Literal, Protocol
from uuid import UUID

import boto3
import psycopg
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Depends
from pydantic import BaseModel, Field

from resume_api.config import Settings, get_settings
from resume_api.game.db import Database, get_database

log = logging.getLogger(__name__)

Kind = Literal["bug", "feedback", "idea"]
SUBJECT: dict[Kind, str] = {
    "bug": "SideQuest: a bug report",
    "feedback": "SideQuest: feedback",
    "idea": "SideQuest: an idea",
}
# One player in a day, and everyone in a day.
PLAYER_DAILY = 5
EVERYONE_DAILY = 100


class Report(BaseModel):
    kind: Kind
    message: str = Field(min_length=10, max_length=2000)
    email: str | None = Field(
        default=None,
        max_length=254,
        # Shaped like an address, with nothing a mail header could be split on.
        pattern=r"^[^@\s<>,;:\"]+@[^@\s<>,;:\"]+\.[^@\s<>,;:\"]+$",
        description="Where to write back, if the player wants an answer.",
    )
    quest: int | None = Field(default=None, ge=0, le=100000, description="The quest's number.")
    website: str = Field(
        default="",
        max_length=200,
        description="Leave empty. A field people never see; what fills it in is not a person.",
    )


class Reports(Protocol):
    def sent_since(self, moment: datetime, player: UUID) -> tuple[int, int]:
        """How many reports since then: from this player, and from everyone."""
        ...

    def keep(self, report: Report, player: UUID, agent: str) -> None: ...


class PostgresReports:
    def __init__(self, db: Database) -> None:
        self._db = db

    def sent_since(self, moment: datetime, player: UUID) -> tuple[int, int]:
        def work(connection: psycopg.Connection) -> tuple[int, int]:
            row = connection.execute(
                "select count(*) filter (where player_id = %s), count(*) "
                "from feedback where created_at >= %s",
                (player, moment),
            ).fetchone()
            assert row is not None  # noqa: S101 - an aggregate always has a row
            return row[0], row[1]

        return self._db.run(work)

    def keep(self, report: Report, player: UUID, agent: str) -> None:
        self._db.run(
            lambda connection: connection.execute(
                "insert into feedback (player_id, kind, message, email, quest, agent) "
                "values (%s, %s, %s, %s, %s, %s)",
                (player, report.kind, report.message, report.email, report.quest, agent),
            )
        )


def get_reports(db: Annotated[Database, Depends(get_database)]) -> Reports:
    return PostgresReports(db)


def letter(report: Report, player: UUID, agent: str) -> str:
    """The email's body: what they wrote, then what helps to look into it."""
    return "\n".join(
        [
            report.message,
            "",
            "--",
            f"Reply to: {report.email or 'no address given'}",
            f"Quest: {'no. ' + str(report.quest) if report.quest is not None else 'unknown'}",
            f"Player: {player}",
            f"Browser: {agent or 'unknown'}",
        ]
    )


class Mailer(Protocol):
    def send(self, report: Report, player: UUID, agent: str) -> None:
        """Sends the report on. Never raises: the report is already kept."""
        ...


class NoMailer:
    """Where there is nowhere to send to: reports are only kept."""

    def send(self, report: Report, player: UUID, agent: str) -> None:
        return None


class SesMailer:
    def __init__(self, client: Any, sender: str, to: str) -> None:
        self._client = client
        self._sender = sender
        self._to = to

    def send(self, report: Report, player: UUID, agent: str) -> None:
        try:
            self._client.send_email(
                FromEmailAddress=self._sender,
                Destination={"ToAddresses": [self._to]},
                ReplyToAddresses=[report.email] if report.email else [],
                Content={
                    "Simple": {
                        "Subject": {"Data": SUBJECT[report.kind], "Charset": "UTF-8"},
                        "Body": {
                            "Text": {"Data": letter(report, player, agent), "Charset": "UTF-8"}
                        },
                    }
                },
            )
        except BotoCoreError, ClientError:
            log.exception("A report was kept but could not be emailed.")


@lru_cache
def _ses(sender: str, to: str) -> SesMailer:
    return SesMailer(boto3.client("sesv2"), sender, to)


def get_mailer(settings: Annotated[Settings, Depends(get_settings)]) -> Mailer:
    if settings.feedback_to is None:
        return NoMailer()
    return _ses(settings.feedback_from, settings.feedback_to.get_secret_value())
