#!/usr/bin/env python3
"""Deploy the 建築 法律しらべ Worker to Cloudflare via the REST API.

This is the API equivalent of `wrangler deploy` for this project
(worker name: kenchiku-houritsu-shirabe, main module src/index.js,
static assets in public/ with an ASSETS binding). It exists so the
deploy can run with the Muse custom-connector credential
"custom.cloudflare" (an API token with Workers permissions) instead
of an interactive wrangler login.

Credential handling follows the exact pattern of
~/workspace/custom-connectors/custom.gemini-api/bin/gemini.py:
the surrogate from dynamic_credentials.add_surrogate_to_request is
placed as `Authorization: Bearer ...` on requests to
api.cloudflare.com only. The credential/surrogate is never printed.

Usage:
  deploy_api.py --dry-run   # local only: manifest, hashes, multipart
                            # bodies, planned requests. No network,
                            # no credential access.
  deploy_api.py             # real deploy.

Protocol sources (checked 2026-12-02):
  * Direct Upload guide:
    https://developers.cloudflare.com/workers/static-assets/direct-upload/
  * API reference, Create Worker Assets Upload Session:
    POST /accounts/{account_id}/workers/scripts/{script_name}/assets-upload-session
    https://developers.cloudflare.com/api/resources/workers/subresources/scripts/subresources/assets/subresources/upload/methods/create/
  * API reference, Upload Worker Assets:
    POST /accounts/{account_id}/workers/assets/upload
    https://developers.cloudflare.com/api/resources/workers/subresources/assets/
  * Workers for Platforms static-assets doc (file-field format):
    https://developers.cloudflare.com/cloudflare-for-platforms/workers-for-platforms/configuration/static-assets/

Deviations from the original task brief, per the docs above:
  * The manifest is submitted to the per-script
    `assets-upload-session` endpoint, NOT to the upload endpoint.
  * In the upload request each multipart part is named by the file's
    HASH (e.g. "36b8be012ee7..."), with the base64-encoded file bytes
    as the value and the file's MIME type as the part Content-Type —
    not named by a base64-encoded manifest key.
  * The manifest hash is NOT a plain sha256 of the raw bytes. The
    canonical example in the Direct Upload guide computes
    sha256(base64(file_bytes) + extension_without_dot), hex digest
    truncated to 32 chars. (Wrangler uses BLAKE3 over the same input;
    the server treats the hash as an opaque client fingerprint, so
    self-consistency across deploys is what matters.)
  * The upload endpoint path in the API reference has no "/v1"
    suffix. If the first real run gets a 404 there, this script
    retries once against "/workers/assets/upload/v1" (the path the
    brief named) — watch for the "[fallback]" line in the output.
  * Asset-upload requests authenticate with the short-lived session
    JWT (Bearer), NOT with the account API token, so
    add_surrogate_to_request is deliberately not used for them.
"""

import argparse
import base64
import hashlib
import json
import mimetypes
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://api.cloudflare.com/client/v4"
CONNECTION = "custom.cloudflare"
HOSTS = ["api.cloudflare.com"]

WORKER_NAME = "kenchiku-houritsu-shirabe"
COMPATIBILITY_DATE = "2025-06-01"  # keep in sync with wrangler.toml
MAIN_MODULE = "index.js"
SUBDOMAIN_CANDIDATES = ["fuetas", "fueta-law", "fuetas-law"]

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PUBLIC_DIR = PROJECT_ROOT / "public"
SRC_DIR = PROJECT_ROOT / "src"

PLACEHOLDER_JWT = "<jwt-from-previous-step>"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


# ---------------------------------------------------------------------------
# HTTP plumbing
# ---------------------------------------------------------------------------

def _open(request, timeout):
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            return read_json_response(response)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            envelope = json.loads(raw)
        except json.JSONDecodeError:
            raise SystemExit(f"HTTP {e.code}: {raw[:500]}")
        errors = envelope.get("errors") or []
        detail = "; ".join(
            f"[{err.get('code')}] {err.get('message')}" for err in errors
        ) or raw[:500]
        raise SystemExit(f"HTTP {e.code} from Cloudflare API: {detail}")


def api_call(method, path, payload=None, raw=None, content_type=None,
             auth="connector", timeout=120):
    """One Cloudflare API call; returns the envelope's `result`.

    auth="connector": attach the custom.cloudflare surrogate
    (Authorization: Bearer) via add_surrogate_to_request.
    Asset uploads do NOT go through here — they use
    api_call_bearer() with the upload-session JWT instead, as the
    docs require. Neither credential is ever printed.
    """
    data = raw
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if content_type is not None:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(
        BASE + path, data=data, headers=headers, method=method
    )
    if auth == "connector":
        add_surrogate_to_request(request, CONNECTION, allowed_hosts=HOSTS)
    return _open(request, timeout)


def api_call_bearer(method, path, jwt, raw, content_type, timeout=600):
    """Asset-upload call authenticated with the session JWT."""
    request = urllib.request.Request(
        BASE + path, data=raw, method=method,
        headers={"Content-Type": content_type,
                 "Authorization": f"Bearer {jwt}"},
    )
    # Deliberately no add_surrogate_to_request: the docs require the
    # session JWT here, not the account API token.
    return _open(request, timeout)


def result_of(envelope, what):
    if not envelope.get("success", False):
        errors = envelope.get("errors") or []
        detail = "; ".join(
            f"[{err.get('code')}] {err.get('message')}" for err in errors
        ) or "no error detail"
        raise SystemExit(f"Cloudflare API error during {what}: {detail}")
    return envelope.get("result")


# ---------------------------------------------------------------------------
# Multipart construction (stdlib only, so --dry-run can size bodies exactly)
# ---------------------------------------------------------------------------

def build_multipart(parts):
    """parts: list of dicts {name, content_type, data(bytes), filename?}.

    Returns (body_bytes, content_type_header).
    """
    boundary = "----deployapi" + uuid.uuid4().hex
    body = bytearray()
    for part in parts:
        body += f"--{boundary}\r\n".encode("ascii")
        disposition = f'Content-Disposition: form-data; name="{part["name"]}"'
        if part.get("filename"):
            disposition += f'; filename="{part["filename"]}"'
        body += (disposition + "\r\n").encode("utf-8")
        if part.get("content_type"):
            body += f"Content-Type: {part['content_type']}\r\n".encode("ascii")
        body += b"\r\n"
        body += part["data"]
        body += b"\r\n"
    body += f"--{boundary}--\r\n".encode("ascii")
    return bytes(body), f"multipart/form-data; boundary={boundary}"


# ---------------------------------------------------------------------------
# Local project data
# ---------------------------------------------------------------------------

def file_hash(data: bytes, manifest_key: str) -> str:
    """Manifest hash, per the Direct Upload guide's canonical example:
    sha256 of (base64(file bytes) + extension without dot), hex,
    truncated to 32 characters."""
    ext = manifest_key.rsplit(".", 1)[-1] if "." in manifest_key else ""
    digest = hashlib.sha256(base64.b64encode(data) + ext.encode("ascii"))
    return digest.hexdigest()[:32]


def build_manifest():
    """Walk public/ -> ({manifest_key: {hash, size}}, {hash: Path}).

    Manifest keys are the paths the Worker serves, e.g. "/index.html",
    "/data/laws/325AC0000000201.json".
    """
    manifest = {}
    by_hash = {}
    for path in sorted(PUBLIC_DIR.rglob("*")):
        if not path.is_file():
            continue
        key = "/" + path.relative_to(PUBLIC_DIR).as_posix()
        data = path.read_bytes()
        h = file_hash(data, key)
        if h in by_hash:
            raise SystemExit(f"hash collision between {by_hash[h]} and {key}")
        manifest[key] = {"hash": h, "size": len(data)}
        by_hash[h] = path
    return manifest, by_hash


def asset_part(path: Path, hash_hex: str):
    """One multipart part for the assets upload: the field NAME is the
    file hash, the value is the base64-encoded file bytes, and the
    part Content-Type is the file's MIME type (docs: this type is
    attached when the asset is served)."""
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return {
        "name": hash_hex,
        "content_type": mime,
        "data": base64.b64encode(path.read_bytes()),
    }


def script_parts(completion_jwt: str):
    """Multipart parts for PUT /workers/scripts/{name}: the `metadata`
    part plus one part per JS module in src/."""
    metadata = {
        "main_module": MAIN_MODULE,
        "compatibility_date": COMPATIBILITY_DATE,
        "assets": {"jwt": completion_jwt},
        "bindings": [{"name": "ASSETS", "type": "assets"}],
    }
    parts = [{
        "name": "metadata",
        "content_type": "application/json",
        "data": json.dumps(metadata).encode("utf-8"),
    }]
    modules = sorted(SRC_DIR.glob("*.js"),
                     key=lambda p: (p.name != MAIN_MODULE, p.name))
    for module in modules:
        parts.append({
            "name": module.name,
            "filename": module.name,
            "content_type": "application/javascript+module",
            "data": module.read_bytes(),
        })
    return parts, metadata


# ---------------------------------------------------------------------------
# Deploy steps (real run)
# ---------------------------------------------------------------------------

def step_account():
    envelope = api_call("GET", "/accounts")
    accounts = result_of(envelope, "list accounts") or []
    if not accounts:
        raise SystemExit("Cloudflare account list is empty")
    account = accounts[0]
    print(f"account: {account.get('name')} ({account['id']})")
    return account["id"]


def step_subdomain(account_id):
    path = f"/accounts/{account_id}/workers/subdomain"
    try:
        envelope = api_call("GET", path)
        subdomain = (result_of(envelope, "get workers subdomain") or {}).get(
            "subdomain")
    except SystemExit:
        subdomain = None
    if subdomain:
        print(f"workers.dev subdomain: {subdomain} (already registered)")
        return subdomain
    for candidate in SUBDOMAIN_CANDIDATES:
        try:
            envelope = api_call("POST", path, payload={"subdomain": candidate})
            result = result_of(envelope, f"register subdomain {candidate}")
        except SystemExit as exc:
            print(f"  subdomain '{candidate}' not accepted ({exc}); trying next")
            continue
        subdomain = (result or {}).get("subdomain", candidate)
        print(f"workers.dev subdomain: {subdomain} (newly registered)")
        return subdomain
    raise SystemExit(
        "no workers.dev subdomain candidate was accepted: "
        + ", ".join(SUBDOMAIN_CANDIDATES))


def step_assets(account_id, manifest, by_hash):
    session_path = (
        f"/accounts/{account_id}/workers/scripts/{WORKER_NAME}"
        "/assets-upload-session"
    )
    envelope = api_call("POST", session_path, payload={"manifest": manifest})
    session = result_of(envelope, "create assets upload session") or {}
    upload_jwt = session.get("jwt")
    buckets = session.get("buckets") or []
    if not upload_jwt:
        raise SystemExit("assets upload session returned no jwt")

    if not buckets:
        # Nothing to upload: every file is already stored server-side.
        # Per the docs' official example, the session JWT then serves
        # as the completion token.
        print("assets: nothing to upload; session JWT is the completion token")
        return upload_jwt

    missing = sum(len(bucket) for bucket in buckets)
    print(f"assets: uploading {missing} file(s) in {len(buckets)} bucket(s)")
    completion_jwt = None
    for index, bucket in enumerate(buckets, 1):
        parts = [asset_part(by_hash[h], h) for h in bucket]
        body, content_type = build_multipart(parts)
        path = f"/accounts/{account_id}/workers/assets/upload?base64=true"
        try:
            envelope = api_call_bearer(
                "POST", path, upload_jwt, body, content_type)
        except SystemExit as exc:
            if not str(exc).startswith("HTTP 404"):
                raise
            # One retry against the "/v1" variant named in the brief;
            # the API reference documents the path without the suffix.
            print("  [fallback] retrying upload against .../upload/v1")
            envelope = api_call_bearer(
                "POST",
                f"/accounts/{account_id}/workers/assets/upload/v1?base64=true",
                upload_jwt, body, content_type)
        result = result_of(envelope, f"upload asset bucket {index}") or {}
        if result.get("jwt"):
            # Present once every manifest file has been uploaded:
            # this is the completion JWT.
            completion_jwt = result["jwt"]
        print(f"  bucket {index}/{len(buckets)} uploaded "
              f"({len(bucket)} file(s), {len(body)} bytes)")
    if not completion_jwt:
        raise SystemExit(
            "asset uploads finished but no completion JWT was returned")
    return completion_jwt


def step_script(account_id, completion_jwt):
    parts, _metadata = script_parts(completion_jwt)
    body, content_type = build_multipart(parts)
    path = f"/accounts/{account_id}/workers/scripts/{WORKER_NAME}"
    envelope = api_call("PUT", path, raw=body, content_type=content_type,
                        timeout=300)
    result_of(envelope, "upload worker script")
    print(f"script: {WORKER_NAME} uploaded and deployed "
          f"({len(parts)} parts, {len(body)} bytes)")


def step_enable_subdomain_route(account_id):
    path = f"/accounts/{account_id}/workers/scripts/{WORKER_NAME}/subdomain"
    envelope = api_call("POST", path, payload={"enabled": True})
    result_of(envelope, "enable workers.dev route")
    print("workers.dev route: enabled")


def step_verify(url):
    print(f"verifying {url} ...")
    for attempt in range(1, 13):
        try:
            request = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(request, timeout=30) as response:
                if response.status == 200:
                    print(f"verify: HTTP 200 on attempt {attempt}")
                    return True
                print(f"  attempt {attempt}: HTTP {response.status}")
        except Exception as exc:  # DNS/propagation lag is expected at first
            print(f"  attempt {attempt}: {type(exc).__name__}")
        time.sleep(5)
    print("verify: site did not return HTTP 200 yet "
          "(workers.dev propagation can lag); check the URL manually")
    return False


# ---------------------------------------------------------------------------
# Dry run
# ---------------------------------------------------------------------------

def dry_run():
    print("=== DRY RUN (no network calls, no credential access) ===")
    manifest, by_hash = build_manifest()
    total = sum(entry["size"] for entry in manifest.values())
    print(f"\n[manifest] {len(manifest)} files, {total} bytes total")
    for key in sorted(manifest):
        entry = manifest[key]
        print(f"  {key:45s} hash={entry['hash']} size={entry['size']}")

    print("\n[assets upload body] simulating one bucket with every file "
          "(worst case: nothing cached server-side)")
    parts = [asset_part(by_hash[entry["hash"]], entry["hash"])
             for entry in (manifest[k] for k in sorted(manifest))]
    body, content_type = build_multipart(parts)
    print(f"  parts: {len(parts)} (field name = file hash, "
          f"value = base64 bytes)")
    print(f"  multipart body: {len(body)} bytes, Content-Type: {content_type}")

    parts, metadata = script_parts(PLACEHOLDER_JWT)
    body, _ = build_multipart(parts)
    print(f"\n[script upload body] {len(parts)} parts, {len(body)} bytes")
    for part in parts:
        print(f"  part name={part['name']!r} "
              f"content_type={part['content_type']} bytes={len(part['data'])}")
    print(f"  metadata: {json.dumps(metadata)}")

    print("\n[planned API calls]")
    plan = [
        ("GET", "/accounts"),
        ("GET", "/accounts/{account_id}/workers/subdomain"),
        ("POST", "/accounts/{account_id}/workers/subdomain "
                 "(only if unset; tries fuetas, fueta-law, fuetas-law)"),
        ("POST", f"/accounts/{{account_id}}/workers/scripts/{WORKER_NAME}"
                 "/assets-upload-session  body={\"manifest\": {...}}"),
        ("POST", "/accounts/{account_id}/workers/assets/upload?base64=true "
                 "(Authorization: Bearer <session JWT>, one request "
                 "per bucket; skipped if buckets is empty)"),
        ("PUT", f"/accounts/{{account_id}}/workers/scripts/{WORKER_NAME} "
                "(multipart: metadata + src/*.js)"),
        ("POST", f"/accounts/{{account_id}}/workers/scripts/{WORKER_NAME}"
                 "/subdomain  body={\"enabled\": true}"),
        ("GET", f"https://{WORKER_NAME}.<subdomain>.workers.dev "
                "(public, unauthenticated, retried)"),
    ]
    for method, path in plan:
        print(f"  {method:4s} {path}")
    print(f"\nfinal URL (with first subdomain candidate): "
          f"https://{WORKER_NAME}.{SUBDOMAIN_CANDIDATES[0]}.workers.dev")
    print("=== dry run OK ===")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="build everything locally; no network calls")
    args = parser.parse_args()

    if args.dry_run:
        dry_run()
        return

    manifest, by_hash = build_manifest()
    print(f"manifest: {len(manifest)} files, "
          f"{sum(e['size'] for e in manifest.values())} bytes")
    account_id = step_account()
    subdomain = step_subdomain(account_id)
    completion_jwt = step_assets(account_id, manifest, by_hash)
    step_script(account_id, completion_jwt)
    step_enable_subdomain_route(account_id)
    url = f"https://{WORKER_NAME}.{subdomain}.workers.dev"
    print(f"\ndeployed: {url}")
    step_verify(url)


if __name__ == "__main__":
    main()
