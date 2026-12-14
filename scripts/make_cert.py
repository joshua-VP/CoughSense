"""Create a self-signed HTTPS certificate so phones can use the microphone.

Browsers only allow microphone access on https:// pages (or localhost), so the
Streamlit app is served over HTTPS (see .streamlit/config.toml). The certificate
covers localhost and this computer's current LAN IP addresses.
Re-run if the laptop's IP address changes. Output: certs/cert.pem, certs/key.pem
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import socket
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

ROOT = Path(__file__).resolve().parents[1]
CERT_DIR = ROOT / "certs"


def lan_ips() -> list[str]:
    ips = set()
    try:  # the interface used for outgoing traffic (no packet is actually sent)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.168.0.1", 1))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
        ips.add(info[4][0])
    # skip loopback and 169.254.x.x (link-local: adapters without a real network)
    return sorted(ip for ip in ips if not ip.startswith(("127.", "169.254.")))


def main() -> None:
    CERT_DIR.mkdir(exist_ok=True)
    ips = lan_ips()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CoughSense local")])
    san = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    san += [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips]
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .sign(key, hashes.SHA256()))
    (CERT_DIR / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (CERT_DIR / "key.pem").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption()))
    print(f"Certificate for localhost + {ips} -> {CERT_DIR.relative_to(ROOT)}/")
    for ip in ips:
        print(f"  Phone URL: https://{ip}:8501")


if __name__ == "__main__":
    main()
