from unittest.mock import patch

import pytest

from app import create_app, request_nvidia_word


def test_setup_page_renders():
    client = create_app().test_client()

    response = client.get("/")

    assert response.status_code == 200
    assert b"Word Duel" in response.data
    assert b"Choose your mode" in response.data
    assert b"Solo Player" in response.data
    assert b"Two Players" in response.data


def test_solo_difficulty_menu_shows_word_ranges():
    response = create_app().test_client().get("/solo")

    assert response.status_code == 200
    assert b"Easy" in response.data
    assert b"3-5 letters" in response.data
    assert b"Medium" in response.data
    assert b"6-7 letters" in response.data
    assert b"Hard" in response.data
    assert b"8-9 letters" in response.data


@pytest.mark.parametrize(
    ("level", "word", "min_length", "max_length"),
    [
        ("easy", "ORBIT", 3, 5),
        ("medium", "PLANET", 6, 7),
        ("hard", "ELEPHANT", 8, 9),
    ],
)
def test_solo_level_sets_ai_word_length(
    level,
    word,
    min_length,
    max_length,
):
    client = create_app().test_client()

    with patch("app.request_nvidia_word", return_value=word) as request_word:
        response = client.post(
            "/solo",
            data={"level": level},
            follow_redirects=True,
        )

    assert response.status_code == 200
    request_word.assert_called_once_with([], min_length, max_length)
    with client.session_transaction() as session:
        assert session["secret_word"] == word
        assert session["level"] == level


def test_solo_starts_with_ai_word():
    client = create_app().test_client()

    with patch("app.request_nvidia_word", return_value="NEBULA"):
        response = client.post(
            "/solo",
            data={"level": "medium"},
            follow_redirects=True,
        )

    assert response.status_code == 200
    assert b"Enter your guess" in response.data
    assert b"AI provided" in response.data
    with client.session_transaction() as session:
        assert session["mode"] == "solo"
        assert session["word_source"] == "nvidia"
        assert session["secret_word"] == "NEBULA"
        assert session["level"] == "medium"


def test_solo_uses_nvidia_generated_word():
    client = create_app().test_client()

    with patch("app.request_nvidia_word", return_value="ROCKET"):
        response = client.post(
            "/solo",
            data={"level": "medium"},
            follow_redirects=True,
        )

    assert response.status_code == 200
    assert b"AI provided" in response.data
    with client.session_transaction() as session:
        assert session["mode"] == "solo"
        assert session["secret_word"] == "ROCKET"
        assert session["word_source"] == "nvidia"


def test_solo_handles_nvidia_response_without_text():
    with (
        patch.dict("os.environ", {"NVIDIA_API_KEY": "test-key"}),
        patch("app.open_nvidia_request") as open_request,
    ):
        open_request.return_value.__enter__.return_value = iter(
            [
                b'data: {"choices":[{"delta":{"reasoning_content":"thinking"}}]}\n',
                b"data: [DONE]\n",
            ]
        )

        assert request_nvidia_word() is None


def test_solo_shows_error_instead_of_using_a_hardcoded_word():
    client = create_app().test_client()

    with patch("app.request_nvidia_word", return_value=None):
        response = client.post("/solo", data={"level": "easy"})

    assert response.status_code == 503
    assert b"AI couldn&#39;t provide a new word" in response.data
    assert b"Built-in fallback" not in response.data
    assert b"8-9 letters" in response.data


def test_solo_retries_a_recent_word_and_saves_a_new_one():
    client = create_app().test_client()
    with client.session_transaction() as session:
        session["recent_solo_words"] = ["PUZZLE"]

    with patch(
        "app.request_nvidia_word",
        side_effect=["PUZZLE", "GALAXY"],
    ) as request_word:
        response = client.post(
            "/solo",
            data={"level": "medium"},
            follow_redirects=True,
        )

    assert response.status_code == 200
    assert request_word.call_count == 2
    request_word.assert_called_with(["PUZZLE"], 6, 7)
    with client.session_transaction() as session:
        assert session["secret_word"] == "GALAXY"
        assert session["recent_solo_words"] == ["PUZZLE", "GALAXY"]


def test_solo_reads_generated_word_from_stream():
    with (
        patch.dict("os.environ", {"NVIDIA_API_KEY": "test-key"}),
        patch("app.open_nvidia_request") as open_request,
    ):
        open_request.return_value.__enter__.return_value = iter(
            [
                b'data: {"choices":[{"delta":{"content":"PLAN"}}]}\n',
                b'data: {"choices":[{"delta":{"content":"ET"}}]}\n',
                b"data: [DONE]\n",
            ]
        )

        assert request_nvidia_word() == "PLANET"


def test_player_can_set_word_and_make_correct_guess():
    client = create_app().test_client()

    setup_response = client.post("/setup", data={"word": "planet"})
    guess_response = client.post("/guess", data={"word": "planet"}, follow_redirects=True)

    assert setup_response.status_code == 302
    assert guess_response.status_code == 200
    assert b"You found it!" in guess_response.data
    assert b"PLANET" in guess_response.data


def test_wrong_length_guess_shows_error():
    client = create_app().test_client()
    client.post("/setup", data={"word": "planet"})

    response = client.post("/guess", data={"word": "mars"})

    assert response.status_code == 200
    assert b"must contain 6 letters" in response.data


def test_reset_returns_to_setup():
    client = create_app().test_client()
    client.post("/setup", data={"word": "planet"})

    response = client.post("/reset", follow_redirects=True)

    assert response.status_code == 200
    assert b"Choose your mode" in response.data


def test_hint_reports_repeating_letter():
    client = create_app().test_client()
    client.post("/setup", data={"word": "letter"})

    with patch("app.request_nvidia_hint", return_value=None):
        response = client.post("/hint", follow_redirects=True)

    assert response.status_code == 200
    assert b"appears 2 times." in response.data
    assert b"Fallback hint:" in response.data
    with client.session_transaction() as session:
        assert session["hint"] == "The letter 'E' appears 2 times."
        assert session["hint_source"] == "fallback"


def test_hint_reports_no_repeating_letters():
    client = create_app().test_client()
    client.post("/setup", data={"word": "planet"})

    with patch("app.request_nvidia_hint", return_value=None):
        response = client.post("/hint", follow_redirects=True)

    assert response.status_code == 200
    assert b"This word has no repeated letters." in response.data


def test_hint_uses_ai_hint():
    client = create_app().test_client()
    client.post("/setup", data={"word": "planet"})

    with patch(
        "app.request_nvidia_hint",
        return_value="You can often see it in the night sky.",
    ) as nvidia_hint:
        response = client.post("/hint", follow_redirects=True)

    assert response.status_code == 200
    assert b"AI hint:" in response.data
    assert b"night sky" in response.data
    nvidia_hint.assert_called_once_with("PLANET", [])
    with client.session_transaction() as session:
        assert session["hint_source"] == "nvidia"


def test_only_one_hint_is_allowed_per_game():
    client = create_app().test_client()
    client.post("/setup", data={"word": "planet"})

    with patch(
        "app.request_nvidia_hint",
        return_value="You can often see it in the night sky.",
    ) as nvidia_hint:
        first_response = client.post("/hint", follow_redirects=True)
        second_response = client.post("/hint", follow_redirects=True)

    assert b"AI hint:" in first_response.data
    assert b"Ask AI for a hint" not in second_response.data
    assert b"You can often see it in the night sky." in second_response.data
    nvidia_hint.assert_called_once_with("PLANET", [])
