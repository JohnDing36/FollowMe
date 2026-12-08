from conftest import decode, request


def test_health_reports_database_and_model(app):
    response = request(app, "GET", "/healthz")

    assert response.status == 200
    body = decode(response)
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["model"] == "ready"
    assert body["service"] == "followme-cloud"


def test_health_degrades_when_model_is_not_configured(config, model):
    from dataclasses import replace

    from followme_server.api import Application

    unconfigured = Application(
        replace(config, maas_base_url="", maas_api_key=""),
        model=model,
    )

    body = decode(request(unconfigured, "GET", "/healthz"))

    assert body["status"] == "ok"
    assert body["model"] == "not-configured"


def test_overview_never_leaks_the_api_key(app):
    response = request(app, "GET", "/api/overview")

    body = decode(response)
    assert "sk-not-real" not in response.body.decode("utf-8")
    assert body["model_ready"] is True
    assert body["endpoint_host"] == "example.invalid"
    assert body["stats"]["sessions"] == 0


def test_unknown_api_path_returns_json_404(app):
    response = request(app, "GET", "/api/nope")

    assert response.status == 404
    assert decode(response)["error"]["code"] == "NOT_FOUND"


def test_index_page_is_served_as_html(app):
    response = request(app, "GET", "/")

    assert response.status == 200
    assert response.content_type.startswith("text/html")
    assert "FollowMe 云端服务" in response.body.decode("utf-8")


def test_every_response_carries_a_request_id(app):
    response = request(app, "GET", "/healthz")

    assert response.headers["X-Request-Id"]
    assert response.headers["Cache-Control"] == "no-store"
