import json
import logging
import os
import re
import secrets
import ssl
from pathlib import Path
from string import ascii_letters
from urllib import request as urllib_request
from urllib.error import HTTPError, URLError

import certifi
from cachelib import SimpleCache
from dotenv import load_dotenv
from flask import Flask, g, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

load_dotenv(Path(__file__).resolve().parent / ".env")

MAX_GUESSES = 6
MAX_SOLO_WORD_ATTEMPTS = 3
RECENT_SOLO_WORD_LIMIT = 100
GAME_TTL_SECONDS = 12 * 60 * 60
NVIDIA_REQUEST_TIMEOUT_SECONDS = 30
SOLO_LEVELS = {
    "easy": {"label": "Easy", "min_length": 3, "max_length": 5},
    "medium": {"label": "Medium", "min_length": 6, "max_length": 7},
    "hard": {"label": "Hard", "min_length": 8, "max_length": 9},
}
logger = logging.getLogger(__name__)


def age_word_settings(age):
    if age <= 8:
        return {"level": "easy", "age_band": "5-8", "guidance": "young readers"}
    if age <= 12:
        return {
            "level": "medium",
            "age_band": "9-12",
            "guidance": "school-age readers",
        }
    return {
        "level": "hard",
        "age_band": "13+",
        "guidance": "teen and adult readers",
    }


def normalize_word(value):
    if not isinstance(value, str):
        return ""
    return "".join(char for char in value.upper() if char in ascii_letters)


def repeated_letter_hint(secret_word):
    for letter in secret_word:
        count = secret_word.count(letter)
        if count > 1:
            return f"The letter '{letter}' appears {count} times."
    return "This word has no repeated letters."


def open_nvidia_request(http_request):
    context = ssl.create_default_context(cafile=certifi.where())
    return urllib_request.urlopen(
        http_request,
        timeout=NVIDIA_REQUEST_TIMEOUT_SECONDS,
        context=context,
    )


def read_nvidia_stream(response):
    content = []
    for line in response:
        line = line.decode("utf-8").strip()
        if not line.startswith("data: "):
            continue
        data = line[6:]
        if data == "[DONE]":
            break
        event = json.loads(data)
        choices = event.get("choices", [])
        if not choices:
            continue
        text = choices[0].get("delta", {}).get("content")
        if isinstance(text, str):
            content.append(text)
    return "".join(content)


def _nvidia_payload(model, messages, temperature):
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": 64,
        "stream": True,
    }
    if model == "nvidia/nemotron-3.5-super-vl-120b-a12b":
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    return payload


def _nvidia_request(payload):
    http_request = urllib_request.Request(
        "https://integrate.api.nvidia.com/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {os.environ['NVIDIA_API_KEY']}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
        method="POST",
    )
    with open_nvidia_request(http_request) as response:
        return read_nvidia_stream(response)


def request_nvidia_word(
    excluded_words=(),
    min_length=3,
    max_length=9,
    age_guidance="general audience",
):
    api_key = os.environ.get("NVIDIA_API_KEY")
    if not api_key:
        logger.warning("NVIDIA_API_KEY is not configured.")
        return None

    model = os.environ.get(
        "NVIDIA_MODEL",
        "nvidia/nemotron-3.5-super-vl-120b-a12b",
    )
    exclusions = ", ".join(excluded_words) if excluded_words else "none"
    payload = _nvidia_payload(
        model,
        [
            {
                "role": "user",
                "content": (
                    "Choose a fresh, common English word for a word guessing "
                    f"game for {age_guidance}. Use familiar, age-appropriate "
                    f"vocabulary. Reply with exactly one word of {min_length} to "
                    f"{max_length} letters and no explanation. "
                    f"Do not use these recent words: {exclusions}."
                ),
            }
        ],
        0.9,
    )

    try:
        content = _nvidia_request(payload)
        if not content:
            logger.warning("NVIDIA word response did not contain text.")
            return None
        match = re.fullmatch(
            rf"\s*([A-Za-z]{{{min_length},{max_length}}})[.!]?\s*",
            content,
        )
        if match:
            return match.group(1).upper()
        logger.warning(
            "NVIDIA word response did not contain a valid %s-%s letter word.",
            min_length,
            max_length,
        )
        return None
    except HTTPError as exc:
        logger.warning("NVIDIA word request failed with HTTP status %s.", exc.code)
    except URLError as exc:
        logger.warning(
            "NVIDIA word request could not connect (%s).",
            type(exc.reason).__name__,
        )
    except TimeoutError:
        logger.warning("NVIDIA word request timed out.")
    except (
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        json.JSONDecodeError,
    ):
        logger.warning("NVIDIA word response could not be parsed.")
    return None


def request_nvidia_hint(secret_word, guesses):
    api_key = os.environ.get("NVIDIA_API_KEY")
    if not api_key:
        return None

    model = os.environ.get(
        "NVIDIA_MODEL",
        "nvidia/nemotron-3.5-super-vl-120b-a12b",
    )
    payload = _nvidia_payload(
        model,
        [
            {
                "role": "system",
                "content": (
                    "Give one short, useful clue for a word guessing game. "
                    "Never reveal or spell out the answer, and do not say the "
                    "answer itself. Avoid giving away the exact word."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"The hidden word is {secret_word}. Guesses so far: "
                    f"{', '.join(guesses) if guesses else 'none'}. "
                    f"It has {len(secret_word)} letters. Give one clue."
                ),
            },
        ],
        0.7,
    )

    try:
        hint = _nvidia_request(payload).strip()
        if (
            not hint
            or len(hint) > 240
            or re.search(rf"\b{re.escape(secret_word)}\b", hint, re.IGNORECASE)
        ):
            logger.warning(
                "NVIDIA hint response was empty, too long, or revealed the answer."
            )
            return None
        return hint
    except HTTPError as exc:
        logger.warning("NVIDIA hint request failed with HTTP status %s.", exc.code)
    except URLError as exc:
        logger.warning(
            "NVIDIA hint request could not connect (%s).",
            type(exc.reason).__name__,
        )
    except TimeoutError:
        logger.warning("NVIDIA hint request timed out.")
    except (
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        json.JSONDecodeError,
    ):
        logger.warning("NVIDIA hint response could not be parsed.")
    return None


def _new_game(recent_words=None):
    return {
        "secret_word": None,
        "guesses": [],
        "hint": None,
        "hint_source": None,
        "hint_used": False,
        "mode": None,
        "word_source": None,
        "level": None,
        "recent_solo_words": list(recent_words or []),
    }


def _game_is_over(game):
    guesses = game["guesses"]
    return bool(
        guesses
        and (
            guesses[-1] == game["secret_word"]
            or len(guesses) >= MAX_GUESSES
        )
    )


def _serialize_game(game):
    secret_word = game["secret_word"]
    game_over = _game_is_over(game) if secret_word else False
    board = []
    if secret_word:
        for guess in game["guesses"]:
            board.append(
                {
                    "word": guess,
                    "marks": [
                        "correct"
                        if letter == secret_word[index]
                        else "present"
                        if letter in secret_word
                        else "absent"
                        for index, letter in enumerate(guess)
                    ],
                }
            )

    return {
        "mode": game["mode"],
        "level": game["level"],
        "level_label": SOLO_LEVELS.get(game["level"], {}).get("label"),
        "word_source": game["word_source"],
        "guesses": board,
        "attempts": len(game["guesses"]),
        "max_guesses": MAX_GUESSES,
        "word_length": len(secret_word) if secret_word else None,
        "game_over": game_over,
        "won": bool(game_over and game["guesses"][-1] == secret_word),
        "secret_word": secret_word if game_over else None,
        "hint": game["hint"],
        "hint_source": game["hint_source"],
        "hint_used": game["hint_used"],
    }


def _json_payload():
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


def create_app(test_config=None):
    app = Flask(__name__)
    app_env = os.environ.get("APP_ENV", "development").lower()
    app.config.from_mapping(
        APP_ENV=app_env,
        FRONTEND_ORIGIN=os.environ.get("FRONTEND_ORIGIN", ""),
        MAX_CONTENT_LENGTH=16 * 1024,
        RATELIMIT_STORAGE_URI="memory://",
        RATELIMIT_DEFAULT=[],
        RATELIMIT_ENABLED=app_env == "production",
    )
    if test_config:
        app.config.update(test_config)

    game_cache = SimpleCache(default_timeout=GAME_TTL_SECONDS, threshold=10000)
    app.extensions["game_cache"] = game_cache
    limiter = Limiter(
        key_func=get_remote_address,
        storage_uri=app.config["RATELIMIT_STORAGE_URI"],
        default_limits=[],
        strategy="fixed-window",
    )
    limiter.init_app(app)
    app.extensions["rate_limiter"] = limiter

    allowed_origins = set()
    if app.config["APP_ENV"] != "production":
        allowed_origins.update(
            {"http://localhost:3000", "http://127.0.0.1:3000"}
        )
    configured_origin = app.config["FRONTEND_ORIGIN"].strip().rstrip("/")
    if configured_origin:
        allowed_origins.add(configured_origin)

    @app.before_request
    def load_game():
        if request.path.startswith("/api/") and request.method == "OPTIONS":
            return "", 204
        if not request.path.startswith("/api/"):
            return None
        if request.path == "/api/session":
            return None

        authorization = request.headers.get("Authorization", "")
        scheme, _, token = authorization.partition(" ")
        game = game_cache.get(token) if scheme.lower() == "bearer" and token else None
        if game is None:
            return jsonify(error="Game session is missing or expired."), 401
        g.game_token = token
        g.game = game
        return None

    @app.after_request
    def set_headers(response):
        origin = request.headers.get("Origin", "").rstrip("/")
        if origin in allowed_origins:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = (
                "Authorization, Content-Type"
            )
            response.headers["Access-Control-Max-Age"] = "600"
        response.headers.add("Vary", "Origin")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/api/<path:unused_path>", methods=["OPTIONS"])
    def preflight(unused_path):
        return "", 204

    @app.get("/health")
    def health():
        return {"status": "ok"}, 200

    @app.post("/api/session")
    def create_session():
        token = secrets.token_urlsafe(32)
        game = _new_game()
        game_cache.set(token, game)
        return jsonify(
            token=token,
            state=_serialize_game(game),
        ), 201

    @app.get("/api/state")
    def state():
        return jsonify(_serialize_game(g.game))

    @app.post("/api/setup")
    def setup():
        payload = _json_payload()
        secret_word = normalize_word(payload.get("word"))
        if not 3 <= len(secret_word) <= 12:
            return jsonify(error="Choose a word between 3 and 12 letters."), 400

        game = _new_game(g.game["recent_solo_words"])
        game.update(
            secret_word=secret_word,
            mode="two-player",
            word_source="two-player",
        )
        game_cache.set(g.game_token, game)
        return jsonify(_serialize_game(game))

    @app.post("/api/solo")
    @limiter.limit("10 per hour")
    def start_solo():
        payload = _json_payload()
        age = payload.get("age")
        if isinstance(age, bool) or not isinstance(age, int) or not 5 <= age <= 120:
            return jsonify(error="Enter an age between 5 and 120."), 400

        age_settings = age_word_settings(age)
        level = age_settings["level"]
        level_settings = SOLO_LEVELS[level]

        client_words = payload.get("excluded_words", [])
        if not isinstance(client_words, list):
            client_words = []
        candidate_words = [
            *g.game["recent_solo_words"],
            *(
                normalize_word(word)
                for word in client_words
                if isinstance(word, str)
            ),
        ]
        recent_words = list(
            dict.fromkeys(
                word for word in candidate_words if 3 <= len(word) <= 9
            )
        )[-RECENT_SOLO_WORD_LIMIT:]
        secret_word = None
        for _ in range(MAX_SOLO_WORD_ATTEMPTS):
            ai_word = request_nvidia_word(
                recent_words,
                level_settings["min_length"],
                level_settings["max_length"],
                age_guidance=age_settings["guidance"],
            )
            if not ai_word:
                break
            if ai_word not in recent_words:
                secret_word = ai_word
                break
            logger.warning("NVIDIA returned a recently used solo word.")

        if not secret_word:
            return (
                jsonify(
                    error=(
                        "AI couldn't provide a new word right now. "
                        "Check the backend logs and try again."
                    )
                ),
                503,
            )

        recent_words = (recent_words + [secret_word])[-RECENT_SOLO_WORD_LIMIT:]
        game = _new_game(recent_words)
        game.update(
            secret_word=secret_word,
            mode="solo",
            word_source="nvidia",
            level=level,
        )
        game_cache.set(g.game_token, game)
        return jsonify(_serialize_game(game))

    @app.post("/api/guess")
    def guess():
        if not g.game["secret_word"] or _game_is_over(g.game):
            return jsonify(error="Start a game before guessing."), 409

        payload = _json_payload()
        word = normalize_word(payload.get("word"))
        if len(word) != len(g.game["secret_word"]):
            return (
                jsonify(
                    error=(
                        f"Your guess must contain "
                        f"{len(g.game['secret_word'])} letters."
                    )
                ),
                400,
            )

        game = dict(g.game)
        game["guesses"] = [*g.game["guesses"], word]
        game_cache.set(g.game_token, game)
        return jsonify(_serialize_game(game))

    @app.post("/api/hint")
    @limiter.limit("10 per hour")
    def hint():
        if not g.game["secret_word"] or _game_is_over(g.game):
            return jsonify(error="A hint is not available right now."), 409

        game = dict(g.game)
        if not game["hint_used"]:
            ai_hint = request_nvidia_hint(game["secret_word"], game["guesses"])
            game["hint"] = ai_hint or repeated_letter_hint(game["secret_word"])
            game["hint_source"] = "nvidia" if ai_hint else "fallback"
            game["hint_used"] = True
            game_cache.set(g.game_token, game)
        return jsonify(_serialize_game(game))

    @app.post("/api/reset")
    def reset():
        game = _new_game(g.game["recent_solo_words"])
        game_cache.set(g.game_token, game)
        return jsonify(_serialize_game(game))

    return app


app = create_app()
