# wordle.ttf

Endless Wordle implemented inside a single OpenType font (`GSUB`, `GPOS`, `COLR`/`CPAL`) with all 2,315 Wordle words.

## Run

```bash
python3 -m http.server 8000
```

Open `http://localhost:8000` and type 5-letter guesses inline.

## Rebuild

```bash
uv run main.py
```

Pass an optional integer seed (`uv run main.py 42`) for a reproducible shuffle.
