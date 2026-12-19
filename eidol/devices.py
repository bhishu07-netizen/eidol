"""Other devices (iPad, phone, another laptop) reaching EIDOL over your Wi-Fi.

- They connect over HTTPS (needed for the microphone in browsers) using a certificate EIDOL makes for itself.
- They must be paired once with a 6-digit code shown on the home computer.
- You can see and revoke paired devices from the Mirror tab. Only the home computer sees the code.
"""
import datetime as dt
import hashlib
import ipaddress
import json
import secrets
import socket
import threading
import time
import uuid

from .config import DATA

FILE = DATA / "devices.json"
TLS = DATA / "tls"
_lock = threading.Lock()
_code = {"value": None, "fails": 0, "locked_until": 0.0}


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:  # noqa: BLE001
        return "127.0.0.1"


# ---------------------------------------------------------------- pairing code
def pairing_code(new: bool = False) -> str:
    if new or not _code["value"]:
        _code["value"] = f"{secrets.randbelow(1_000_000):06d}"
        _code["fails"] = 0
    return _code["value"]


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _load() -> list[dict]:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []


def _save(items):
    FILE.write_text(json.dumps(items, indent=1), encoding="utf-8")


def pair(code: str, device_name: str) -> str | None:
    """Returns a device token if the code is right."""
    if time.time() < _code["locked_until"]:
        return None
    if not secrets.compare_digest((code or "").strip(), pairing_code()):
        _code["fails"] += 1
        if _code["fails"] >= 8:                     # too many guesses: new code + 60 s lockout
            pairing_code(new=True)
            _code["locked_until"] = time.time() + 60
        return None
    token = secrets.token_urlsafe(32)
    with _lock:
        items = _load()
        items.append({"id": uuid.uuid4().hex[:8], "name": (device_name or "device")[:60], "hash": _hash(token),
                      "created": dt.datetime.now().isoformat(timespec="minutes"), "last_seen": ""})
        _save(items)
    pairing_code(new=True)                          # a code works once
    return token


def check(token: str | None) -> bool:
    if not token:
        return False
    h = _hash(token)
    with _lock:
        items = _load()
        for d in items:
            if secrets.compare_digest(d["hash"], h):
                now = dt.datetime.now().isoformat(timespec="minutes")
                if d.get("last_seen") != now:
                    d["last_seen"] = now
                    _save(items)
                return True
    return False


def listing() -> list[dict]:
    return [{k: d[k] for k in ("id", "name", "created", "last_seen")} for d in _load()]


def revoke(device_id: str) -> bool:
    with _lock:
        items = _load()
        keep = [d for d in items if d["id"] != device_id]
        _save(keep)
        return len(keep) != len(items)


# ---------------------------------------------------------------- HTTPS certificate
def certificate() -> tuple[str, str] | None:
    """Self-signed cert for this computer's LAN address (regenerated if the address changes)."""
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
    except ImportError:
        return None
    TLS.mkdir(parents=True, exist_ok=True)
    cert_f, key_f, ip_f = TLS / "cert.pem", TLS / "key.pem", TLS / "ip.txt"
    ip = lan_ip()
    if cert_f.exists() and key_f.exists() and ip_f.exists() and ip_f.read_text(encoding="utf-8") == ip:
        return str(cert_f), str(key_f)
    key = ec.generate_private_key(ec.SECP256R1())
    host = socket.gethostname()
    names = [x509.DNSName("localhost"), x509.DNSName(host), x509.DNSName(f"{host.split('.')[0]}.local"),
             x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    if ip != "127.0.0.1":
        names.append(x509.IPAddress(ipaddress.ip_address(ip)))
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EIDOL"),
                         x509.NameAttribute(NameOID.ORGANIZATION_NAME, "EIDOL (self-signed)")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=825))
            .add_extension(x509.SubjectAlternativeName(names), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    cert_f.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_f.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()))
    ip_f.write_text(ip, encoding="utf-8")
    return str(cert_f), str(key_f)
