# Deploying Astra Tasks

For whoever puts Astra Tasks live and keeps it running. It follows
specification section 15; where this guide and the specification disagree, the
specification wins.

Everything here creates **paid** DigitalOcean services: an App Platform app, a
managed PostgreSQL cluster and a Spaces bucket. Nothing in this repository
creates them for you.

DigitalOcean changes plans, slugs and options. The specification was checked
against their documentation on 29 December 2026. **Check it again before the
first deployment**, in particular the instance size slugs and the list of
Python versions the buildpack supports.

## What runs

| Component | Type | Job |
|---|---|---|
| `web` | Service | Flask through Gunicorn |
| `handover` | Worker | The background handover sweep (section 10) |
| `migrate` | Job, `PRE_DEPLOY` | Database migrations before each release |
| `db` | Managed PostgreSQL | All data |
| Spaces bucket | Separate product | Uploaded files |

`.do/app.yaml` describes the first four. The bucket is created separately and
reached through the environment variables below.

The `handover` worker is a process of its own. It is never started inside
Gunicorn, and the app is wrong without it: shifts that end while every browser
is closed are swept by this process.

## Values to replace in `.do/app.yaml`

| Placeholder | Where it comes from |
|---|---|
| `REGION` | The App Platform region closest to the team, e.g. `lon` |
| `OWNER/REPO` | Your private GitHub repository, in three places |
| `CLUSTER_NAME` | The name of the managed PostgreSQL cluster you create in step 2 |
| `DB_NAME` | The database inside that cluster, e.g. `astra_tasks` |
| `DB_USER` | The user that owns it, e.g. `astra` |
| `SPACES_REGION` | The bucket's region, e.g. `lon1` |
| `SPACES_ENDPOINT` | The bucket's endpoint, e.g. `https://lon1.digitaloceanspaces.com` |
| `SPACES_BUCKET` | The bucket's name |

Three values are **not** in the file and never go into Git:

| Secret | What it is |
|---|---|
| `SECRET_KEY` | A long random string. Changing it signs everyone out: sessions and the CSRF token on every open form are signed with it. |
| `SPACES_KEY` | The access key for the bucket |
| `SPACES_SECRET` | Its secret |

Add all three in the control panel as **encrypted** values, scoped to the whole
app so the web service, the worker and the migrate job all see them.

Generate a secret key with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

## First deployment

### 1. The repository

Create a **private** GitHub repository, push the code, and protect `main`:
require the CI workflow to pass and forbid force pushes.

`deploy_on_push` releases every push to `main` and does **not** wait for
GitHub's checks. Branch protection is what keeps a red build off the app.

### 2. The database

Create a managed PostgreSQL cluster in the region closest to the team, then a
database and a user inside it. Use a **managed** cluster, not a development
database: section 4's locking rules depend on real PostgreSQL behaviour and on
the data surviving.

Make sure the user can create tables in its schema; the migrate job does
nothing else.

Put the cluster's name, database and user into `.do/app.yaml` as `CLUSTER_NAME`,
`DB_NAME` and `DB_USER`.

### 3. The bucket

Create a **private** Spaces bucket and an access key limited to it. Files are
never public: the app serves `/attachments/<id>`, checks who is asking, and
signs a link that lasts five minutes.

Put the region, endpoint and bucket name into `.do/app.yaml`, and keep the key
and secret for step 5.

### 4. Create the app

Connect GitHub to DigitalOcean, then create the app from `.do/app.yaml`:

```bash
doctl apps create --spec .do/app.yaml
```

The control panel can import the same file. Either way, check that the app has
one service, one worker, one `PRE_DEPLOY` job and one production database
before you deploy.

### 5. Secrets, then deploy

Add `SECRET_KEY`, `SPACES_KEY` and `SPACES_SECRET` as encrypted app-level
values, then deploy.

The app refuses to start if any required variable is missing, so a missing
secret shows up as a failed deployment rather than a half-configured app.

### 6. Allow the app on the database

Add the app as a trusted source on the database cluster, so nothing else can
reach it.

### 7. The first admin

Open the `web` component's console and run:

```bash
flask --app wsgi create-admin
```

It prompts for the password; it never takes one as an argument, so the password
stays out of the shell history and out of the logs.

### 8. The domain

Add the custom domain, wait for the certificate, then set `APP_BASE_URL` to the
final address and redeploy. Links in invitations and notifications are built
from it, so an address left as the default `ondigitalocean.app` one will send
people to the wrong host.

### 9. Check the proxy count

Section 12 requires that forwarded headers are trusted for exactly the number
of proxies actually in front of the app, and that the check happens on the
deployed app. App Platform puts **one** proxy in front, which is why
`TRUSTED_PROXY_COUNT` is `1`.

Prove both directions from a machine whose public address you know:

1. Fail a login on purpose, with a real email address and a wrong password.
2. In the `db` console, read the address it recorded:

   ```sql
   SELECT scope, scope_key, created_at FROM login_attempts
   WHERE scope = 'address' ORDER BY created_at DESC LIMIT 5;
   ```

   It must be **your** public address. The address of a proxy, or a private
   `10.x` one, means the count is too low.

3. Fail another login, this time sending a forged header. The form is CSRF
   protected, so pick the token up first and send it back with the cookie:

   ```bash
   jar=$(mktemp)
   token=$(curl -s -c "$jar" https://YOUR-DOMAIN/login \
     | grep -o 'name="csrf_token"[^>]*value="[^"]*"' | sed 's/.*value="//; s/"$//')
   curl -s -o /dev/null -b "$jar" -X POST https://YOUR-DOMAIN/login \
     -H 'X-Forwarded-For: 203.0.113.9' \
     --form-string "csrf_token=$token" \
     --form-string 'email=someone@example.com' \
     --form-string 'password=wrong'
   ```

   Run the query again. The newest row must still show **your** address. If it
   shows `203.0.113.9`, the count is too high and anyone can spoof their way
   past the per-address login limit.

Afterwards, delete the rows you made:

```sql
DELETE FROM login_attempts WHERE scope = 'address';
```

### 10. Test the real thing

With an admin and two members:

- **Logout handover.** A member starts a shared task, logs out, and leaves a
  note. The other member sees it waiting.
- **A short shift.** Give a member a shift that ends in a few minutes, have
  them start a task and close the browser. The `handover` worker must hand the
  task over at the end of the shift, with the browser shut.
- **A file after a redeploy.** Upload a file, deploy again, and open the file.
  It must still be there: the local disk is temporary, so this is what proves
  uploads are really going to Spaces.
- **Both themes.** Day and Night, and no flash of the wrong one on load.

### 11. Backups

Confirm the cluster's backups are on, and **practise restoring one** into a
throwaway cluster before you need it. A backup nobody has restored is not a
backup.

## Releases after the first

A push to `main` runs the `migrate` job, then replaces the web service and the
worker.

Old and new code overlap during a release, so a migration must suit both:

- Add a column, deploy, then start writing to it.
- Remove an old column in a **later** release, once nothing reads it.
- Never edit a migration that has been merged. Add a new one.

To undo a bad release, use App Platform's rollback. **It does not undo database
migrations**, so a migration that drops something is not reversible by rolling
back the code.

## Things that will bite

- **The local disk is temporary** and limited to 4 GiB, and volumes are not
  supported. `STORAGE_BACKEND` must be `spaces` in production; `local` loses
  every uploaded file at the next release. The app refuses to start on
  anything but `spaces` in production rather than lose files quietly, so a
  release that gets this wrong fails at once instead of weeks later.
- **Never migrate in the build command.** The database may not be reachable
  during the build. That is what the `PRE_DEPLOY` job is for.
- **Gunicorn needs `--worker-tmp-dir /dev/shm`** on App Platform. It is in the
  run command, not in `gunicorn.conf.py`, because that is where App Platform
  expects it.
- **Connections are finite.** The SQLAlchemy pool is 5 with 5 overflow and
  `pool_pre_ping` on, so the web service, the worker and the job all fit inside
  the managed database's limit. Raising `instance_count` or `WEB_CONCURRENCY`
  raises the number of connections with it.
- **The Python version** comes from `.python-version`. The buildpack's list of
  supported versions changes; check it before pinning a new one.
- **If email is added later**, use a provider's HTTPS API, not SMTP (section
  15). Outbound SMTP is commonly blocked, and a port that may or may not be
  open is a poor thing to hang invitations on.

## Health checks

| Path | Answers |
|---|---|
| `/healthz` | The process is alive. Never touches the database. |
| `/readyz` | The process is alive **and** the database answers. |

App Platform's health check uses `/readyz`, so an instance that has lost the
database is taken out of rotation instead of serving errors.
