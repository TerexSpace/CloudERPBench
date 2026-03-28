import importlib.util
import os
import tempfile
from pathlib import Path

import httpx
import pytest

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.gettempdir()}/p1_test.db"

MAIN_PATH = Path(__file__).resolve().parent.parent / "apps" / "p1-monolith" / "app" / "main.py"
spec = importlib.util.spec_from_file_location("p1_main", MAIN_PATH)
module = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(module)
app = module.app
SQLModel = module.SQLModel
engine = module.engine


def setup_module():
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio("asyncio")
async def test_order_allocation_flow():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        replenish = await client.post(
            "/inventory/replenish",
            json={"sku": "SKU-1", "on_hand": 10, "reorder_point": 2},
        )
        assert replenish.status_code == 200

        order = await client.post("/orders", json={"sku": "SKU-1", "quantity": 3})
        assert order.status_code == 200
        assert order.json()["status"] == "allocated"

        summary = (await client.get("/inventory/summary")).json()
        remaining = [i for i in summary["items"] if i["sku"] == "SKU-1"][0]["on_hand"]
        assert remaining == 7
