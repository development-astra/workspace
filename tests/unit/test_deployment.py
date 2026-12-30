"""The deployment manifest and the guide (specification section 15).

`.do/app.yaml` is the only description of what runs in production, and nothing
in a test run touches App Platform, so the manifest can drift away from the
code without anyone noticing until a deployment fails. These tests pin it to
the code it describes: the run commands to the commands that exist, the health
check to a real route, the environment variables to the ones the production
configuration insists on, and the placeholders to the guide that explains them.
"""

from __future__ import annotations

import pathlib
import re

import pytest
import yaml

from app.config import REQUIRED_FOR_SPACES, REQUIRED_IN_PRODUCTION

ROOT = pathlib.Path(__file__).resolve().parents[2]
SPEC_FILE = ROOT / ".do" / "app.yaml"
GUIDE = ROOT / "docs" / "DEPLOY.md"

#: Section 12: these are added in the control panel, never committed.
SECRETS = ("SECRET_KEY", "SPACES_KEY", "SPACES_SECRET")


@pytest.fixture(scope="module")
def spec() -> dict:
    assert SPEC_FILE.is_file(), "Section 15: the app is created from .do/app.yaml"
    return yaml.safe_load(SPEC_FILE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def guide() -> str:
    assert GUIDE.is_file(), "Section 15: the first deployment is written down in docs/DEPLOY.md"
    return GUIDE.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def prose(guide) -> str:
    """The guide with its emphasis and line wrapping taken out.

    Markdown breaks a sentence across lines and puts ``**`` in the middle of
    it, so a test that looks for a phrase would otherwise fail the next time
    somebody rewraps a paragraph.
    """
    return re.sub(r"\s+", " ", guide.replace("**", "").replace("`", ""))


@pytest.fixture(scope="module")
def first_deployment(guide) -> str:
    """Only the numbered walkthrough, so order means something."""
    start = guide.index("## First deployment")
    end = guide.index("## Releases after the first")
    return guide[start:end]


def components(spec: dict) -> list[dict]:
    """Every component that runs code, whatever kind it is."""
    return [
        *spec.get("services", []),
        *spec.get("workers", []),
        *spec.get("jobs", []),
    ]


def env_of(spec: dict) -> dict[str, str]:
    return {entry["key"]: entry.get("value", "") for entry in spec.get("envs", [])}


class TestTheFourThingsThatRun:
    """Section 15's table, component by component."""

    def test_the_web_service_is_flask_through_gunicorn(self, spec):
        (web,) = spec["services"]
        assert web["name"] == "web"
        assert web["run_command"].startswith("gunicorn ")
        assert "wsgi:app" in web["run_command"]

    def test_gunicorn_gets_the_temporary_directory_app_platform_needs(self, spec):
        (web,) = spec["services"]
        assert "--worker-tmp-dir /dev/shm" in web["run_command"]

    def test_the_gunicorn_configuration_it_names_exists(self, spec):
        (web,) = spec["services"]
        match = re.search(r"--config (\S+)", web["run_command"])
        assert match, "the run command names a Gunicorn configuration file"
        assert (ROOT / match.group(1)).is_file()

    def test_the_worker_is_its_own_process(self, spec):
        (worker,) = spec["workers"]
        assert worker["name"] == "handover"
        assert worker["run_command"] == "flask --app wsgi worker"

    def test_the_worker_is_given_time_to_finish_a_session(self, spec):
        (worker,) = spec["workers"]
        # Section 10: the stop flag is read between sessions, so a worker that
        # is cut off mid-pass leaves a transaction to roll back.
        assert worker["termination"]["grace_period_seconds"] >= 30

    def test_migrations_run_before_each_release(self, spec):
        (job,) = spec["jobs"]
        assert job["name"] == "migrate"
        assert job["kind"] == "PRE_DEPLOY"
        assert job["run_command"] == "flask --app wsgi db upgrade"

    def test_the_database_is_a_production_postgresql_cluster(self, spec):
        (database,) = spec["databases"]
        assert database["name"] == "db"
        assert database["engine"] == "PG"
        # Section 15: a development database is not for live data.
        assert database["production"] is True
        assert database["cluster_name"]

    def test_the_database_name_matches_the_address_handed_to_the_app(self, spec):
        (database,) = spec["databases"]
        expected = "${" + database["name"] + ".DATABASE_URL}"
        assert env_of(spec)["DATABASE_URL"] == expected


class TestNothingMigratesInTheBuild:
    """Section 15: the database may not be reachable during the build."""

    def test_no_component_migrates_in_its_build_command(self, spec):
        for component in components(spec):
            build = component.get("build_command", "")
            assert "db upgrade" not in build
            assert "alembic" not in build

    def test_only_the_pre_deploy_job_migrates(self, spec):
        migrating = [c for c in components(spec) if "db upgrade" in c.get("run_command", "")]
        assert [c["name"] for c in migrating] == ["migrate"]


class TestTheHealthCheck:
    def test_the_web_service_is_checked_on_a_path_the_app_serves(self, spec, app):
        (web,) = spec["services"]
        path = web["health_check"]["http_path"]
        served = {rule.rule for rule in app.url_map.iter_rules()}
        assert path in served, f"{path} is not a route"

    def test_it_is_the_one_that_asks_the_database(self, spec):
        (web,) = spec["services"]
        # /healthz never touches the database, so an instance that has lost it
        # would stay in rotation and serve errors.
        assert web["health_check"]["http_path"] == "/readyz"

    def test_it_waits_for_the_process_to_start(self, spec):
        (web,) = spec["services"]
        assert web["health_check"].get("initial_delay_seconds", 0) >= 5


class TestTheEnvironment:
    def test_it_says_this_is_production(self, spec):
        assert env_of(spec)["APP_ENV"] == "production"

    def test_every_variable_production_insists_on_is_there(self, spec):
        env = env_of(spec)
        missing = [
            name for name in REQUIRED_IN_PRODUCTION if name not in env and name not in SECRETS
        ]
        assert not missing, f"the app refuses to start without {missing}"

    def test_files_go_to_spaces(self, spec):
        # The local disk is temporary: files on it are lost at the next release.
        assert env_of(spec)["STORAGE_BACKEND"] == "spaces"

    def test_spaces_needs_more_than_the_manifest_can_hold(self, spec):
        env = env_of(spec)
        missing = [name for name in REQUIRED_FOR_SPACES if name not in env and name not in SECRETS]
        assert not missing, f"STORAGE_BACKEND is spaces but {missing} is never set"

    def test_the_base_address_comes_from_the_platform(self, spec):
        assert env_of(spec)["APP_BASE_URL"] == "${APP_URL}"

    def test_the_off_shift_limit_is_the_one_in_the_specification(self, spec):
        # Section 4.6 and assumption A6.
        assert env_of(spec)["OFF_SHIFT_LIMIT_HOURS"] == "4"

    def test_exactly_one_proxy_is_trusted(self, spec):
        # Section 12: App Platform puts one proxy in front of the app. Trusting
        # more lets a caller forge the address the login limits are counted by.
        assert env_of(spec)["TRUSTED_PROXY_COUNT"] == "1"

    def test_the_app_reads_that_count_the_same_way(self):
        from app.config import Config

        config = Config(
            overrides={
                "APP_ENV": "production",
                "SECRET_KEY": "x" * 32,
                "DATABASE_URL": "postgresql://user:pw@db.example.test/astra",
                "APP_BASE_URL": "https://tasks.example.test",
                "STORAGE_BACKEND": "spaces",
                "SPACES_REGION": "fra1",
                "SPACES_ENDPOINT": "https://fra1.digitaloceanspaces.com",
                "SPACES_BUCKET": "astra-tasks",
                "SPACES_KEY": "key",
                "SPACES_SECRET": "secret",
            }
        )
        assert config.TRUSTED_PROXY_COUNT == 1

    def test_everything_is_scoped_to_run_time(self, spec):
        # Nothing here is needed to build, and a build-time value is readable
        # in the build log.
        for entry in spec["envs"]:
            assert entry["scope"] == "RUN_TIME", entry["key"]


class TestNoSecretIsCommitted:
    """Section 12: secrets never enter Git."""

    def test_the_three_encrypted_values_are_absent(self, spec):
        env = env_of(spec)
        for name in SECRETS:
            assert name not in env, f"{name} belongs in the control panel, not in the repository"

    def test_the_file_carries_no_credential_shaped_value(self, spec):
        text = SPEC_FILE.read_text(encoding="utf-8")
        assert not re.search(r"(?i)(password|secret|token|api[_-]?key)\s*[:=]\s*\S", text)

    def test_the_guide_says_where_they_go_instead(self, guide):
        for name in SECRETS:
            assert name in guide
        assert "encrypted" in guide.lower()


class TestEveryComponentIsPinnedDown:
    def test_each_one_builds_from_the_same_private_repository(self, spec):
        repos = {c["github"]["repo"] for c in components(spec)}
        assert len(repos) == 1, "web, worker and job must deploy the same code"

    def test_each_one_follows_main(self, spec):
        for component in components(spec):
            assert component["github"]["branch"] == "main"
            assert component["github"]["deploy_on_push"] is True

    def test_the_guide_insists_main_is_protected(self, guide):
        # deploy_on_push does not wait for GitHub's checks, so branch
        # protection is the only thing keeping a red build off the app.
        assert "protect" in guide.lower()
        assert "deploy_on_push" in guide

    def test_each_one_has_a_size_and_a_count(self, spec):
        for component in components(spec):
            assert component["instance_size_slug"]
            assert component["instance_count"] >= 1

    def test_each_one_uses_the_python_buildpack(self, spec):
        for component in components(spec):
            assert component["environment_slug"] == "python"

    def test_the_python_version_is_written_down(self):
        # The buildpack reads .python-version; without it the platform picks.
        version = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
        assert version.startswith("3.")

    def test_gunicorn_is_a_runtime_dependency(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        assert re.search(r"(?m)^gunicorn==", requirements)


class TestFailedDeploymentsAreNoticed:
    def test_the_alerts_section_asks_to_be_told(self, spec):
        rules = {alert["rule"] for alert in spec["alerts"]}
        assert "DEPLOYMENT_FAILED" in rules


class TestTheGuide:
    """docs/DEPLOY.md is what somebody follows at two in the morning."""

    def test_every_placeholder_is_explained(self, spec, guide):
        text = SPEC_FILE.read_text(encoding="utf-8")
        # Capitalised words standing where a value goes, e.g. "region: REGION".
        # The field's own name is skipped: "key: APP_ENV" names a variable.
        named = ("key", "kind", "scope", "engine", "rule")
        placeholders = {
            value
            for field, value in re.findall(
                r"(?m)(\w+):\s*([A-Z][A-Z_]{3,}(?:/[A-Z]+)?)\s*[,}\n]", text
            )
            if field not in named
        }
        placeholders -= {"RUN_TIME", "PRE_DEPLOY", "DEPLOYMENT_FAILED", "DOMAIN_FAILED", "PG"}
        assert placeholders, "the manifest is expected to carry placeholders"
        missing = sorted(name for name in placeholders if name not in guide)
        assert not missing, f"docs/DEPLOY.md never says what to put in {missing}"

    def test_it_covers_the_first_deployment_in_order(self, first_deployment):
        steps = [
            "private** GitHub repository",
            "managed PostgreSQL cluster",
            "private** Spaces bucket",
            "doctl apps create",
            "trusted source",
            "create-admin",
            "custom domain",
            "backups",
        ]
        found = [first_deployment.find(step) for step in steps]
        assert all(where >= 0 for where in found), [
            step for step, where in zip(steps, found, strict=True) if where < 0
        ]
        assert found == sorted(found), "the steps are out of order"

    def test_it_carries_the_proxy_check_that_only_the_live_app_can_answer(self, guide):
        # Section 12: "Check this on the deployed app."
        assert "TRUSTED_PROXY_COUNT" in guide
        assert "X-Forwarded-For" in guide
        assert "login_attempts" in guide

    def test_it_says_rollback_leaves_the_database_alone(self, prose):
        assert "rollback" in prose.lower()
        assert re.search(r"(?i)does not undo database migrations", prose)

    def test_it_repeats_the_rule_about_overlapping_releases(self, prose):
        assert re.search(r"(?i)add a column", prose)
        assert re.search(r"(?i)in a later release", prose)

    def test_it_names_both_health_checks(self, guide):
        assert "/healthz" in guide
        assert "/readyz" in guide

    def test_it_warns_that_the_local_disk_is_temporary(self, prose):
        assert re.search(r"(?i)local disk is temporary", prose)

    def test_it_tells_the_reader_to_check_the_platform_again(self, prose):
        # Section 15: plans and options change.
        assert re.search(r"(?i)check it again before the first deployment", prose)

    def test_it_does_not_hand_out_a_secret(self, guide):
        assert not re.search(r"(?i)secret_key\s*[:=]\s*[\w\-]{8,}", guide)
