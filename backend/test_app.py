from unittest.mock import patch

import pytest
from app import create_app


def create_client():
    app = create_app(
        {
            "TESTING": True,
            "RATELIMIT_ENABLED": False,
        }
    )
    return app.test_client()


def create_game(client):
    response = client.post("/api/session")
    assert response.status_code == 201
    return response.json["token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_anonymous_session_allows_gameplay_without_account():
    client = create_client()
    session = client.post("/api/session")

    assert session.status_code == 201
    assert session.json["state"]["mode"] is None
    assert session.json["token"]

    state = client.get("/api/state", headers=auth(session.json["token"]))
    assert state.status_code == 200


def test_api_requires_a_valid_game_token():
    response = create_client().get("/api/state")

    assert response.status_code == 401
    assert response.json["error"] == "Game session is missing or expired."


def test_game_state_does_not_reveal_word_before_game_over():
    client = create_client()
    token = create_game(client)

    response = client.post(
        "/api/setup",
        headers=auth(token),
        json={"word": "planet"},
    )

    assert response.status_code == 200
    assert response.json["secret_word"] is None
    assert response.json["word_length"] == 6


def test_guess_marks_letters_and_only_reveals_word_after_win():
    client = create_client()
    token = create_game(client)
    client.post("/api/setup", headers=auth(token), json={"word": "planet"})

    wrong_guess = client.post(
        "/api/guess",
        headers=auth(token),
        json={"word": "planer"},
    )
    assert wrong_guess.status_code == 200
    assert wrong_guess.json["secret_word"] is None
    assert wrong_guess.json["guesses"][0]["marks"] == [
        "correct",
        "correct",
        "correct",
        "correct",
        "correct",
        "absent",
    ]

    win = client.post(
        "/api/guess",
        headers=auth(token),
        json={"word": "planet"},
    )
    assert win.json["won"] is True
    assert win.json["secret_word"] == "PLANET"


def test_wrong_length_guess_is_rejected_without_using_an_attempt():
    client = create_client()
    token = create_game(client)
    client.post("/api/setup", headers=auth(token), json={"word": "planet"})

    response = client.post(
        "/api/guess",
        headers=auth(token),
        json={"word": "mars"},
    )

    assert response.status_code == 400
    assert response.json["error"] == "Your guess must contain 6 letters."
    assert client.get("/api/state", headers=auth(token)).json["attempts"] == 0


@pytest.mark.parametrize(
    ("age", "level", "min_length", "max_length", "guidance", "word"),
    [
        (5, "easy", 3, 5, "young readers", "CAT"),
        (8, "easy", 3, 5, "young readers", "CAT"),
        (9, "medium", 6, 7, "school-age readers", "PUZZLE"),
        (12, "medium", 6, 7, "school-age readers", "PUZZLE"),
        (13, "hard", 8, 9, "teen and adult readers", "NOTEBOOK"),
    ],
)
def test_solo_level_and_word_guidance_are_based_on_player_age(
    age, level, min_length, max_length, guidance, word
):
    client = create_client()
    token = create_game(client)

    with patch("app.request_nvidia_word", return_value=word) as request_word:
        start = client.post(
            "/api/solo",
            headers=auth(token),
            json={"age": age, "level": "hard"},
        )

    assert start.status_code == 200
    assert start.json["level"] == level
    assert request_word.call_args.args == ([], min_length, max_length)
    assert request_word.call_args.kwargs == {"age_guidance": guidance}


@pytest.mark.parametrize("age", [True, 4, 121, "10", None])
def test_solo_rejects_invalid_player_age(age):
    client = create_client()
    token = create_game(client)

    response = client.post(
        "/api/solo",
        headers=auth(token),
        json={"age": age},
    )

    assert response.status_code == 400
    assert response.json["error"] == "Enter an age between 5 and 120."


def test_solo_skips_words_from_browser_history():
    client = create_client()
    token = create_game(client)

    with patch(
        "app.request_nvidia_word",
        side_effect=["GARDEN", "ORANGE"],
    ) as request_word:
        start = client.post(
            "/api/solo",
            headers=auth(token),
            json={"age": 10, "excluded_words": ["garden", "bad"]},
        )

    assert start.status_code == 200
    assert request_word.call_count == 2
    assert request_word.call_args_list[0].args == (["GARDEN", "BAD"], 6, 7)
    assert request_word.call_args_list[1].args == (["GARDEN", "BAD"], 6, 7)


def test_solo_uses_ai_word_and_hint_falls_back_when_ai_unavailable():
    client = create_client()
    token = create_game(client)

    with patch("app.request_nvidia_word", return_value="PUZZLE"):
        start = client.post(
            "/api/solo",
            headers=auth(token),
            json={"age": 10},
        )
    assert start.status_code == 200
    assert start.json["mode"] == "solo"
    assert start.json["secret_word"] is None

    with patch("app.request_nvidia_hint", return_value=None):
        hint = client.post("/api/hint", headers=auth(token), json={})
    assert hint.status_code == 200
    assert hint.json["hint_source"] == "fallback"
    assert hint.json["hint_used"] is True


def test_solo_skips_words_from_persisted_browser_history():
    client = create_client()
    token = create_game(client)

    with patch(
        "app.request_nvidia_word",
        side_effect=["GARDEN", "ORANGE"],
    ) as request_word:
        start = client.post(
            "/api/solo",
            headers=auth(token),
            json={"level": "medium", "excluded_words": ["garden", "bad"]},
        )

    assert start.status_code == 200
    assert request_word.call_count == 2
    assert request_word.call_args_list[0].args == (["GARDEN", "BAD"], 6, 7)
    assert request_word.call_args_list[1].args == (["GARDEN", "BAD"], 6, 7)


def test_api_requires_a_valid_game_token():
    response = create_client().get("/api/state")

    assert response.status_code == 401
    assert response.json["error"] == "Game session is missing or expired."


def test_rate_limiting_is_disabled_in_development(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    app = create_app({"TESTING": True})

    assert app.config["RATELIMIT_ENABLED"] is False


def test_rate_limiting_is_enabled_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    app = create_app({"TESTING": True})

    assert app.config["RATELIMIT_ENABLED"] is True



def test_cors_allows_configured_frontend_origin():
    client = create_app(
        {
            "TESTING": True,
            "FRONTEND_ORIGIN": "https://guesstheword-game.vercel.app",
        }
    ).test_client()

    response = client.options(
        "/api/state",
        headers={
            "Origin": "https://guesstheword-game.vercel.app",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 204
    assert response.headers["Access-Control-Allow-Origin"] == (
        "https://guesstheword-game.vercel.app"
    )
