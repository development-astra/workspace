# Manrope

Self-hosted per specification section 8.4. Licensed under the SIL Open Font
License 1.1; the full text is in `OFL.txt` beside these files.

- Source: https://github.com/googlefonts/manrope (served via Google Fonts, v23)
- `manrope-latin.woff2` and `manrope-latin-ext.woff2` are the variable font,
  weight axis 400 to 800, subset to Latin and Latin Extended.

Greek, Cyrillic and Vietnamese subsets exist upstream and are not shipped. The
`unicode-range` descriptors in `app/static/css/tokens.css` mean a browser only
downloads a file when the page actually needs those characters, so adding a
subset later is a matter of dropping the file in and adding one `@font-face`.
