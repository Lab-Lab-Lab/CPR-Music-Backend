import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from teleband.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()
    yield
    cache.clear()


def test_password_guessing_is_rate_limited_per_username():
    user = UserFactory(username="target")
    user.set_password("right-password-1")
    user.save()
    client = APIClient()
    codes = [
        client.post(
            "/auth-token/", {"username": "Target", "password": f"guess{i}"}
        ).status_code
        for i in range(12)
    ]
    assert codes[:10] == [400] * 10
    assert codes[10:] == [429, 429]
    # even the right password is refused until the window passes
    assert (
        client.post(
            "/auth-token/", {"username": "target", "password": "right-password-1"}
        ).status_code
        == 429
    )
    # other accounts are unaffected
    other = UserFactory(username="other")
    other.set_password("pw-other-123")
    other.save()
    res = client.post("/auth-token/", {"username": "other", "password": "pw-other-123"})
    assert res.status_code == 200 and res.data["token"]
