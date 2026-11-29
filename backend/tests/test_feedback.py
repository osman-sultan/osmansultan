"""Reports from players: kept, counted, and emailed on."""

from datetime import datetime
from uuid import UUID

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient

from resume_api.game.feedback import (
    EVERYONE_DAILY,
    PLAYER_DAILY,
    Report,
    SesMailer,
    get_mailer,
    get_reports,
    letter,
)
from resume_api.main import app

ME = UUID("7f1c1d0e-5a52-4f0b-9d5e-0c6c2c1f4a11")
SITE = {"Origin": "https://sidequest.osmansultan.xyz"}
REPORT = {"kind": "bug", "message": "The clue note did not turn over.", "quest": 4}


class FakeReports:
    def __init__(self) -> None:
        self.kept: list[tuple[Report, UUID, str]] = []
        self.others = 0

    def sent_since(self, moment: datetime, player: UUID) -> tuple[int, int]:
        mine = sum(1 for _, who, _ in self.kept if who == player)
        return mine, len(self.kept) + self.others

    def keep(self, report: Report, player: UUID, agent: str) -> None:
        self.kept.append((report, player, agent))


class FakeMailer:
    def __init__(self) -> None:
        self.sent: list[Report] = []

    def send(self, report: Report, player: UUID, agent: str) -> None:
        self.sent.append(report)


@pytest.fixture
def reports(client: TestClient) -> FakeReports:
    fake = FakeReports()
    app.dependency_overrides[get_reports] = lambda: fake
    return fake


@pytest.fixture
def mailer(client: TestClient) -> FakeMailer:
    fake = FakeMailer()
    app.dependency_overrides[get_mailer] = lambda: fake
    return fake


def send(client: TestClient, body: dict, headers: dict | None = None):
    return client.post(
        "/game/feedback",
        json=body,
        headers={"X-Player-Id": str(ME), "User-Agent": "TestBrowser/1.0"} | (headers or SITE),
    )


def test_a_report_is_kept_and_emailed(
    client: TestClient, reports: FakeReports, mailer: FakeMailer
) -> None:
    sent = send(client, REPORT | {"message": "  The clue note did not turn over.  "})

    assert sent.status_code == 204
    report, who, agent = reports.kept[0]
    assert (report.kind, report.message, report.quest) == (
        "bug",
        "The clue note did not turn over.",
        4,
    )
    assert (who, agent) == (ME, "TestBrowser/1.0")
    assert mailer.sent == [report]


@pytest.mark.parametrize(
    "body",
    [
        REPORT | {"message": "too short"},
        REPORT | {"message": "x" * 2001},
        REPORT | {"kind": "spam"},
        REPORT | {"email": "not an address"},
        REPORT | {"email": "a@b.co\nBcc: everyone@example.com"},
        REPORT | {"email": "Name <a@b.co>"},
    ],
)
def test_a_report_that_is_not_one_is_refused(
    client: TestClient, reports: FakeReports, mailer: FakeMailer, body: dict
) -> None:
    assert send(client, body).status_code == 422
    assert reports.kept == []
    assert mailer.sent == []


def test_a_report_from_another_site_is_refused(
    client: TestClient, reports: FakeReports, mailer: FakeMailer
) -> None:
    assert send(client, REPORT, {"Origin": "https://evil.example"}).status_code == 403
    assert reports.kept == []


def test_what_fills_in_the_hidden_field_is_told_nothing_and_dropped(
    client: TestClient, reports: FakeReports, mailer: FakeMailer
) -> None:
    assert send(client, REPORT | {"website": "https://spam.example"}).status_code == 204
    assert reports.kept == []
    assert mailer.sent == []


def test_a_player_can_only_send_so_many_a_day(
    client: TestClient, reports: FakeReports, mailer: FakeMailer
) -> None:
    for _ in range(PLAYER_DAILY):
        assert send(client, REPORT).status_code == 204

    assert send(client, REPORT).status_code == 429
    assert len(mailer.sent) == PLAYER_DAILY


def test_everyone_together_can_only_send_so_many_a_day(
    client: TestClient, reports: FakeReports, mailer: FakeMailer
) -> None:
    reports.others = EVERYONE_DAILY

    assert send(client, REPORT).status_code == 429
    assert mailer.sent == []


def test_the_email_carries_their_words_only_in_its_body() -> None:
    class Ses:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def send_email(self, **call: object) -> None:
            self.calls.append(call)

    ses = Ses()
    report = Report(kind="idea", message="Subject: hello\nA longer idea.", email="me@example.com")

    SesMailer(ses, "SideQuest <game@example.com>", "owner@example.com").send(report, ME, "Agent")

    call = ses.calls[0]
    assert call["FromEmailAddress"] == "SideQuest <game@example.com>"
    assert call["Destination"] == {"ToAddresses": ["owner@example.com"]}
    assert call["ReplyToAddresses"] == ["me@example.com"]
    simple = call["Content"]["Simple"]
    assert simple["Subject"]["Data"] == "SideQuest: an idea"
    assert simple["Body"] == {"Text": {"Data": letter(report, ME, "Agent"), "Charset": "UTF-8"}}
    assert "Html" not in simple["Body"]


def test_a_mail_failure_does_not_lose_the_report(client: TestClient, reports: FakeReports) -> None:
    class Broken:
        def send_email(self, **call: object) -> None:
            raise ClientError({"Error": {"Code": "MessageRejected", "Message": "no"}}, "SendEmail")

    app.dependency_overrides[get_mailer] = lambda: SesMailer(Broken(), "a@example.com", "b@x.co")

    assert send(client, REPORT).status_code == 204
    assert len(reports.kept) == 1
