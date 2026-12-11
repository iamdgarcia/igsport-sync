"""Unofficial iGPSPORT API client.

iGPSPORT has no official public API. This client follows the endpoints used
by the community tools (intervalssync, running_page/igpsport_sync):

- International: POST ``i.igpsport.com/Auth/Login`` returns a ``loginToken``
  cookie; URL-decoded, it is used as a Bearer token. Activity data lives on
  ``prod.en.igpsport.com/service/web-gateway/web-analyze/activity/``.
- China: POST ``prod.zh.igpsport.com/service/auth/account/login`` with
  ``{appId, username, password}`` returns ``data.access_token``. Activity
  data lives on ``prod.zh.igpsport.com/service/web-gateway/web-analyze/activity/``.

The international list/detail/download paths were verified to exist (they
answer with an auth error instead of 404 when called without a token); the
login step needs a real account to test end to end, so ``--auth-url`` and
``--base-url`` overrides are provided if iGPSPORT moves things.
"""

from __future__ import annotations

from urllib.parse import unquote

import requests

APP_ID = "igpsport-web"

REGIONS = {
    "intl": {
        "auth_url": "https://i.igpsport.com/Auth/Login",
        "api_base": "https://prod.en.igpsport.com/service",
        "list_path": "/web-gateway/web-analyze/activity/Activity/ActivityList",
        "detail_path": "/web-gateway/web-analyze/activity/queryActivityDetail",
        "download_path": "/web-gateway/web-analyze/activity/getDownloadUrl",
    },
    "china": {
        "auth_url": "https://prod.zh.igpsport.com/service/auth/account/login",
        "api_base": "https://prod.zh.igpsport.com/service",
        "list_path": "/web-gateway/web-analyze/activity/queryMyActivity",
        "detail_path": "/web-gateway/web-analyze/activity/queryActivityDetail",
        "download_path": "/web-gateway/web-analyze/activity/getDownloadUrl",
    },
}

DEFAULT_TIMEOUT = 30


class IgpsportError(Exception):
    """Any iGPSPORT API failure."""


class AuthError(IgpsportError):
    """Login failed, or the token was rejected/expired."""


def _first(mapping, *names):
    """First non-None value among several possible field names."""
    if not isinstance(mapping, dict):
        return None
    for name in names:
        if mapping.get(name) is not None:
            return mapping[name]
    return None


def _distance_km(value):
    """Ride distance from the API: metres when large, km when small.

    The list/detail responses carry the distance as a bare number; values
    above 500 can only be metres for a real ride.
    """
    if value is None:
        return None
    value = float(value)
    return round(value / 1000, 2) if value > 500 else round(value, 2)


def normalize_activity(row):
    """One activity-list row -> stable dict.

    Accepts both casings: the international API uses PascalCase
    (``RideId``, ``StartTime``) and the China API uses camelCase
    (``rideId``, ``startTime``).
    """
    ride_id = _first(row, "rideId", "RideId", "rideID")
    start = _first(row, "startTime", "StartTime")
    distance = _first(row, "rideDistance", "RideDistance")
    title = _first(row, "title", "Title")
    date = start[:10] if isinstance(start, str) and len(start) >= 10 else None
    return {
        "ride_id": int(ride_id) if ride_id is not None else None,
        "title": title,
        "start_time": start,
        "date": date,
        "distance_km": _distance_km(distance),
    }


def extract_token_from_login(response, session_cookies):
    """Find the bearer token in a login response.

    International: ``loginToken`` cookie, URL-decoded. China: JSON
    ``data.access_token``. Either shape is accepted on either region.
    """
    cookie = None
    try:
        cookie = session_cookies.get("loginToken")
    except Exception:
        cookie = None
    if not cookie:
        try:
            cookie = response.cookies.get("loginToken")
        except Exception:
            cookie = None
    if cookie:
        return unquote(cookie)
    try:
        data = response.json().get("data") or {}
    except ValueError:
        data = {}
    return _first(data, "access_token", "token", "accessToken")


class IgpsportClient:
    """Minimal client: login, list activities, fetch FIT download URLs."""

    def __init__(self, region="intl", auth_url=None, api_base=None,
                 timeout=DEFAULT_TIMEOUT):
        if region not in REGIONS:
            raise ValueError(f"unknown region {region!r}; use one of: "
                             + ", ".join(sorted(REGIONS)))
        cfg = REGIONS[region]
        self.region = region
        self.auth_url = auth_url or cfg["auth_url"]
        self.api_base = (api_base or cfg["api_base"]).rstrip("/")
        self.list_path = cfg["list_path"]
        self.detail_path = cfg["detail_path"]
        self.download_path = cfg["download_path"]
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "igpsport-sync/0.1.0"})
        self.token = None

    def _auth_headers(self):
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    def _check(self, response):
        if response.status_code in (401, 403):
            raise AuthError(
                f"request rejected (HTTP {response.status_code}); the token "
                "may be expired — log in again")
        if response.status_code >= 400:
            raise IgpsportError(
                f"request failed (HTTP {response.status_code}): "
                f"{response.text[:200]}")

    def login(self, email, password):
        """Log in and store the bearer token. Returns the token."""
        if self.region == "china":
            payload = {"appId": APP_ID, "username": email, "password": password}
        else:
            payload = {"username": email, "password": password}
        try:
            response = self.session.post(
                self.auth_url, json=payload, timeout=self.timeout)
        except requests.RequestException as exc:
            raise AuthError(f"login request failed: {exc}") from exc
        if response.status_code in (401, 403):
            raise AuthError("login rejected (HTTP %s); check email/password"
                            % response.status_code)
        if response.status_code >= 400:
            raise AuthError(f"login failed (HTTP {response.status_code})")
        token = extract_token_from_login(response, self.session.cookies)
        if not token:
            raise AuthError("login response did not contain a token")
        self.token = token
        return token

    def list_activities(self, start=None, end=None, page_size=50, limit=None):
        """All activities in [start, end] (YYYY-MM-DD, inclusive).

        Pages through the list endpoint. The server is also asked to filter
        by date; results are filtered client-side as well, because not every
        endpoint honours the range.
        """
        if not self.token:
            raise AuthError("not logged in; call login() first")
        activities, page, total_pages = [], 1, None
        while True:
            params = {"pageNo": page, "pageSize": page_size, "sort": 1}
            if start:
                params["beginTime"] = start
            if end:
                params["endTime"] = end
            try:
                response = self.session.get(
                    self.api_base + self.list_path, params=params,
                    headers=self._auth_headers(), timeout=self.timeout)
            except requests.RequestException as exc:
                raise IgpsportError(f"activity list request failed: {exc}") from exc
            self._check(response)
            try:
                data = response.json().get("data") or {}
            except ValueError as exc:
                raise IgpsportError("activity list returned non-JSON") from exc
            rows = data.get("rows") or data.get("Rows") or []
            if isinstance(data, list):
                rows = data
            total_pages = _first(data, "totalPage", "TotalPage") or total_pages
            for row in rows:
                activity = normalize_activity(row)
                if activity["ride_id"] is None:
                    continue
                if start and activity["date"] and activity["date"] < start:
                    continue
                if end and activity["date"] and activity["date"] > end:
                    continue
                activities.append(activity)
                if limit and len(activities) >= limit:
                    return activities
            if total_pages is not None and page >= int(total_pages):
                break
            if not rows:
                break
            page += 1
            if page > 1000:  # safety valve against a broken paginator
                break
        return activities

    def activity_detail(self, ride_id):
        """Detail for one ride; carries the ``fitUrl`` among other fields."""
        try:
            response = self.session.get(
                f"{self.api_base}{self.detail_path}/{ride_id}",
                headers=self._auth_headers(), timeout=self.timeout)
        except requests.RequestException as exc:
            raise IgpsportError(f"activity detail request failed: {exc}") from exc
        self._check(response)
        try:
            return response.json().get("data") or {}
        except ValueError as exc:
            raise IgpsportError("activity detail returned non-JSON") from exc

    def get_download_url(self, ride_id):
        """Direct FIT download URL for one ride."""
        try:
            response = self.session.get(
                f"{self.api_base}{self.download_path}/{ride_id}",
                headers=self._auth_headers(), timeout=self.timeout)
        except requests.RequestException as exc:
            raise IgpsportError(f"download URL request failed: {exc}") from exc
        self._check(response)
        try:
            data = response.json().get("data")
        except ValueError as exc:
            raise IgpsportError("download URL response was non-JSON") from exc
        if isinstance(data, str) and data.startswith("http"):
            return data
        if isinstance(data, dict):
            url = _first(data, "url", "fitUrl", "FitUrl", "downloadUrl")
            if url:
                return url
        detail = self.activity_detail(ride_id)
        url = _first(detail, "fitUrl", "FitUrl", "url")
        if not url:
            raise IgpsportError(f"no FIT download URL for ride {ride_id}")
        return url

    def download_fit(self, ride_id, dest_path):
        """Download one ride's FIT file to ``dest_path``.

        The download URL is normally a signed link, so it is fetched without
        the auth header first; if that is rejected, retry with it.
        """
        url = self.get_download_url(ride_id)
        response = self.session.get(url, timeout=self.timeout, stream=True)
        if response.status_code in (401, 403):
            response = self.session.get(
                url, headers=self._auth_headers(),
                timeout=self.timeout, stream=True)
        if response.status_code >= 400:
            raise IgpsportError(
                f"FIT download failed (HTTP {response.status_code})")
        with open(dest_path, "wb") as handle:
            for chunk in response.iter_content(chunk_size=1 << 16):
                if chunk:
                    handle.write(chunk)
        return dest_path
