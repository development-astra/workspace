# The frame and the board

The authority on how the frame and the board look: position, size, order and
shape. The owner chose this design on 30 December 2026. It replaces the
sidebar layout that `docs/LAYOUT_PROMPT.md` used to describe.

`docs/reference/board-design-day.png` and `board-design-night.png` are the
design. Behaviour, permissions and the handover rules are still
`docs/BUILD_SPEC.md`'s, always.

## The frame

| Part | Size |
|---|---|
| Top bar | 56 px, full width, on `--surface` |
| Board tabs | 36 px, full width, on the navy strip |
| Board toolbar | 60 px, on the backdrop |
| Padding | 24 px left and right; 16 px under 1100 px |

There is no sidebar, so a board has the whole window.

The frame fills the window, and only what is under the tabs scrolls, with a thin
scrollbar of its own. The backdrop stays still behind it. A phone (640 px and
under) scrolls the page as usual.

**Top bar, left to right:** a round menu button, the logo, then in the middle
"Astra Results Marketing" and the board picker, then search, appearance,
Create, notifications with the unread count, and the person's menu.

- **Menu** opens over the page from the left: Dashboard, Notifications,
  Handovers, Tasks, a divider, Settings (User settings, and People for
  admins) and Help. It is a native popover, so Escape and a click elsewhere
  close it and focus goes back to the button.
- **Search** is a round icon that opens into a field when it has focus.
  Ctrl F, or ⌘ F on a Mac, focuses it.
- **Appearance** holds Day, Night and Auto.
- **Create** is for admins. Members never see it.

**Board tabs:** one per board the person can open, drawn like a browser's
tabs (D137). Each is as wide as its name up to 240 px, they are packed at the
left rather than stretched across the window, and the strip scrolls sideways
when there are more than fit. A tab is rounded and floats, with 4 px of
the navy showing above and below it, so each reads as a shape of its own. It
shows the board's name and nothing else. The strip keeps the frame's 24 px
inset, so the first tab stands on the same left edge as the logo above it and
the board's name below it. The ones you are not on carry a faint wash that lifts on
hover; the current one is filled like the top bar, and at night it is ringed in
gold, where the tab and the strip are close in colour. Admins get a round plus
beside the last tab for a new board.

## The board

**Backdrop:** soft gradients in navy, blue and gold, from tokens, with no
picture to download. Boards, the list of boards, and the forms for a task, a
board or a person: every other screen keeps the plain `--bg`, because it holds text to read.

**Toolbar:** the board's name and, when there is a description, an info button
that shows it. In the middle, round buttons for Kanban, List and Grid, then
sort and Handovers. At the right, the board's options (admins), the people on
the board, and a button to add a person (admins).

**Columns:** To do, In progress, Handover, Done. They share the width with 20
px between them and are never narrower than 280 px; below that the board
scrolls sideways and the page never does. The heading is a white bar of its
own with the name, the count, and in To do a round plus for admins. Cards sit
straight on the backdrop, 6 px apart. A long column scrolls its own cards.

**Card:** 16 px at the sides, 12 px corners.

1. Up to three labels as pills and then "+N", the drag handle when the card
   is under the pointer, and a three-dot menu.
2. The title, in Archivo, two lines at most.
3. One row of facts: due date, files, checklist, comments. What does not
   exist is left out. An overdue date is a red pill that says "Overdue"; a
   finished checklist is a green one. The year is shown when the date is more
   than about six months away.
4. Up to three people and then "+N" at the left, and the status at the right:
   "Maria Santos is working on this", "Ready for you", "Reserved for Daniel
   Kim" or "Paused, no other assignee".

A locked card uses `--surface-locked` and cannot be dragged.

**Dragging:** the card itself follows the pointer with a shadow, over a dashed
slot of its own size where it would land.

**People** are a circle with their initials. The colour is chosen by the
person's id from six tones, so somebody has the same one everywhere. It is
decoration: the name is always there for a screen reader.

## The task window

A window in the middle of the dimmed board, 1160 px wide with 20 px corners, and
the whole screen on a phone. It is as tall as the task up to the window's
height, and then its body scrolls. Inside it the main colour is the app's blue,
not navy or gold, and a light wash of the same blue is behind every card, bubble
and file.

**Top:** a ring, ticked when the task is done, then the title at 26 px with the
status under it as a menu. At the right, in 44 px squares, More and Copy link,
then the actions with the main one in blue, then close. It stays while the rest
scrolls; on a phone only the buttons stay.

**Cards:** the people, labels, due date and priority, each a name over what it
is. For an admin the whole card opens a short form with Save. Several people
take a line of their own.

**Tabs:** Details, Attachments and Checklist, in words with an icon and a blue
line under the open one, and a count when there is something to count. Details
shows all three parts. A file is a bordered card that opens the file wherever it
is pressed, with Remove behind three dots. A checklist row lights up under the
pointer and its cross appears with it; on a touch screen it is always there.
A tip may close the column, on a deeper wash, with a cross that hides it.

**Comments,** 400 px at the right after a line, under the task below 900 px,
with Comments and Activity as tabs. First a rounded box that grows with what is
written, with a blue button to send. Then the comments, newest first: the
circle, the name in bold and how long ago ("5m", "3h", "2d", then a date), the
words in a bubble, then Like, Reply and the number of likes. A like I gave is
blue. Edit and Delete are behind three dots. Answers are indented once, oldest
first, with smaller circles, and start with the name they are to, in blue.

The full page is the same sheet on the backdrop.

## The list of boards

On the backdrop, 1120 px wide, in tiles of at least 320 px. The page's name is
at the left and a round-ended New board button (admins) at the right.

**Tile:** a cover with the board's name, in one of the six tones the people use,
chosen by the board's id so a board keeps its colour. Under it the description
in two lines at most, one bar split between the four columns in the columns'
own colours, the four counts with their dots, then up to three people and
"+N", and at the right "2 overdue" when something is late. The whole tile opens
the board.

## Making a task or a board

Both forms sit on the backdrop, 1120 px wide.

**Task:** one sheet in two halves. At the left the title, the description,
which takes whatever height is left, and the checklist. At the right the
assignees, one to a line with a checkbox, their circle, name and shift status,
under a search and with the number chosen beside the heading; then the board,
the due date, the priority as one row of four, and the labels as the chips they
become. The buttons are the sheet's last row, which stays at the foot of the
window, and what went wrong is said in it. A new task says in one line that
files come after; an existing one lists them. Under 1100 px the halves stack.

**Board:** the name and description at the left, and at the right a small
picture of the board that carries the name as it is typed. The picture is
decoration, so a screen reader passes it by.

Editing uses the same two forms.

## People

On the backdrop, one card with a row for each person: avatar, name and email;
the week in as few lines as it takes ("Mon to Fri, 06:00 to 18:00") with the
time zone under it; a word only for what is unusual (Admin, Invited,
Deactivated); and a menu with Edit, a new link, and Deactivate or Reactivate.
The whole row opens the person. Under 760 px the week goes under the email.

## Adding a person

The same cards and the same bar. **Their details:** name, email and WhatsApp
side by side, and the two roles as tiles that say what each one does. **Weekly
shifts:** the time zone, which starts as the admin's own and shows what the
clock says there now; then a planner, where days are picked together and given
one set of hours; then the shifts themselves, in the order of the week, each
with its length and, when it runs past midnight, the day it ends on. The total
for the week is beside the heading. At the right, what happens after the button
is pressed.

**Editing** is one sheet in two halves, 1120 px, under the person's avatar and
name: their details at the left, their week at the right, and the buttons as the
sheet's last row. The week comes first there and the planner is folded under it
as "Add more shifts", open only while there are no shifts. Under 1100 px the
halves stack.

**The link that follows** is one card in two halves, 800 px, like the invite
page it leads to. At the left, on the navy of the tabs, the person's avatar with
a gold tick, their name and email. At the right the link, a full-width Copy
link, and a last line with when it stops working and Done. Nothing else. Under
640 px the halves stack. A new link for somebody already there is the same card.

## Notifications

On the backdrop at 720 px, because they are sentences. All and Unread are two
round tabs at the left, and Mark all as read is at the right while anything is
unread. A card for each day, called Today, Yesterday or by its date.

**Row:** the event's icon on a wash of its own colour; the task, what happened,
and the board; at the right the time and, on an unread one, the word "New", a
gold edge and a round button that marks only that one. The newest line about a
task that is waiting or paused says so. The whole row opens the task, and
opening it marks the line as read.

## Signing in and invites

No frame, on the backdrop, one card in the middle. **Invite:** 880 px in two
halves. At the left, on the navy of the tabs, the logo, "Welcome" with the
person's name, and three numbered steps at the bottom. At the right "Choose a
password", the person's avatar, name and email, the two boxes each with an eye
to show it, the rules that tick as they are met, and one full-width button.
Under 760 px it reads down: welcome, form, steps. **Reset, sign in and a link
that cannot be used** are a single 420 px card with the logo at the top.

## Type

Archivo semibold for headings, board names, column names and card titles.
Poppins for everything else.

## Smaller screens

- **Under 1100 px:** the board picker gives way, since the tabs already name
  every board.
- **Under 900 px:** the round tools move to a line under the board's name.
- **Under 640 px:** the bottom bar takes the menu and the notifications, Create
  becomes a plus, and the board shows one column at a time at 88% of the
  width, swiped sideways.
- **A fingertip** gets 44 px on every control (`pointer: coarse`).

## Left out of the picture on purpose

- **Pictures on cards.** Files are private, checked and signed for five
  minutes (section 11), and the content policy allows images from this app
  only. Covers would need thumbnails of their own.
- **The star** beside the board's name: there are no favourite boards.
