# Run this ONCE on your computer:   python generate_vapid_keys.py
# (needs:  pip install cryptography   - it is installed together with pywebpush)
# It prints two keys. Put them in Render > Environment:
#   VAPID_PRIVATE_KEY = the private one  (keep it secret!)
#   VAPID_PUBLIC_KEY  = the public one
#   VAPID_EMAIL       = mailto:your.email@gmail.com
import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


key = ec.generate_private_key(ec.SECP256R1())
private_bytes = key.private_numbers().private_value.to_bytes(32, "big")
public_bytes = key.public_key().public_bytes(
    serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
)

print("VAPID_PRIVATE_KEY =", b64url(private_bytes))
print("VAPID_PUBLIC_KEY  =", b64url(public_bytes))
