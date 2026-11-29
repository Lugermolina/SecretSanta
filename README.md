# Secret Santa

A reusable Secret Santa draw that emails each participant the person they are giving a gift to, in English and French. Nobody sees the result, not even the organizer who runs it.

## Features

- **Secret by design:** the draw is never shown on screen or saved in a readable form, and the sent copies are deleted from the sending account automatically.
- **Valid every time:** before anything is sent, the draw is checked so that everyone gives exactly once, everyone receives exactly once, and nobody draws themselves.
- **Real randomness:** uses Python's `secrets` module, the operating system's secure random source.
- **Variety over the years:** pairs from the last three years are less likely to repeat, without becoming impossible, so the draw never falls into a predictable cycle.
- **Open to new players:** add or remove people in a CSV file; works with 3 participants or more.
- **Festive HTML email:** a card with an optional picture, plus a plain text version for email programs that don't display HTML.
- **Safe testing:** a self test, a delivery check and a full rehearsal before the real draw.
- **Recovery options:** resend failed emails, verify the draw, or resend a lost result to its owner only, all without revealing anything.
- **No dependencies:** Python standard library only.

## Requirements

- Python 3.8 or later
- A Gmail account to send from, with 2 Step Verification on and an App Password (a secondary account is recommended). Participants can use any email provider.

## Setup

1. Put `secret_santa.py` in a folder.
2. Copy `participants.example.csv` to `participants.csv` in the same folder and replace the sample rows with the real participants, one per line as `name,email`. Names can contain spaces but not commas.
3. Optional: add a picture named `santa.jpg` (or `santa.png`) to the same folder. About 600 pixels wide and under 500 KB works well.
4. Create an App Password for the sending account at https://myaccount.google.com/apppasswords.

## Usage

```
python secret_santa.py
```

On Windows, use `py secret_santa.py`.

| Option | What it does |
|---|---|
| 1. Self test | Runs thousands of draws with fake names and reports errors, randomness and variety. Sends nothing. |
| 2. Email check | Sends a neutral test message, with no result, to every participant. |
| 3. Rehearsal | Makes a fake draw and sends every card, plus a summary, to the organizer only. The draw is discarded. |
| 4. Real draw | Draws, checks, sends each person their result, and deletes the sent copies. |
| 5. Resend failed | Sends only the messages that failed in the real draw, without a new draw. |
| 6. Verify | Confirms the last real draw is valid without showing any names. |
| 7. Resend lost result | Sends one person's result again, to their own email only. |

The sending address and App Password are requested each time and never saved.

### Every year

1. Update `participants.csv` if needed.
2. Run options 1, 2 and 3 to check everything.
3. Run option 4.
4. Leave `participants.csv` and `history.json` unchanged until the gift exchange, so options 6 and 7 keep working.

## How it works

- **Draw:** a uniformly random derangement (a shuffle where nobody gets themselves), accepted with a probability that drops when it repeats recent pairs: ×0.25 for last year, ×0.5 for two years ago, ×0.75 for three. Every valid arrangement stays possible. The weights are set in `REPEAT_WEIGHTS`.
- **History:** `history.json` stores each year's pairs as salted SHA-256 hashes, enough to measure variety and verify a draw, but not readable.
- **Sending:** Gmail SMTP over SSL; the sent copies are then removed through IMAP. If that fails, the script explains how to delete them without opening them.
- **Previews:** each message starts with neutral lines, so notifications and inbox previews don't show the name.

## Privacy notes

- `participants.csv`, `history.json` and `pending.dat` hold private data and are excluded by `.gitignore`. Together, the participants list and the history can rebuild a draw (that is how options 6 and 7 work), so keep both private.
- The hashing prevents seeing the result by accident, not deliberate decoding by someone with access to the folder.
- An App Password gives full access to the sending account: keep it private and delete it when the season is over.

## License

MIT
