# Task: match the board layout to the reference screenshot

Restyle the Astra Tasks app so its frame and board screen follow the layout in `docs/reference/board-layout.png`. Open and study that image before writing any code. Ignore the tablet, stylus and grey backdrop: only the app on the screen matters.

First read `CLAUDE.md`, `docs/BUILD_SPEC.md` and `docs/DECISIONS.md` if they exist, then look at the current templates, CSS and JavaScript. Reuse what is there. If the board has not been built yet, build it this way when you reach that step.

## What wins when sources disagree

1. **Layout** (position, proportion, spacing, order, shape): the screenshot and this file. This replaces sections 7.1 and 7.3 of the spec where they differ, and the line in "Originality" about not following the screenshot's layout.
2. **Behavior, permissions and handover rules:** the spec, always. Do not change section 4, routes, or permission checks.
3. **Brand:** Astra. Use its logo, navy and gold palette and Manrope font from section 8 of the spec. Never use Trello's name, logo or the screenshot's purple.

Do not copy the sample tasks, people or dates into the app, except as neutral seed data for development.

## Measurements

Scaled from the screenshot to a 1440 px wide window. They are estimates, so stay within about 4 px and compare against the image.

| Element | Size |
|---|---|
| Sidebar | 248 px wide, full height, fixed |
| Top bar | 84 px high, fixed |
| Content padding | 32 px left and right, 24 px top |
| View switch | 52 px high, 24 px gap below |
| Column | 360 px wide, 24 px gap between columns, 20 px inner padding, 16 px corners |
| Add Task button | full column width, 48 px high, 12 px corners |
| Card | full column width, about 184 px high with a one-line title, 20 px padding, 12 px corners, 14 px gap |

## Overall frame

```text
+------------+--------------------------------------------------------------+
| ASTRA logo | [Board v]            [Search   Ctrl F]  [Sort by v] [+ Create]|
+------------+--------------------------------------------------------------+
| Dashboard  | ( List | KANBAN | Grid )                                     |
| Notif. (12)|                                                              |
| Handovers  | +- To do -------+ +- In progress -+ +- Handover ----+ +- Done |
| TASKS      | | . To do  3 open| | . In prog 5   | | . Handover 2  | | . Do |
|------------| | [+ Add Task]   | | [card]        | | [card]        | | [ca  |
| Settings ^ | | [card]         | | [card]        | | [card]        | |      |
|  | User    | | [card]         | | [card]        | +---------------+ |      |
|  | People  | | [card]         | | [card]        |                          |
| Help       | +----------------+ +---------------+                          |
|            |                                                              |
| avatar  sun| =====horizontal scrollbar=========---------------------------|
+------------+--------------------------------------------------------------+
```

- The sidebar and top bar use `--surface` and are separated from the page by 1 px `--border` lines.
- The area behind the columns uses `--bg`. Columns and cards use `--surface`, so columns read as rounded panels on a tinted page and cards are outlined by a thin border.
- No heavy shadows, gradients or decorative elements.

## Sidebar, top to bottom

1. **Logo** in the top 84 px, left aligned with the menu icons. Day and night versions swap with the theme.
2. **Main menu:** Dashboard, Notifications, Handovers, Tasks. Each row is 40 px high with a 20 px outline icon, a 12 px gap and a 15 px medium label. Handovers takes the place of "Notes" in the screenshot.
3. **Unread count** on Notifications: a small soft red pill at the right edge of the row. Hide it at zero.
4. **Active item:** a filled `--primary` pill, 16 px from both sidebar edges, with `--on-primary` icon and text. Inactive items are muted text on no background, with a subtle `--surface-2` hover.
5. **Divider:** a 1 px line with 16 px of space above and below.
6. **Settings:** a collapsible group with a chevron at the right, open by default. Its children are indented beside a thin vertical line: User settings, and People for admins only. People takes the place of "Integrations". Remember open or closed per person.
7. **Help** below Settings.
8. **Pinned at the bottom:** the person's avatar and name, which opens the profile menu with log out, and the Day, Night, Auto control. The screenshot has no place for these, and this keeps the top bar matching it.

## Top bar, left to right

1. **Board picker**, aligned with the left edge of the columns: a bordered pill, 44 px high, with the board name in semibold and a down chevron.
2. Flexible empty space.
3. **Search**, about 360 px wide and 44 px high, fully rounded, `--surface-2` fill, search icon at the left and a small shortcut hint at the right: "⌘ F" on Mac, "Ctrl F" elsewhere. The shortcut focuses this field, and pressing it again while the field is focused allows the browser's own find.
4. **Sort by**: a bordered pill with a sort icon and chevron.
5. **Create New Task**: a filled `--primary` pill with a plus icon, right aligned with the content edge. Admins only. For members, leave it out and let search and sort move right.

## View switch

A white rounded container holding three segments in this order: **List, Kanban, Grid**. Each has a small icon and label. The selected segment is a filled `--primary` pill. Kanban is the default, and the last choice is remembered per person. "Kanban" replaces the "Board" label in the spec.

## Columns

- Exactly four: **To do, In progress, Handover, Done**. The screenshot shows three, but the shift handover rules need all four. Do not rename or merge them.
- Keep columns at 360 px instead of squeezing them. The fourth runs past the right edge at 1440 px, reached by the horizontal scrollbar at the bottom, as in the screenshot.
- **Header row:** a 8 px colored dot, the name in 15 px semibold, and the count right aligned in 13 px muted text, such as "3 open tasks" or "2 completed tasks". Use "1 open task" for one.
- **Dots:** orange for To do, blue for In progress, gold for Handover, green for Done.
- **Add Task:** a full-width, lightly tinted, bordered button with a centered plus and label, directly below the header. Show it to admins in **To do only**, because every new task starts there.
- A column is as tall as its cards, up to the available height. Beyond that its card list scrolls on its own, with a slim rounded scrollbar at the column's right edge. The header and Add Task button stay in place.

## Card, top to bottom

```text
[Internal] [Marketing] [Urgent]                 ...
Monthly Product Discussion
(calendar) Due Date 24 Jan 2027       (checklist) 4/12
(o)(o)(o)                        (file) 8  (comment) 15
```

1. **Labels** at the left: small tags with 6 px corners, a pale background and darker matching text, 6 px apart. Show three, then "+2". A **three-dot menu** sits at the far right and offers only the actions this person may take.
2. **Title:** 15 px semibold in `--text`, two lines at most, then an ellipsis.
3. **Meta row:** calendar icon and "Due Date 24 Jan 2027" at the left, checklist icon and "4/12" at the right. 13 px muted.
4. **Bottom row:** overlapping 24 px round avatars at the left, each with a 2 px `--surface` ring, showing three then "+N". File count and comment count with icons at the right.
5. **Status line**, only when it applies: one 13 px row under the bottom row with "Maria is working on this" and a lock, "Ready for you", "Reserved for Daniel" or "Paused, no other assignee". It adds height only to those cards. The screenshot has no such line, but the handover rules require it.

Leave out a due date, checklist or count that does not exist, without moving the other items to the wrong side. Locked cards use a muted surface and cannot be dragged. Clicking a card opens the existing task panel.

## List and Grid

They keep the same frame and view switch. **Grid** shows the same card component in columns of at least 320 px. **List** is a table inside one white rounded panel.

## Themes

Match the layout exactly in day and night modes, using the CSS variables in section 8.2 and no hard-coded colors in components. Tags, dots and the unread pill need a day and a night color pair, with at least 4.5:1 text contrast.

## Smaller screens

- **1100 px and up:** the full layout above. When the top bar gets tight, shrink the search field first.
- **640 to 1099 px:** the sidebar collapses to a 72 px icon rail with tooltips.
- **Under 640 px:** bottom navigation, search behind an icon, and one column at a time at about 88% of the screen width with sideways swiping. The page itself never scrolls sideways.

## How to work

1. Compare the current screens with the screenshot and list the differences.
2. Build in this order: frame, top bar, view switch, columns, card, night mode, smaller screens.
3. Seed enough cards to test a column that scrolls, plus locked, paused, overdue and empty cases.
4. Run the app and take browser screenshots at 1440x1075 in day and night, as an admin and as a member, then at 1024 and 390 px wide. Put the 1440 px day version next to the reference, fix what differs, and repeat until the layout matches. If you cannot take screenshots, say so instead of claiming a match.
5. Run all existing tests. Update a test only when it checks markup that this task deliberately changed, and never weaken a permission or handover test.
6. Record deliberate differences from the screenshot in `docs/DECISIONS.md`, and update sections 7.1 and 7.3 of the spec to match.

## Done when

- [ ] Sidebar, top bar, view switch, columns and cards match the reference in position, order, proportion and shape.
- [ ] All four columns work, including horizontal scrolling and separate column scrolling.
- [ ] Members never see Create New Task, Add Task or People, and the server still refuses those actions.
- [ ] Starting, locking and handing over still work by dragging and by button.
- [ ] Day, Night and Auto all look finished, with no flash of the wrong theme.
- [ ] Everything works by keyboard with a visible focus outline.
- [ ] There are no dead buttons, Trello branding or purple.
- [ ] All tests pass.

Finish by committing, then show me the final screenshots and list anything that still differs from the reference. Do not deploy.
