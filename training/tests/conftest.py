"""A real server on this machine, with a few easy training missions."""

import json
import os
import threading
import time

import pytest
import uvicorn

from roverops_env import ROOT, RoverEnv

EXAMPLE = json.loads((ROOT / "missions" / "examples" / "around-the-rock.json").read_text())


@pytest.fixture(scope="session")
def missions(tmp_path_factory):
    folder = tmp_path_factory.mktemp("missions")
    rock = {**EXAMPLE, "id": "t2-1"}
    open_field = {**EXAMPLE, "id": "t1-2", "tier": 1, "hazards": [], "battery_percent": 100}
    for mission in (rock, open_field):
        (folder / f"{mission['id']}.json").write_text(json.dumps(mission))
    return folder


@pytest.fixture(scope="session")
def address(missions):
    os.environ["ROVEROPS_MISSIONS"] = str(missions)  # The app reads it when it is imported.
    from roverops_env.server import app as server_app

    server = uvicorn.Server(uvicorn.Config(server_app.app, port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def env(address):
    with RoverEnv(base_url=address).sync() as client:
        yield client
