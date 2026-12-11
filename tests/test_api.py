"""Tests for the API response parsing (offline: no network calls).

The international API uses PascalCase field names, the China API uses
camelCase; both shapes are accepted.
"""

import requests

from igpsport_sync.api import (
    IgpsportClient,
    extract_token_from_login,
    normalize_activity,
)


class FakeCookies(dict):
    def get(self, key, default=None):
        return super().get(key, default)


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, cookies=None):
        self.status_code = status_code
        self._json_data = json_data if json_data is not None else {}
        self.cookies = FakeCookies(cookies or {})
        self.text = ""

    def json(self):
        return self._json_data


class FakeSession:
    """Minimal stand-in for requests.Session, scripted per test."""

    def __init__(self, handler):
        self.handler = handler
        self.cookies = requests.cookies.RequestsCookieJar()
        self.headers = {}

    def post(self, url, **kwargs):
        return self.handler("POST", url, kwargs)

    def get(self, url, **kwargs):
        return self.handler("GET", url, kwargs)


def test_normalize_activity_camel_case():
    activity = normalize_activity({
        "rideId": 123, "title": "Morning Ride",
        "startTime": "2026-01-01T08:00:00", "rideDistance": 40000,
    })
    assert activity == {
        "ride_id": 123, "title": "Morning Ride",
        "start_time": "2026-01-01T08:00:00", "date": "2026-01-01",
        "distance_km": 40.0,
    }


def test_normalize_activity_pascal_case():
    activity = normalize_activity({
        "RideId": 456, "Title": "Evening Ride",
        "StartTime": "2026-01-02T18:30:00", "RideDistance": 25.5,
    })
    assert activity["ride_id"] == 456
    assert activity["date"] == "2026-01-02"
    assert activity["distance_km"] == 25.5  # already kilometres


def test_extract_token_from_login_cookie():
    jar = requests.cookies.RequestsCookieJar()
    jar.set("loginToken", "header%2Epayload%2Esignature")
    response = FakeResponse()
    assert extract_token_from_login(response, jar) == "header.payload.signature"


def test_extract_token_from_login_json():
    response = FakeResponse(json_data={"data": {"access_token": "tok-123"}})
    assert extract_token_from_login(response, FakeCookies()) == "tok-123"


def test_login_intl_uses_cookie_token():
    client = IgpsportClient(region="intl")
    jar = requests.cookies.RequestsCookieJar()
    jar.set("loginToken", "jwt%2Ehere")

    def handler(method, url, kwargs):
        assert method == "POST"
        assert url == "https://i.igpsport.com/Auth/Login"
        assert kwargs["json"] == {"username": "a@example.com",
                                  "password": "secret"}
        return FakeResponse()

    client.session = FakeSession(handler)
    client.session.cookies = jar
    assert client.login("a@example.com", "secret") == "jwt.here"
    assert client.token == "jwt.here"


def test_login_china_uses_json_token():
    client = IgpsportClient(region="china")

    def handler(method, url, kwargs):
        assert url == ("https://prod.zh.igpsport.com/service/auth/account/login")
        assert kwargs["json"] == {"appId": "igpsport-web",
                                  "username": "a@example.com",
                                  "password": "secret"}
        return FakeResponse(json_data={"data": {"access_token": "tok-xyz"}})

    client.session = FakeSession(handler)
    assert client.login("a@example.com", "secret") == "tok-xyz"


def test_list_paginates_and_filters_by_date():
    client = IgpsportClient(region="intl")
    client.token = "token"

    def handler(method, url, kwargs):
        page = kwargs["params"]["pageNo"]
        rows = [
            {"RideId": 1, "StartTime": "2026-01-01T08:00:00",
             "RideDistance": 40000},
            {"RideId": 2, "StartTime": "2026-01-05T08:00:00",
             "RideDistance": 30000},
        ] if page == 1 else [
            {"RideId": 3, "StartTime": "2026-01-10T08:00:00",
             "RideDistance": 50000},
        ]
        return FakeResponse(json_data={
            "data": {"rows": rows, "totalPage": 2, "pageNo": page}})

    client.session = FakeSession(handler)
    activities = client.list_activities(start="2026-01-01", end="2026-01-06")
    assert [a["ride_id"] for a in activities] == [1, 2]


def test_get_download_url_prefers_direct_url_then_detail():
    client = IgpsportClient(region="intl")
    client.token = "token"
    calls = []

    def handler(method, url, kwargs):
        calls.append(url)
        if url.endswith("/getDownloadUrl/7"):
            return FakeResponse(json_data={"data": "https://cdn.example/7.fit"})
        if url.endswith("/getDownloadUrl/8"):
            return FakeResponse(json_data={"data": {}})
        if url.endswith("/queryActivityDetail/8"):
            return FakeResponse(
                json_data={"data": {"fitUrl": "https://cdn.example/8.fit"}})
        raise AssertionError(f"unexpected URL {url}")

    client.session = FakeSession(handler)
    assert client.get_download_url(7) == "https://cdn.example/7.fit"
    assert client.get_download_url(8) == "https://cdn.example/8.fit"
    assert len(calls) == 3
