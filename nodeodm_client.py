"""NodeODM HTTP API client (https://github.com/OpenDroneMap/NodeODM/blob/master/docs/index.adoc).

Uses httpx for streaming uploads/downloads and strict URL/status handling.
"""
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import httpx

NODEODM_STATUS_CODES = {
    10: "QUEUED",
    20: "RUNNING",
    30: "FAILED",
    40: "COMPLETED",
    50: "CANCELED",
}


class NodeODMError(RuntimeError):
    """Raised when a NodeODM server returns an error or cannot be reached."""


def validate_nodeodm_url(url: str) -> str:
    import ipaddress

    clean = (url or "").strip().rstrip("/")
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("NodeODM URL must start with http:// or https:// and include a host.")
    if parsed.username or parsed.password:
        raise ValueError("NodeODM URL must not embed credentials; use the token field instead.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("NodeODM URL must include a valid hostname.")
    if host in ("metadata.google.internal", "metadata", "169.254.169.254"):
        raise ValueError("Cloud metadata / link-local hosts are not permitted for processing nodes.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise ValueError("Link-local, multicast, or unspecified IP addresses are not permitted.")
    except ValueError as exc:
        if "not permitted" in str(exc):
            raise
    return clean


class NodeODMClient:
    def __init__(self, base_url: str, token: str = "", timeout: float = 30.0):
        self.base_url = validate_nodeodm_url(base_url)
        self.token = (token or "").strip()
        self.timeout = timeout

    def _params(self, extra: dict | None = None) -> dict:
        params = dict(extra or {})
        if self.token:
            params["token"] = self.token
        return params

    def _request_json(self, method: str, path: str, **kwargs):
        url = f"{self.base_url}{path}"
        params = self._params(kwargs.pop("params", None))
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.request(method, url, params=params, **kwargs)
        except httpx.HTTPError as exc:
            raise NodeODMError(f"Cannot reach NodeODM at {self.base_url}: {exc}") from exc
        if resp.status_code >= 400:
            raise NodeODMError(f"NodeODM HTTP {resp.status_code}: {resp.text[:300]}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise NodeODMError(f"Invalid JSON response from NodeODM: {exc}") from exc
        if isinstance(data, dict) and data.get("error"):
            raise NodeODMError(str(data["error"]))
        return data

    def info(self) -> dict:
        return self._request_json("GET", "/info")

    def options(self) -> list:
        data = self._request_json("GET", "/options")
        return data if isinstance(data, list) else []

    def new_task_init(self, name: str, options_list: list[dict] | None = None) -> str:
        import json
        # NodeODM /task/new/init uses multer().none(), so options MUST be sent as
        # multipart/form-data rather than application/x-www-form-urlencoded.
        files = [("name", (None, (name or "AeroMap Task")[:120]))]
        if options_list:
            files.append(("options", (None, json.dumps(options_list))))
        data = self._request_json("POST", "/task/new/init", files=files)
        uuid = data.get("uuid") if isinstance(data, dict) else None
        if not uuid:
            raise NodeODMError("NodeODM did not return a task UUID.")
        return str(uuid)

    def upload_images(
        self,
        task_uuid: str,
        image_paths: list[Path],
        progress_cb: Callable[[int, int, str], None] | None = None,
    ):
        total = len(image_paths)
        with httpx.Client(timeout=max(self.timeout, 120.0)) as client:
            for idx, img_path in enumerate(image_paths, start=1):
                p = Path(img_path)
                with open(p, "rb") as fh:
                    files = {"images": (p.name, fh, "application/octet-stream")}
                    resp = client.post(
                        f"{self.base_url}/task/new/upload/{task_uuid}",
                        params=self._params(),
                        files=files,
                    )
                if resp.status_code >= 400:
                    raise NodeODMError(f"Upload failed for {p.name}: HTTP {resp.status_code} {resp.text[:200]}")
                payload = resp.json()
                if isinstance(payload, dict) and payload.get("error"):
                    raise NodeODMError(str(payload["error"]))
                if progress_cb:
                    progress_cb(idx, total, p.name)

    def commit_task(self, task_uuid: str):
        return self._request_json("POST", f"/task/new/commit/{task_uuid}")

    def task_info(self, task_uuid: str) -> dict:
        return self._request_json("GET", f"/task/{task_uuid}/info")

    def task_output(self, task_uuid: str, line: int = 0) -> list[str]:
        data = self._request_json("GET", f"/task/{task_uuid}/output", params={"line": max(0, int(line))})
        return [str(x) for x in data] if isinstance(data, list) else []

    def cancel_task(self, task_uuid: str):
        return self._request_json("POST", "/task/cancel", data={"uuid": task_uuid})

    def restart_task(self, task_uuid: str, options_list: list[dict] | None = None):
        import json
        form = {"uuid": task_uuid}
        if options_list is not None:
            form["options"] = json.dumps(options_list)
        return self._request_json("POST", "/task/restart", data=form)

    def remove_task(self, task_uuid: str):
        return self._request_json("POST", "/task/remove", data={"uuid": task_uuid})

    def download_all(self, task_uuid: str, dest_zip: Path):
        dest_zip = Path(dest_zip)
        dest_zip.parent.mkdir(parents=True, exist_ok=True)
        url = f"{self.base_url}/task/{task_uuid}/download/all.zip"
        try:
            with httpx.Client(timeout=max(self.timeout, 600.0)) as client:
                with client.stream("GET", url, params=self._params()) as resp:
                    if resp.status_code >= 400:
                        raise NodeODMError(f"Download failed: HTTP {resp.status_code}")
                    with open(dest_zip, "wb") as out:
                        for chunk in resp.iter_bytes(chunk_size=1024 * 1024):
                            out.write(chunk)
        except httpx.HTTPError as exc:
            raise NodeODMError(f"Download error from NodeODM: {exc}") from exc
        return dest_zip
