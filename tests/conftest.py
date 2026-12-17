import json
import os
import re
import subprocess
from urllib.parse import urlsplit

import pytest

DATABASES = {
    "TEST_DATABASE_URL": "queue_test",
    "CONNECT_TEST_DATABASE_URL": "connect_test",
    "WORKER_TEST_DATABASE_URL": "worker_test",
    "JOURNEY_TEST_DATABASE_URL": "journey_test",
}


def validate_test_database_url(value: str, database: str, port: int) -> None:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "postgresql"
        or parsed.username != "postgres"
        or not parsed.password
        or parsed.hostname != "127.0.0.1"
        or parsed.port != port
        or parsed.netloc != f"postgres:{parsed.password}@127.0.0.1:{port}"
        or parsed.path != f"/{database}"
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Database URL is not the designated disposable loopback database")


@pytest.fixture(scope="session", autouse=True)
def guard_disposable_databases() -> None:
    configured = {name: os.environ[name] for name in DATABASES if name in os.environ}
    if not configured:
        return
    container = os.environ.get("GROCER_TEST_CONTAINER", "")
    if not re.fullmatch(r"[a-f0-9]{12,64}", container):
        raise ValueError("A disposable test container ID is required")
    result = subprocess.run(
        [
            "docker", "inspect", "--format",
            (
                '{{json .NetworkSettings.Ports}}|{{json .HostConfig.Binds}}|'
                '{{json .HostConfig.Mounts}}|'
                '{{index .Config.Labels "grocer.synthetic-test"}}|{{.State.Running}}'
            ),
            container,
        ],
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    ports, binds, mounts, label, running = result.stdout.strip().split("|")
    mapping = json.loads(ports).get("5432/tcp")
    if (
        json.loads(binds)
        or json.loads(mounts)
        or label != "true"
        or running != "true"
        or not isinstance(mapping, list)
        or len(mapping) != 1
        or mapping[0].get("HostIp") != "127.0.0.1"
    ):
        raise ValueError("Test container is not an isolated loopback PostgreSQL container")
    port = int(mapping[0]["HostPort"])
    for name, value in configured.items():
        validate_test_database_url(value, DATABASES[name], port)
