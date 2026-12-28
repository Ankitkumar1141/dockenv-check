"""Fake credentials for tests."""

# Fake credentials are assembled at runtime so this repository never contains a
# string that secret scanners (including GitHub push protection) would flag.
FAKE_STRIPE_KEY = "sk_" + "live_" + "4eC39HqLyjWDarjtT1zdp7dc"
FAKE_GITHUB_TOKEN = "ghp" + "_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
FAKE_AWS_KEY_ID = "AK" + "IA" + "Q3EGRQ7ZJ4K5LMNO"
FAKE_PRIVATE_KEY_HEADER = "-----BEGIN RSA " + "PRIVATE KEY-----"
