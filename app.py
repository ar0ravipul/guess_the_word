import json
import logging
import os
import re
import secrets
import ssl
from datetime import timedelta
from pathlib import Path
from string import ascii_letters
from urllib import request as urllib_request
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

import certifi
from cachelib.file import FileSystemCache
from dotenv import load_dotenv
from flask import Flask, redirect, render_template, request, session, url_for
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_session import Session
from flask_wtf.csrf import CSRFProtect
from redis import Redis
from redis.exceptions import RedisError
from werkzeug.middleware.proxy_fix import ProxyFix

load_dotenv(Path(__file__).resolve().parent / ".env")

MAX_GUESSES = 6
MAX_SOLO_WORD_ATTEMPTS = 3
RECENT_SOLO_WORD_LIMIT = 20
SOLO_LEVELS = {
    "easy": {"label": "Easy", "min_length": 3, "max_length": 5},
    "medium": {"label": "Medium", "min_length": 6, "max_length": 7},
    "hard": {"label": "Hard", "min_length": 8, "max_length": 9},
}
logger = logging.getLogger(__name__)


def normalize_word(value):
    return "".join(char for char in value.upper() if char in ascii_letters).replace(
        " ", ""
    )


def repeated_letter_hint(secret_word):
    for letter in secret_word:
        count = secret_word.count(letter)
        if count > 1:
            return f"The letter '{letter}' appears {count} times."
    return "This word has no repeated letters."


def open_nvidia_request(http_request):
    context = ssl.create_default_context(cafile=certifi.where())
    return urllib_request.urlopen(http_request, timeout=10, context=context)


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


def request_nvidia_word(excluded_words=(), min_length=3, max_length=9):
    api_key = os.environ.get("NVIDIA_API_KEY")
    if not api_key:
        logger.warning("NVIDIA_API_KEY is not configured.")
        return None

    model = os.environ.get(
        "NVIDIA_MODEL",
        "nvidia/nemotron-3.5-super-vl-120b-a12b",
    )
    exclusions = ", ".join(excluded_words) if excluded_words else "none"
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": (
                    "Choose a fresh, common English word for a word guessing "
                    f"game. Reply with exactly one word of {min_length} to "
                    f"{max_length} letters and no explanation. "
                    f"Do not use these recent words: {exclusions}."
                ),
            },
        ],
        "temperature": 0.9,
        "max_tokens": 64,
        "stream": True,
    }
    if model == "nvidia/nemotron-3.5-super-vl-120b-a12b":
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    http_request = urllib_request.Request(
        "https://integrate.api.nvidia.com/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
        method="POST",
    )

    try:
        with open_nvidia_request(http_request) as response:
            content = read_nvidia_stream(response)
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
        return None
    except URLError as exc:
        logger.warning(
            "NVIDIA word request could not connect (%s).",
            type(exc.reason).__name__,
        )
        return None
    except TimeoutError:
        logger.warning("NVIDIA word request timed out.")
        return None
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
    payload = {
        "model": model,
        "messages": [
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
        "temperature": 0.7,
        "max_tokens": 64,
        "stream": True,
    }
    if model == "nvidia/nemotron-3.5-super-vl-120b-a12b":
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    http_request = urllib_request.Request(
        "https://integrate.api.nvidia.com/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
        method="POST",
    )

    try:
        with open_nvidia_request(http_request) as response:
            hint = read_nvidia_stream(response).strip()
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
        return None
    except URLError as exc:
        logger.warning(
            "NVIDIA hint request could not connect (%s).",
            type(exc.reason).__name__,
        )
        return None
    except TimeoutError:
        logger.warning("NVIDIA hint request timed out.")
        return None
    except (
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        json.JSONDecodeError,
    ):
        logger.warning("NVIDIA hint response could not be parsed.")
        return None


def create_app(test_config=None):
    app = Flask(__name__)
    app_env = (
        test_config or {}
    ).get("APP_ENV", os.environ.get("APP_ENV", "development")).lower()
    default_secure_cookies = "true" if app_env == "production" else "false"
    app.config.from_mapping(
        APP_ENV=app_env,
        DEBUG=False,
        SECRET_KEY=os.environ.get("FLASK_SECRET_KEY"),
        REDIS_URL=os.environ.get("REDIS_URL"),
        SECURE_COOKIES=(
            os.environ.get("SECURE_COOKIES", default_secure_cookies).lower()
            == "true"
        ),
        MAX_CONTENT_LENGTH=16 * 1024,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_PATH="/",
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_PERMANENT=True,
        SESSION_SERIALIZATION_FORMAT="json",
        WTF_CSRF_ENABLED=True,
    )
    if test_config:
        app.config.update(test_config)

    app_env = app.config["APP_ENV"]
    if app_env not in {"development", "testing", "production"}:
        raise ValueError("APP_ENV must be development, testing, or production.")

    is_production = app_env == "production"
    if not app.config["SECRET_KEY"]:
        if is_production:
            raise RuntimeError("FLASK_SECRET_KEY is required in production.")
        app.config["SECRET_KEY"] = secrets.token_urlsafe(32)
    if is_production and len(app.config["SECRET_KEY"]) < 32:
        raise RuntimeError("FLASK_SECRET_KEY must be at least 32 characters.")
    if not app.config["REDIS_URL"] and is_production:
        raise RuntimeError("REDIS_URL is required in production.")
    if (
        is_production
        and urlsplit(app.config["REDIS_URL"]).scheme != "rediss"
    ):
        raise RuntimeError("REDIS_URL must use TLS (rediss://) in production.")

    if "SESSION_COOKIE_SECURE" not in (test_config or {}):
        app.config["SESSION_COOKIE_SECURE"] = app.config["SECURE_COOKIES"]
    if "SESSION_COOKIE_NAME" not in (test_config or {}):
        app.config["SESSION_COOKIE_NAME"] = (
            "__Host-word-duel-session" if is_production else "word-duel-session"
        )

    redis_client = None
    redis_url = app.config["REDIS_URL"]
    if redis_url:
        redis_client = Redis.from_url(
            redis_url,
            socket_connect_timeout=5,
            socket_timeout=5,
            health_check_interval=30,
        )
        app.config.update(
            SESSION_TYPE="redis",
            SESSION_REDIS=redis_client,
        )
        limiter_storage_uri = redis_url
    else:
        session_dir = Path(app.instance_path) / "sessions"
        session_dir.mkdir(parents=True, exist_ok=True)
        app.config.update(
            SESSION_TYPE="cachelib",
            SESSION_CACHELIB=FileSystemCache(str(session_dir), threshold=500),
        )
        limiter_storage_uri = "memory://"

    Session(app)
    CSRFProtect(app)
    limiter = Limiter(
        key_func=get_remote_address,
        storage_uri=limiter_storage_uri,
        default_limits=[],
        strategy="fixed-window",
    )
    limiter.init_app(app)
    app.extensions["rate_limiter"] = limiter

    if is_production:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=2, x_proto=1)

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=()",
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'self'; form-action 'self'; "
            "frame-ancestors 'none'; object-src 'none'",
        )
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        if is_production and request.is_secure:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000",
            )
        return response

    @app.get("/health")
    def health():
        if redis_client is not None:
            try:
                redis_client.ping()
            except RedisError as exc:
                app.logger.warning(
                    "Health check failed because Redis is unavailable (%s).",
                    type(exc).__name__,
                )
                return {"status": "unavailable"}, 503
        return {"status": "ok"}, 200

    @app.get("/")
    def index():
        secret_word = session.get("secret_word")
        guesses = session.get("guesses", [])
        if not secret_word:
            return render_template("menu.html")

        won = bool(guesses and guesses[-1] == secret_word)
        lost = len(guesses) >= MAX_GUESSES and not won
        return render_template(
            "index.html",
            guesses=guesses,
            secret_word=secret_word if won or lost else None,
            won=won,
            lost=lost,
            max_guesses=MAX_GUESSES,
            hint=session.get("hint"),
            hint_source=session.get("hint_source"),
            hint_used=session.get("hint_used", False),
            player_label=(
                "Enter your guess"
                if session.get("mode") == "solo"
                else "Player 2, enter a guess"
            ),
            secret_word_length=len(secret_word),
            word_source=session.get("word_source"),
            level_label=SOLO_LEVELS.get(session.get("level"), {}).get("label"),
        )

    @app.get("/solo")
    def solo_menu():
        return render_template("solo_levels.html")

    @app.get("/setup")
    def setup_page():
        return render_template("setup.html")

    @app.post("/setup")
    def setup():
        secret_word = normalize_word(request.form.get("word", ""))
        if len(secret_word) < 3 or len(secret_word) > 12:
            return render_template(
                "setup.html",
                error="Choose a word between 3 and 12 letters.",
            )

        session["secret_word"] = secret_word
        session["guesses"] = []
        session["hint"] = None
        session["hint_source"] = None
        session["hint_used"] = False
        session["mode"] = "two-player"
        session["word_source"] = "two-player"
        session.pop("level", None)
        return redirect(url_for("index"))

    @app.post("/solo")
    @limiter.limit("10 per hour")
    def start_solo():
        level = request.form.get("level")
        level_settings = SOLO_LEVELS.get(level)
        if not level_settings:
            return (
                render_template(
                    "solo_levels.html",
                    error="Choose Easy, Medium, or Hard.",
                ),
                400,
            )

        recent_words = session.get("recent_solo_words", [])
        if not isinstance(recent_words, list):
            recent_words = []

        secret_word = None
        for _ in range(MAX_SOLO_WORD_ATTEMPTS):
            ai_word = request_nvidia_word(
                recent_words,
                level_settings["min_length"],
                level_settings["max_length"],
            )
            if not ai_word:
                break
            if ai_word not in recent_words:
                secret_word = ai_word
                break
            logger.warning("NVIDIA returned a recently used solo word.")

        if not secret_word:
            return (
                render_template(
                    "solo_levels.html",
                    error=(
                        "AI couldn't provide a new word right now. "
                        "Check the Flask terminal and try again."
                    ),
                    selected_level=level,
                ),
                503,
            )

        session["recent_solo_words"] = (
            recent_words + [secret_word]
        )[-RECENT_SOLO_WORD_LIMIT:]
        session["secret_word"] = secret_word
        session["guesses"] = []
        session["hint"] = None
        session["hint_source"] = None
        session["hint_used"] = False
        session["mode"] = "solo"
        session["word_source"] = "nvidia"
        session["level"] = level
        return redirect(url_for("index"))

    @app.post("/guess")
    def guess():
        secret_word = session.get("secret_word")
        guesses = session.get("guesses", [])
        if not secret_word or len(guesses) >= MAX_GUESSES:
            return redirect(url_for("index"))

        word = normalize_word(request.form.get("word", ""))
        if len(word) != len(secret_word):
            return render_template(
                "index.html",
                guesses=guesses,
                secret_word=None,
                won=False,
                lost=False,
                max_guesses=MAX_GUESSES,
                error=f"Your guess must contain {len(secret_word)} letters.",
                hint=session.get("hint"),
                hint_source=session.get("hint_source"),
                hint_used=session.get("hint_used", False),
                player_label=(
                    "Enter your guess"
                    if session.get("mode") == "solo"
                    else "Player 2, enter a guess"
                ),
                secret_word_length=len(secret_word),
                word_source=session.get("word_source"),
            )

        guesses.append(word)
        session["guesses"] = guesses
        return redirect(url_for("index"))

    @app.post("/hint")
    @limiter.limit("10 per hour")
    def hint():
        secret_word = session.get("secret_word")
        guesses = session.get("guesses", [])
        game_over = bool(
            guesses
            and (
                guesses[-1] == secret_word
                or len(guesses) >= MAX_GUESSES
            )
        )
        if secret_word and not session.get("hint_used") and not game_over:
            ai_hint = request_nvidia_hint(secret_word, session.get("guesses", []))
            session["hint"] = ai_hint or repeated_letter_hint(secret_word)
            session["hint_source"] = "nvidia" if ai_hint else "fallback"
            session["hint_used"] = True
        return redirect(url_for("index"))

    @app.post("/reset")
    def reset():
        session.pop("secret_word", None)
        session.pop("guesses", None)
        session.pop("hint", None)
        session.pop("hint_source", None)
        session.pop("hint_used", None)
        session.pop("mode", None)
        session.pop("word_source", None)
        session.pop("level", None)
        return redirect(url_for("index"))

    return app


app = create_app()
