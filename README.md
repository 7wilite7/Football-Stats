# football-stats

## Daily football stat sheet posts (Discord)

The daily "HitRateHub Football" PDFs are built in the Football Quick Asks chat and committed to
`sheets/football/`. Each push that adds a PDF runs the `football-sheet-post` workflow, which posts it to the
football stat sheets channel as "@everyone **FOOTBALL STAT SHEETS**" (or the text in a same-named `.txt` file).
Posted files are listed in `sheets/football/posted.txt`. Needs the `DISCORD_WEBHOOK_FOOTBALL_STATSHEETS` secret.
