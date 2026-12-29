from unittest.mock import patch

from app import create_app


def create_client():
    app = create_app({"TESTING": True, "RATELIMIT_ENABLED": False})
    return app.test_client()


def create_game(client):
    response = client.post("/api/session")
    assert response.status_code == 201
    return response.json["token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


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


def test_solo_uses_ai_word_and_hint_falls_back_when_ai_unavailable():
    client = create_client()
    token = create_game(client)

    with patch("app.request_nvidia_word", return_value="PUZZLE"):
        start = client.post(
            "/api/solo",
            headers=auth(token),
            json={"level": "medium"},
        )
    assert start.status_code == 200
    assert start.json["mode"] == "solo"
    assert start.json["secret_word"] is None

    with patch("app.request_nvidia_hint", return_value=None):
        hint = client.post("/api/hint", headers=auth(token), json={})
    assert hint.status_code == 200
    assert hint.json["hint_source"] == "fallback"
    assert hint.json["hint_used"] is True


def test_api_requires_a_valid_game_token():
    response = create_client().get("/api/state")

    assert response.status_code == 401
    assert response.json["error"] == "Game session is missing or expired."


def test_cors_allows_configured_frontend_origin():
    client = create_app(
        {
            "TESTING": True,
            "FRONTEND_ORIGIN": "https://guesstheword-game.vercel.app",
        }
    ).test_client()

    response = client.options(
        "/api/session",
        headers={
            "Origin": "https://guesstheword-game.vercel.app",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 204
    assert response.headers["Access-Control-Allow-Origin"] == (
        "https://guesstheword-game.vercel.app"
    )
