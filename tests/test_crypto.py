import crypto


def test_round_trip_with_unicode():
    token = crypto.encrypt("пароль-123")

    assert token != "пароль-123"
    assert crypto.decrypt(token) == "пароль-123"


def test_same_text_gives_different_tokens():
    assert crypto.encrypt("x") != crypto.encrypt("x")
