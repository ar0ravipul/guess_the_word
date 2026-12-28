# Flask Starter

A minimal Flask web app with a homepage and a test.

## Set up

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

## Run

```sh
flask --app app run --debug
```

Open http://127.0.0.1:5000.

## NVIDIA AI solo words

The app loads `NVIDIA_API_KEY` and `NVIDIA_MODEL` from the workspace `.env`
file.

The default model is `nvidia/nemotron-3.5-super-vl-120b-a12b`. To use another
model, set `NVIDIA_MODEL` to an available model ID.

Solo mode asks NVIDIA for every word and avoids the last 20 words used in that
browser session. Easy words have 3-5 letters, Medium 6-7, and Hard 8-9. It
does not use a built-in word list. If NVIDIA cannot provide a new word, the
game shows an error instead. The hint button also asks NVIDIA for a clue; if
that request fails, the game displays its built-in repeat-letter hint.

If a hint falls back, check the Flask terminal for the NVIDIA HTTP status. An
HTTP 410 response means NVIDIA did not accept the configured model for this
request; set `NVIDIA_MODEL` to a currently available model from the
[NVIDIA NIM model list](https://docs.api.nvidia.com/nim/reference/llm-apis).

## Check

```sh
python -m pytest
ruff check .
```
