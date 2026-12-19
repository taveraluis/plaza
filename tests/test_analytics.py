import httpx

from app.config import get_settings


def test_storefront_only(client, monkeypatch):
    assert "/analytics/" not in client.get("/").text
    assert client.get("/analytics/script.js").status_code == 404
    monkeypatch.setattr(get_settings(), "umami_website_id", "site")
    assert client.get("/").text.count('data-website-id="site"') == 2
    for page in ("/login", "/register", "/account", "/admin", "/shops/pastrypastry/cart"):
        assert "/analytics/" not in client.get(page, follow_redirects=False).text


def test_collector(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "umami_website_id", "site")

    async def upstream(self, method, url, headers, content):
        assert "authorization" not in headers and "cookie" not in headers
        assert url.startswith("http://host.docker.internal:3003/api/")
        return httpx.Response(200, json={"replayEnabled": True, "heatmapEnabled": True})

    monkeypatch.setattr(httpx.AsyncClient, "request", upstream)
    assert client.get("/analytics/mcp").status_code == 404
    assert client.get("/analytics/api/websites/other/recorder").status_code == 404
    config = client.get("/analytics/api/websites/site/recorder").json()
    assert config["heatmapEnabled"] and not config["replayEnabled"]
    for kind, site, status in [("record", "site", 400), ("heatmap", "other", 400),
                               ("heatmap", "site", 200), ("event", "site", 200)]:
        path = "send" if kind == "event" else "record"
        response = client.post("/analytics/api/" + path,
                               headers={"Authorization": "test", "Cookie": "private=1"},
                               json={"type": kind, "payload": {"website": site}})
        assert response.status_code == status
