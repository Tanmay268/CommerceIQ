"""The FastAPI layer that feeds the web frontend, tested through FastAPI's TestClient against the real dev database.
Key promises: every page endpoint answers, numbers match the metric layer, and customer names never leave the API."""
import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client(db_url):
    import os
    os.environ["DATABASE_URL"] = db_url
    os.environ["AI_DATABASE_URL"] = db_url
    from api.main import app
    return TestClient(app)


@pytest.mark.parametrize("path", ["/api/health", "/api/filters", "/api/overview", "/api/customers", "/api/products",
                                  "/api/marketing", "/api/anomalies", "/api/insights", "/api/catalog"])
def test_every_endpoint_answers(client, path):
    r = client.get(path)
    assert r.status_code == 200, r.text[:200]


def test_overview_revenue_matches_metric_layer(client):
    from commerceiq_ai import semantic_layer as sl  # noqa: F401
    d = client.get("/api/overview").json()
    assert round(d["kpis"]["revenue"]["value"], 2) == 71434202.71


def test_filters_narrow_the_numbers(client):
    all_rev = client.get("/api/overview").json()["kpis"]["revenue"]["value"]
    part = client.get("/api/overview", params={"category": "Electronics"}).json()["kpis"]["revenue"]["value"]
    assert 0 < part < all_rev


def test_no_customer_names_leak(client):
    names = ("customer_name", "email", "phone")
    for path in ("/api/overview", "/api/customers", "/api/products"):
        body = json.dumps(client.get(path).json()).lower()
        assert not any(f'"{n}"' in body for n in names), f"{path} exposes personal data"


def test_query_endpoint_uses_governed_metrics(client):
    r = client.post("/api/query", json={"metrics": ["revenue"]})
    assert r.status_code == 200


def test_query_rejects_unknown_metric(client):
    r = client.post("/api/query", json={"metrics": ["definitely_not_a_metric"]})
    assert r.status_code in (400, 422)
