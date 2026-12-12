# Saree Router (private client test)

API-key authenticated image router. Main flow: client uploads a saree
photo (POST /v1/images/edits, task saree-to-model), Muse returns that
saree on a model with a white background, preserving its design.

Run: PORT=8765 python router.py  (stdlib only)
Keys are seeded from the KEYS_JSON env var (hashed keys only).
State lives in DATA_DIR. See /health and /v1/wake.
