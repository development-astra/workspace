# Archivo and Poppins

Self-hosted per specification section 8.4. Both are licensed under the SIL Open
Font License 1.1; the full texts are in `OFL-Archivo.txt` and `OFL-Poppins.txt`
beside these files.

- **Archivo**, weight 600: headings, column names, card titles and names.
  Source: https://github.com/Omnibus-Type/Archivo
- **Poppins**, weights 400, 500 and 600: everything else.
  Source: https://github.com/itfoundry/Poppins

Each weight is one file for Latin and one for Latin Extended, taken from
Fontsource 6.0. The `unicode-range` descriptors in `app/static/css/tokens.css`
mean a browser only downloads a file when the page needs those characters.
