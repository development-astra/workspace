# Bundled data

`common-passwords.txt` — the 10,000 most common passwords, used by
`app/services/passwords.py` to meet the section 12 requirement to "reject
common passwords".

Source: SecLists, `Passwords/Common-Credentials/10k-most-common.txt`
(https://github.com/danielmiessler/SecLists), MIT licensed. Sorted and
de-duplicated; otherwise unchanged.

The check is not a plain membership test. A candidate is also normalised —
lower-cased, with common character substitutions undone and trailing digits
and punctuation removed — before being compared, so `P@ssword2026!` is caught
as readily as `password`.
