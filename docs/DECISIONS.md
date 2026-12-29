# Decisions

Choices the build specification does not cover, or leaves open. Section numbers
refer to `docs/BUILD_SPEC.md`. Newest entries at the bottom of each step.

Nothing here may contradict section 4. If a decision would change a section 4
rule, it must be raised with the owner instead of recorded here.

## Step 1 — project, configuration, database, CI, health checks

### D1. The specification file is `docs/BUILD_SPEC.md`

The file arrived in the repository as `docs/ASTRA_BUILD_SPEC.md`. Section 13
(project structure), the `CLAUDE.md` content in section 13, and section 19 step 1
all name it `docs/BUILD_SPEC.md`. Renamed to match, so the paths referenced
throughout the specification resolve. Content is unchanged.

### D2. The repository root is the project root

Section 13 draws the tree under `astra-tasks/`. That is the repository name, not
a subdirectory: section 19 step 1 says to save the specification as
`docs/BUILD_SPEC.md` in the repository, and it already sits at the repository
root. Everything is therefore built at the repository root rather than inside an
`astra-tasks/` subdirectory.

### D3. The whole data model lands in step 1

Section 16 step 1 is "project, configuration, database, CI, health checks", and
CI must prove "a migration from an empty database" and "that models and
migrations match". Section 5 specifies every table completely. Later steps only
add behavior, not tables. Defining all of section 5 now means one initial
migration, and keeps the `CLAUDE.md` rule "never edit a migration that has been
merged" cheap to follow. Any schema change a later step genuinely needs is a new
migration.

### D4. Dependency versions are pinned from a fresh resolve

Section 2 requires exact pins and says to "check the current compatible releases
when you begin". Versions were resolved by installing the stated libraries into
a clean virtual environment on the build date and freezing the result, rather
than copied from memory. `requirements.txt` holds runtime dependencies,
`requirements-dev.txt` installs it and adds the test and lint tools.

### D5. Rate-limit storage is split in two

Section 12 asks for login attempts to be counted by IP and by account in
PostgreSQL, and allows per-process limits if that choice is recorded.

Flask-Limiter cannot do the PostgreSQL half: its `limits` backend supports
memory, Redis, Valkey, Memcached, MongoDB and etcd, and section 2 forbids
Redis. So the two needs are met separately:

- **Login attempts** are counted in PostgreSQL, in
  `app/services/login_attempts.py`, built in step 3 with the login screen.
  These are the counts section 12 names, and they are shared across processes
  and survive a restart.
- **Every other rate limit** uses Flask-Limiter with `memory://`, which counts
  per process. This is the per-process option section 12 permits, recorded
  here. With a small number of web processes it still blunts bulk requests,
  and nothing security-critical depends on it.

### D6. Local PostgreSQL version

`docker-compose.yml` pins the `postgres:18` image, matching what DigitalOcean
Managed Databases offers for new PostgreSQL clusters, so local and production
behave the same. The specification names no version.

### D7. The database URL is normalised in configuration

Section 15 requires `postgres://` and `postgresql://` addresses to be converted
to `postgresql+psycopg://` with SSL settings preserved. This happens once, in
`app/config.py`, so every process (web, worker, migrate job, tests) gets the
same treatment.

## Step 2 — design tokens, frame, logo, three theme modes

### D8. The logo files are placeholders

Section 8.1 expects `astra-logo-night.png` and `astra-logo-day.png`, supplied
by the owner (section 19 step 2). They had not arrived, and the owner asked for
a placeholder so the build could continue.

`tools/make_placeholder_logo.py` generates both variants at the specified
213 by 87, plus a favicon cropped to the star. They are deliberately plain and
carry the words "placeholder logo" so no one mistakes one for the finished
mark. Nothing refers to anything but the two filenames, so replacing them is a
file copy.

`tests/integration/test_frame.py` checks both files are exactly 213 by 87, so a
replacement of the wrong size fails the suite rather than the layout.

The real artwork is still needed before version 1 is complete: test 26 asks for
"the correct logo", and section 8.1 says not to redraw, stretch or recolor the
star.

### D9. Manrope ships as Latin and Latin Extended only

Section 8.4 asks for Manrope self-hosted as WOFF2 with its license. The
variable font (weights 400 to 800) is included for the Latin and Latin
Extended ranges, about 40 KB in total. Greek, Cyrillic and Vietnamese exist
upstream and are not shipped.

Each `@font-face` carries its `unicode-range`, so a browser downloads a file
only when the page needs those characters. Adding a subset later means dropping
the file in and adding one rule. `OFL.txt` ships beside the fonts.

### D10. Icons are inlined, not linked

Section 2 requires Lucide SVGs for the icons actually used, stored in the
repository. They are inlined into the HTML by `app/icons.py` rather than
referenced with `<img>` or a sprite, for two reasons: they inherit
`currentColor`, so one file serves both themes, and the Content-Security-Policy
needs no additional source. Icons are `aria-hidden` by default, since the text
beside them carries the meaning (section 8.6).

### D11. Placeholder screens until each step builds its own

Step 2 delivers the frame, but the screens inside it belong to later steps. The
navigation would otherwise point at dead links. `app/shell.py` serves one
placeholder per section, each naming the step that replaces it.

These are not the half-finished controls section 18 warns against: every one is
a screen the specification requires, and each is replaced by its real blueprint
at its own step.

### D12. The theme cookie is readable by JavaScript

The before-paint script in `<head>` must know the theme before any stylesheet
applies, and the only thing it can read that early is a cookie. So the
`astra_theme` cookie is not `HttpOnly`. It holds one of three display values
and nothing identifying, and it is not a credential: the session cookie remains
`HttpOnly`, `Secure` and `SameSite=Lax` as section 12 requires.

### D13. `auto` is rendered as day on the server, then corrected before paint

The server cannot know a device's colour scheme, and section 8.5 forbids a
flash of the wrong theme. The markup is rendered with the day palette, and the
`<head>` script resolves `auto` through `prefers-color-scheme` and sets
`data-theme` while the document is still parsing — before the first paint and
before any stylesheet applies.

`tests/browser/test_theme.py` proves it: the theme attribute is already correct
at `readyState === 'interactive'`, and the inline script sits before the
stylesheet links in `<head>`.

### D14. The theme control is a radio group, not a toggle

There are three choices, so a two-state switch cannot represent them. Each
option is a `role="radio"` with its own text label and `aria-checked`, and the
selected one is filled and bordered rather than merely tinted, so the state is
never carried by colour alone (section 8.6).
