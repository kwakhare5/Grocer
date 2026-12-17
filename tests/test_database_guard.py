import pytest
from conftest import validate_test_database_url


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://postgres:synthetic@db.example:5432/queue_test",
        "postgresql://postgres:synthetic@127.0.0.1:12345,db.example:5432/queue_test",
        "postgresql://postgres:synthetic@127.0.0.1:12345/queue_test?host=db.example",
        "postgresql://postgres:synthetic@localhost:12345/queue_test",
        "postgresql://postgres:synthetic@127.0.0.1:12345/other",
    ],
)
def test_database_guard_rejects_unsafe_urls(url: str) -> None:
    with pytest.raises(ValueError):
        validate_test_database_url(url, "queue_test", 12345)


def test_database_guard_accepts_exact_designated_loopback_url() -> None:
    validate_test_database_url(
        "postgresql://postgres:synthetic@127.0.0.1:12345/queue_test",
        "queue_test",
        12345,
    )
