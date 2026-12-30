"""The commands section 13 says must work."""

from __future__ import annotations

from app.cli import create_admin, seed_demo
from app.extensions import db
from app.models import Role, Shift, User
from app.services.passwords import verify_password
from tests.factories import make_admin

GOOD = "ratchet-finch-dune"


def run(app, command, args=None, prompts=""):
    runner = app.test_cli_runner()
    return runner.invoke(command, args or [], input=prompts)


class TestCreateAdmin:
    def test_it_creates_an_administrator(self, app, db_session):
        result = run(
            app,
            create_admin,
            [
                "--name",
                "Russ",
                "--email",
                "russ@example.test",
                "--whatsapp",
                "+15550100123",
                "--timezone",
                "Europe/London",
            ],
            prompts=f"{GOOD}\n{GOOD}\n",
        )
        assert result.exit_code == 0, result.output

        person = db.session.scalar(db.select(User).where(User.email == "russ@example.test"))
        assert person is not None
        assert person.role == Role.ADMIN.value
        assert person.is_active

    def test_the_password_is_hashed_with_argon2id(self, app, db_session):
        run(
            app,
            create_admin,
            [
                "--name",
                "Russ",
                "--email",
                "russ@example.test",
                "--whatsapp",
                "+15550100123",
                "--timezone",
                "UTC",
            ],
            prompts=f"{GOOD}\n{GOOD}\n",
        )
        person = db.session.scalar(db.select(User).where(User.email == "russ@example.test"))
        assert person.password_hash.startswith("$argon2id$")
        assert verify_password(person.password_hash, GOOD)

    def test_it_never_takes_a_password_argument(self):
        """Section 13: it prompts, and never takes a password argument."""
        names = {param.name for param in create_admin.params}
        assert "password" not in names
        for param in create_admin.params:
            assert "password" not in " ".join(param.opts).lower()

    def test_the_password_is_confirmed(self, app, db_session):
        result = run(
            app,
            create_admin,
            [
                "--name",
                "Russ",
                "--email",
                "russ@example.test",
                "--whatsapp",
                "+15550100123",
                "--timezone",
                "UTC",
            ],
            prompts=f"{GOOD}\nsomething-else-entirely\n{GOOD}\n{GOOD}\n",
        )
        assert result.exit_code == 0, result.output

    def test_a_common_password_is_refused(self, app, db_session):
        """Section 12."""
        result = run(
            app,
            create_admin,
            [
                "--name",
                "Russ",
                "--email",
                "russ@example.test",
                "--whatsapp",
                "+15550100123",
                "--timezone",
                "UTC",
            ],
            prompts="password1234\npassword1234\n",
        )
        assert result.exit_code == 1
        assert db.session.scalar(db.select(User).where(User.email == "russ@example.test")) is None

    def test_a_short_password_is_refused(self, app, db_session):
        result = run(
            app,
            create_admin,
            [
                "--name",
                "Russ",
                "--email",
                "russ@example.test",
                "--whatsapp",
                "+15550100123",
                "--timezone",
                "UTC",
            ],
            prompts="short\nshort\n",
        )
        assert result.exit_code == 1

    def test_a_number_without_a_country_code_is_refused(self, app, db_session):
        result = run(
            app,
            create_admin,
            [
                "--name",
                "Russ",
                "--email",
                "russ@example.test",
                "--whatsapp",
                "0771234567",
                "--timezone",
                "UTC",
            ],
            prompts=f"{GOOD}\n{GOOD}\n",
        )
        assert result.exit_code == 1
        assert b"country code" in result.output.encode()

    def test_an_unknown_time_zone_is_refused(self, app, db_session):
        result = run(
            app,
            create_admin,
            [
                "--name",
                "Russ",
                "--email",
                "russ@example.test",
                "--whatsapp",
                "+15550100123",
                "--timezone",
                "Mars/Olympus",
            ],
            prompts=f"{GOOD}\n{GOOD}\n",
        )
        assert result.exit_code == 1

    def test_a_duplicate_email_is_refused(self, app, db_session):
        make_admin(email="russ@example.test")
        db_session.commit()

        result = run(
            app,
            create_admin,
            [
                "--name",
                "Russ",
                "--email",
                "russ@example.test",
                "--whatsapp",
                "+15550100123",
                "--timezone",
                "UTC",
            ],
            prompts=f"{GOOD}\n{GOOD}\n",
        )
        assert result.exit_code == 1
        assert "already exists" in result.output

    def test_the_email_is_stored_in_lower_case(self, app, db_session):
        run(
            app,
            create_admin,
            [
                "--name",
                "Russ",
                "--email",
                "Russ@Example.Test",
                "--whatsapp",
                "+15550100123",
                "--timezone",
                "UTC",
            ],
            prompts=f"{GOOD}\n{GOOD}\n",
        )
        assert (
            db.session.scalar(db.select(User).where(User.email == "russ@example.test")) is not None
        )


class TestSeedDemo:
    def test_it_adds_demo_people(self, app, db_session):
        result = run(app, seed_demo)
        assert result.exit_code == 0, result.output
        assert db.session.scalar(db.select(db.func.count()).select_from(User)) == 4

    def test_the_demo_members_have_shifts(self, app, db_session):
        run(app, seed_demo)
        assert db.session.scalar(db.select(db.func.count()).select_from(Shift)) > 0

    def test_the_demo_shifts_do_not_overlap(self, app, db_session):
        """The seed must obey the same rules as the form (section 5)."""
        from app.services.shifts import find_overlap

        run(app, seed_demo)
        for person in db.session.scalars(db.select(User)):
            assert find_overlap(list(person.shifts)) is None, person.email

    def test_running_it_twice_changes_nothing(self, app, db_session):
        run(app, seed_demo)
        before = db.session.scalar(db.select(db.func.count()).select_from(User))
        result = run(app, seed_demo)
        after = db.session.scalar(db.select(db.func.count()).select_from(User))
        assert before == after
        assert "already here" in result.output

    def test_it_makes_a_board_to_work_on(self, app, db_session):
        from app.models import Board

        run(app, seed_demo)
        boards = list(db.session.scalars(db.select(Board)))
        assert boards, "a demo database with no board cannot be tried out"
        assert all(board.archived_at is None for board in boards)

    def test_it_makes_a_task_two_people_share(self, app, db_session):
        """The handover is the point of the product, so the seed sets one up."""
        from app.models import Task, TaskAssignee, TaskStatus

        run(app, seed_demo)
        shared = [
            task
            for task in db.session.scalars(db.select(Task))
            if db.session.scalar(
                db.select(db.func.count())
                .select_from(TaskAssignee)
                .where(TaskAssignee.task_id == task.id)
            )
            >= 2
        ]
        assert shared, "nothing to hand over"
        # At least one of them is still waiting to be started, so the
        # handover can be walked through from the beginning.
        assert any(task.status == TaskStatus.TODO.value for task in shared)

    def test_it_shows_the_states_the_board_has_to_draw(self, app, db_session):
        """Locked, paused and overdue all need to be visible in the demo."""
        from datetime import date

        from app.models import Task, TaskStatus, WorkSession

        run(app, seed_demo)
        statuses = {task.status for task in db.session.scalars(db.select(Task))}
        assert TaskStatus.TODO.value in statuses
        assert TaskStatus.IN_PROGRESS.value in statuses, "nothing is locked"
        assert TaskStatus.PAUSED.value in statuses, "nothing is paused"

        # One open session: the locked task. The paused one was closed.
        open_sessions = db.session.scalar(
            db.select(db.func.count())
            .select_from(WorkSession)
            .where(WorkSession.ended_at.is_(None))
        )
        assert open_sessions == 1

        overdue = db.session.scalar(
            db.select(db.func.count()).select_from(Task).where(Task.due_date < date.today())
        )
        assert overdue >= 1, "nothing is overdue"

    def test_there_are_enough_cards_to_make_a_column_scroll(self, app, db_session):
        from app.models import Task, TaskStatus

        run(app, seed_demo)
        todo = db.session.scalar(
            db.select(db.func.count()).select_from(Task).where(Task.status == TaskStatus.TODO.value)
        )
        assert todo >= 8

    def test_the_demo_tasks_belong_to_the_people_they_are_given_to(self, app, db_session):
        """Section 4.1: a member only ever sees what they are assigned."""
        from app.models import Role, User
        from app.services.permissions import visible_tasks

        run(app, seed_demo)
        members = list(db.session.scalars(db.select(User).where(User.role == Role.MEMBER.value)))
        seen = [len(list(db.session.scalars(visible_tasks(person)))) for person in members]
        assert sum(seen) > 0, "no member can see anything"

    def test_running_it_twice_makes_no_second_board(self, app, db_session):
        from app.models import Board, Task

        run(app, seed_demo)
        boards = db.session.scalar(db.select(db.func.count()).select_from(Board))
        tasks = db.session.scalar(db.select(db.func.count()).select_from(Task))
        run(app, seed_demo)
        assert db.session.scalar(db.select(db.func.count()).select_from(Board)) == boards
        assert db.session.scalar(db.select(db.func.count()).select_from(Task)) == tasks

    def test_it_says_how_to_sign_in(self, app, db_session):
        result = run(app, seed_demo)
        assert "admin@example.test" in result.output
        assert "demo-ratchet-finch" in result.output

    def test_it_refuses_to_run_in_production(self, app, db_session, monkeypatch):
        """Section 13."""
        config = app.config["CONFIG_OBJECT"]
        monkeypatch.setattr(config, "is_production", True)

        result = run(app, seed_demo)
        assert result.exit_code == 1
        assert "refuses to run in production" in result.output
        assert db.session.scalar(db.select(db.func.count()).select_from(User)) == 0
