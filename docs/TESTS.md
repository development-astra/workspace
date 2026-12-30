# The 27 required cases

Section 14 of `docs/BUILD_SPEC.md` names 27 cases that must be covered.
This table says where each one is proved. `tests/unit/test_required_cases.py`
reads both this file and section 14, so a case cannot be dropped from here
without a failing test, and a renamed module cannot rot the map.

A module usually proves more than its own case: the table names the module
that is about that case, not everything that touches it.

| # | Case | Proved in |
|---|---|---|
| 1 | An unassigned member gets 404 everywhere | `tests/integration/test_visibility.py` |
| 2 | A member cannot create, edit, assign or archive through the API | `tests/integration/test_api_permissions.py` |
| 3 | A locked-out assignee reads, and every change returns 409 | `tests/integration/test_handover_start.py` |
| 4 | Two simultaneous starts: one success, one 409 | `tests/integration/test_handover_start.py` |
| 5 | Only the reserved person can start a reserved task | `tests/integration/test_handover_start.py` |
| 6 | A handover missing either note is rejected | `tests/integration/test_handover_notes.py` |
| 7 | A task cannot be handed to someone unassigned | `tests/integration/test_handover_notes.py` |
| 8 | Logging out with notes stores them and hands over | `tests/integration/test_logout.py` |
| 9 | Logging out without notes writes the system note | `tests/integration/test_logout.py` |
| 10 | A complete draft is used; a partial one is included | `tests/integration/test_handover_notes.py` |
| 11 | Three assignees: open to the other two, first to start takes it | `tests/integration/test_handover_notes.py` |
| 12 | One assignee: the task pauses and admins are notified | `tests/integration/test_handover_notes.py` |
| 13 | A later profile change does not alter an old note | `tests/integration/test_handover_notes.py` |
| 14 | One failing task during logout changes nothing | `tests/integration/test_logout.py` |
| 15 | A 22:00 to 06:00 shift ends the next morning | `tests/unit/test_schedule.py` |
| 16 | Shifts are correct across both daylight-saving changes | `tests/unit/test_schedule.py` |
| 17 | Closing the browser does nothing until the shift ends | `tests/integration/test_worker.py` |
| 18 | Two workers together make one note and one set of notifications | `tests/integration/test_worker.py` |
| 19 | After an outage, `ended_at` equals the shift end | `tests/integration/test_worker.py` |
| 20 | An expired lock clears on a read, with the worker stopped | `tests/integration/test_worker.py` |
| 21 | Editing a shift updates open sessions | `tests/integration/test_worker.py` |
| 22 | Release, reassign, remove worker, deactivate each stay valid | `tests/integration/test_handover_admin.py` |
| 23 | The last admin stays; the previous worker waits for their shift | `tests/integration/test_handover_admin.py` |
| 24 | The full story, in a browser | `tests/browser/test_handover_story.py` |
| 25 | The same story using only the keyboard | `tests/browser/test_handover_story.py` |
| 26 | Day, Night and Auto, no flash, the right logo | `tests/browser/test_theme.py` |
| 27 | 375, 768 and 1440 px with no sideways page scroll | `tests/browser/test_responsive.py` |

## The MUSTs

Section 16 also asks that every MUST is met. There are seven in the
specification; two of them are about the words "MUST" and "SHOULD"
themselves and about this very sentence, which leaves five.

| Where | What it asks | Proved in |
|---|---|---|
| Section 1 | The handover works deliberately, on logout, and when a shift ends with the browser closed | Cases 6 to 14 and 17 to 21 |
| Section 4.7 | A session that expires while the worker is down is settled when it returns, and expiry is checked before any read, start or edit | Cases 19 and 20, and `settle_if_due` in `tests/integration/test_handover_start.py` |
| Section 7.3 | Every drag action is also a button in the task panel | `test_every_drag_is_also_a_button` in `tests/integration/test_board_views.py` |
| Section 11 | Files go to Spaces in production | `TestProductionKeepsFilesInSpaces` in `tests/unit/test_config.py` |
| Section 13 | Every listed command works | `TestTheCommandsThatMustWork` in `tests/unit/test_required_cases.py` |

The last two were only partly held before this audit: the app would start
in production with `STORAGE_BACKEND=local`, which is the default, and
nothing checked that the commands section 13 lists are registered at all.
Both now fail loudly. See D107 and D108.

## What is still outstanding for version 1

Section 16 says version 1 is complete when all 27 pass, every MUST is met,
and **an admin and two members have carried out a real handover on the
deployed app**. The first two are done. The third needs a deployment, and
`docs/DEPLOY.md` is the guide for it. Nothing has been deployed: the owner
has not approved creating paid services.
