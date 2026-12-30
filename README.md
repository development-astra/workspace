# Astra Tasks

A task board for a team that works in shifts. When a member starts a shared
task it locks for everyone else assigned to it; if they cannot finish, it
passes to another assignee with a note on what is done and what is not.

`docs/BUILD_SPEC.md` is the source of truth. Section 4 is the authority on task
rules. Choices the specification does not cover are recorded in
`docs/DECISIONS.md`.

## Running it locally

Requires Python 3.13 and Docker.

```bash
docker compose up -d db                       # local PostgreSQL
python -m venv .venv && . .venv/bin/activate  # Windows: .venv\Scripts\activate
python -m pip install -r requirements-dev.txt
cp .env.example .env                          # then fill SECRET_KEY
flask --app wsgi db upgrade
flask --app wsgi create-admin                 # prompts; never takes a password argument
flask --app wsgi run --debug
```

To try it out rather than start from nothing, `flask --app wsgi seed-demo`
adds an admin, three members with shifts, and a board whose first task is
shared by two people, so there is something to hand over. It refuses to run in
production.

The background handover worker runs as its own process:

```bash
flask --app wsgi worker
```

## Checks

```bash
pytest           # needs PostgreSQL; never runs on SQLite
ruff check .
ruff format --check .
```

Create the test database once:

```bash
docker exec astra-tasks-db psql -U astra -d astra_tasks \
  -c 'CREATE DATABASE astra_tasks_test OWNER astra;'
```

## Deploying

Production runs on DigitalOcean App Platform: a web service, a `handover`
worker, a `PRE_DEPLOY` migration job, a managed PostgreSQL cluster and a
private Spaces bucket.

`.do/app.yaml` describes the app; `docs/DEPLOY.md` is the guide, from the first
deployment to what to check afterwards. All of it costs money, and nothing in
this repository creates a paid service on its own.
