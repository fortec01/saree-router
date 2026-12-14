#!/usr/bin/env python3
"""Saree API Router — private, API-key authenticated image router.

Routes image requests to a provider:
  saree-relay    (default, test days) -> queued, Muse fulfils via admin API
  fal-flux-pro   (after payment)      -> fal.ai, needs FAL_KEY
  replicate-flux (after payment)      -> Replicate, needs REPLICATE_API_TOKEN

Client keys can only generate/read their own jobs. Admin keys (Muse only)
can read the queue and complete jobs. Keys are stored SHA-256 hashed.
Stdlib only. See API.md."""
import base64, datetime, hashlib, hmac, json, os, re, secrets, time
import urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent
DATA = Path(os.environ.get("DATA_DIR", str(ROOT)))
DATA.mkdir(parents=True, exist_ok=True)
KEYS_F, QUEUE_F = DATA / "keys.json", DATA / "queue.json"
PORT = int(os.environ.get("PORT", "8765"))
# Seed keys from env on hosts with ephemeral disks (Render): KEYS_JSON holds
# the hashed-keys JSON; plaintext keys never reach the host.
if os.environ.get("KEYS_JSON"):
    try: KEYS_F.write_text(os.environ["KEYS_JSON"])
    except Exception: pass
elif not KEYS_F.exists() and (ROOT / "keys.json").exists():
    KEYS_F.write_text((ROOT / "keys.json").read_text())

STYLES = {
 "catalog-mannequin": "Elegant Indian fashion catalog photo of a saree: {p}. Draped gracefully on a mannequin, plain light studio background, full saree visible, modest professional product photography, no text",
 "flat-lay": "Professional product photo of a saree: {p}. Neatly spread flat lay on a light background, full saree, border and pallu visible, no people, no text",
 "on-model": "Elegant Indian fashion photo of a saree: {p}. Worn gracefully by an adult Indian woman model with modest traditional draping, plain light studio background, full outfit visible, professional fashion photography, no text",
}
BLOCKED = re.compile(r"\b(nude|naked|sexy|bikini|child|children|kid|minor|teen)\b", re.I)
SIZES = {"1024x1024", "1024x1536", "1536x1024"}
IMG_EXTS = {"webp", "jpg", "jpeg", "png"}
SINGLE_TEMPLATE = ("Put this exact saree on a stunningly beautiful young adult Indian fashion model in her "
  "mid-20s standing against a clean white background, one single full-length front view only, full outfit "
  "visible head to toe, modest traditional draping, photorealistic fashion catalog photo, soft studio "
  "lighting. She must look genuinely pretty and glamorous: flawless glowing skin, striking symmetrical "
  "facial features, expressive eyes, radiant warm smile, elegant glamorous makeup, long lustrous hair, "
  "beauty-editorial high-fashion catalog look, graceful confident pose with one hand lightly holding the "
  "pallu, tasteful traditional jewellery with jhumka earrings, a simple necklace and bangles. The saree "
  "is draped in correct classic Nivi style: waist pleats tucked neatly at the front, the border running "
  "in one continuous diagonal line across the torso from the waist up to the left shoulder, and the "
  "pallu draped smoothly over the left shoulder flowing down the back and side in soft natural folds — "
  "never as a stiff flat panel across the chest or stomach, never pinned, pasted or bunched on the "
  "shoulder. One single "
  "image of the standing model only: no collage, no side view, no back view, no detail panels, no split "
  "frames. Copy the saree's design EXACTLY from the input image: same base color, the same border pattern "
  "repeat and width copied motif-for-motif, the same pallu design, the same boota and motif shapes at the "
  "same scale, the same embroidery and zari detailing, same fabric texture and sheen. Keep the border "
  "and pallu designs separate and correct exactly as in the input image: the border pattern (with its "
  "thin bands in the same order) belongs only along the saree edges, and the pallu end must show the "
  "input image's own pallu design across its visible surface — never replace the pallu design with the "
  "border pattern, and never put the pallu design on the border. Do not simplify, "
  "redesign, replace, add, remove, or invent any design element; the border pattern, boota shapes and "
  "pallu design on the model must match the input saree's detailing as closely as possible. No text, no watermark, no other people.")
SIDE_TEMPLATE = ("Put this exact saree on a stunningly beautiful young adult Indian fashion model in her "
  "mid-20s in a TRUE SIDE PROFILE view, her body turned fully side-on to the camera in a 90-degree "
  "profile with her face seen in profile, against a clean white background, one single "
  "full-length side view only, full outfit visible head to toe, modest traditional draping, photorealistic "
  "fashion catalog photo, soft studio lighting. She must look genuinely pretty and glamorous: flawless "
  "glowing skin, elegant glamorous makeup, long lustrous hair, serene gentle smile in profile, "
  "beauty-editorial high-fashion catalog look, graceful confident side pose with one hand lightly holding "
  "the pallu, tasteful traditional jewellery with jhumka earrings, a simple necklace and bangles. The side "
  "view must clearly show the saree's drape silhouette, the fall of the pallu and the border running down "
  "the side. The pallu flows smoothly over the shoulder and down the back and side in soft natural "
  "folds, connected naturally to the waist pleats — never a stiff flat panel or a bunched, "
  "pinned-looking drape on the shoulder. It must NOT be a front view or a three-quarter front view; "
  "her torso must not face the camera. One single side-view image only: no front view, no back view, no collage, no detail panels, "
  "no split frames. Copy the saree's design EXACTLY from the input image: same base color, the same border "
  "pattern repeat and width copied motif-for-motif, the same pallu design, the same boota and motif "
  "shapes at the same scale, the same embroidery and zari detailing, same fabric texture and sheen. Keep "
  "the border and pallu designs separate and correct exactly as in the input image: the border pattern "
  "(with its thin bands in the same order) belongs only along the saree edges, and the pallu end must "
  "show the input image's own pallu design across its visible surface — never replace the pallu design "
  "with the border pattern, and never put the pallu design on the border. Do "
  "not simplify, redesign, replace, add, remove, or invent any design element; the border pattern, boota "
  "shapes and pallu design on the model must match the input saree's detailing as closely as possible. No text, no watermark, no other people.")
BACK_TEMPLATE = ("Put this exact saree on a stunningly beautiful young adult Indian fashion model in her "
  "mid-20s standing with her back to the camera against a clean white background, one single full-length "
  "back view only, full outfit visible head to toe, modest traditional draping, photorealistic fashion "
  "catalog photo, soft studio lighting. The back view must clearly show the blouse back design, the pallu "
  "draped over the shoulder, and the border and pallu detailing from behind. The pallu flows smoothly "
  "over the shoulder and down the back in soft natural folds — never a stiff flat panel or bunched "
  "drape. Her head is turned slightly "
  "over one shoulder with a gentle smile, face partially visible: genuinely pretty and glamorous, flawless "
  "glowing skin, elegant glamorous makeup, long lustrous hair, beauty-editorial high-fashion catalog "
  "look, graceful confident pose, tasteful traditional jewellery with jhumka earrings and bangles. One "
  "single back-view image only: no front view, no side view, no collage, no detail panels, no split "
  "frames. Copy the saree's design EXACTLY from the input image: same base color, the same border pattern "
  "repeat and width copied motif-for-motif, the same pallu design, the same boota and motif shapes at the "
  "same scale, the same embroidery and zari detailing, same fabric texture and sheen. Keep the border "
  "and pallu designs separate and correct exactly as in the input image: the border pattern (with its "
  "thin bands in the same order) belongs only along the saree edges, and the pallu end must show the "
  "input image's own pallu design across its visible surface — never replace the pallu design with the "
  "border pattern, and never put the pallu design on the border. Do not simplify, "
  "redesign, replace, add, remove, or invent any design element; the border pattern, boota shapes and "
  "pallu design on the model must match the input saree's detailing as closely as possible. No text, no watermark, no other people.")
COLLAGE_TEMPLATE = ("Create one portrait fashion catalog collage of this exact saree worn by a stunningly "
  "beautiful young adult Indian fashion model in her mid-20s against a clean white background, "
  "photorealistic fashion catalog photo, soft studio lighting. She must look genuinely pretty and "
  "glamorous in every panel: flawless glowing skin, striking symmetrical facial features, expressive "
  "eyes, radiant warm smile, elegant glamorous makeup, long lustrous hair, beauty-editorial high-fashion "
  "catalog look, tasteful traditional jewellery with jhumka earrings, a simple necklace and bangles. "
  "Layout: the left half of the image is one large full-length front view of the model standing head to "
  "toe in a graceful confident pose with one hand lightly holding the pallu. The right half is a vertical "
  "stack of four smaller panels separated by thin white gutters: the top panel is an upper-body close-up "
  "of her smiling face and shoulder; the second panel is a fabric close-up showing the saree's boota and "
  "motif detail; the third panel is a close-up of the border and zari work; the bottom panel is a back "
  "view showing the blouse back design and the pallu draped over her shoulder. The same model wears the "
  "same saree in every panel. In the front view and back view panels the saree is draped in correct "
  "classic Nivi style: waist pleats tucked neatly at the front, the border running in one continuous "
  "diagonal line across the torso from the waist up to the left shoulder, and the pallu draped smoothly "
  "over the left shoulder flowing down the back and side in soft natural folds. The pallu must never "
  "hang as a stiff flat rectangular panel across the chest or stomach, never look pinned, pasted or "
  "bunched on the shoulder, and its folds must connect naturally with the shoulder drape and the waist "
  "pleats. Copy the saree's design EXACTLY from the input image in every panel: same base color, the same "
  "border pattern repeat and width copied motif-for-motif, the same pallu design, the same boota and "
  "motif shapes at the same scale, the same embroidery and zari detailing, same fabric texture and "
  "sheen. Keep the border and pallu designs separate and correct exactly as in the input image: the "
  "border pattern (with its thin bands in the same order) belongs only along the saree edges, and the "
  "pallu end must show the input image's own pallu design across its visible surface — never replace "
  "the pallu design with the border pattern, and never put the pallu design on the border. Do not "
  "simplify, redesign, replace, add, remove, or invent any design element; the border "
  "pattern, boota shapes and pallu design must match the input saree's detailing as closely as possible. Modest traditional draping. "
  "No text, no watermark, no other people.")
(DATA / "uploads").mkdir(exist_ok=True); (DATA / "results").mkdir(exist_ok=True)

def providers():
    return {
      "saree-relay": {"enabled": True, "kind": "queue", "note": "Test mode: Muse fulfils in minutes"},
      "fal-flux-pro": {"enabled": bool(os.environ.get("FAL_KEY")), "kind": "fal", "note": "Needs FAL_KEY"},
      "replicate-flux": {"enabled": bool(os.environ.get("REPLICATE_API_TOKEN")), "kind": "replicate", "note": "Needs REPLICATE_API_TOKEN"},
    }

def load(p, default):
    try: return json.loads(p.read_text())
    except Exception: return default
def save(p, d): p.write_text(json.dumps(d, indent=2))
def today(): return datetime.date.today().isoformat()
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()

def hash_key(k): return hashlib.sha256(k.encode()).hexdigest()

def authenticate(headers):
    raw = headers.get("X-API-Key") or ""
    auth = headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "): raw = auth[7:].strip()
    if not raw: return None, "missing_api_key"
    h = hash_key(raw)
    for k in load(KEYS_F, {"keys": []})["keys"]:
        if hmac.compare_digest(h, k["hash"]):
            if k.get("revoked"): return None, "key_revoked"
            if today() > k["expires_at"]: return None, "key_expired"
            return k, None
    return None, "invalid_api_key"

def has_scope(k, s): return s in k.get("scopes", []) or "admin" in k.get("scopes", [])

# ---- paid providers (wired, live only once eres adds a key) ----
def call_fal(prompt):
    req = urllib.request.Request("https://fal.run/fal-ai/flux-pro/v1.1",
        data=json.dumps({"prompt": prompt, "image_size": "portrait_4_3"}).encode(),
        headers={"Authorization": f"Key {os.environ['FAL_KEY']}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r: out = json.loads(r.read())
    url = out["images"][0]["url"]
    with urllib.request.urlopen(url, timeout=60) as r: return r.read(), "jpg"

def call_replicate(prompt):
    req = urllib.request.Request("https://api.replicate.com/v1/models/black-forest-labs/flux-dev/predictions",
        data=json.dumps({"input": {"prompt": prompt}}).encode(),
        headers={"Authorization": f"Bearer {os.environ['REPLICATE_API_TOKEN']}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r: pred = json.loads(r.read())
    for _ in range(60):
        if pred.get("status") == "succeeded": break
        if pred.get("status") in ("failed", "canceled"): raise RuntimeError("replicate prediction failed")
        time.sleep(3)
        req2 = urllib.request.Request(pred["urls"]["get"], headers={"Authorization": f"Bearer {os.environ['REPLICATE_API_TOKEN']}"})
        with urllib.request.urlopen(req2, timeout=60) as r: pred = json.loads(r.read())
    url = pred["output"][0] if isinstance(pred.get("output"), list) else pred.get("output")
    with urllib.request.urlopen(url, timeout=60) as r: return r.read(), "webp"

class H(BaseHTTPRequestHandler):
    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def _err(self, code, err, msg=""): self._json({"error": {"code": err, "message": msg or err}}, code)
    def _auth(self, scope):
        k, err = authenticate(self.headers)
        if not k: self._err(401, err, "Send a valid key as 'Authorization: Bearer <key>' or 'X-API-Key: <key>'"); return None
        if not has_scope(k, scope): self._err(403, "insufficient_scope", f"This key cannot {scope}"); return None
        return k
    def _body(self):
        try: return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except Exception: return {}
    def _file(self, rel, ctype, base=None):
        p = (base or ROOT) / rel
        if not p.exists(): return self._err(404, "not_found")
        b = p.read_bytes(); self.send_response(200); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/health":
            return self._json({"ok": True, "service": "saree-api-router", "time": now(),
                               "providers": {n: p["enabled"] for n, p in providers().items()}})
        if path == "/v1/wake":
            # Public wake signal for Muse's watcher: counts only, no job data,
            # no keys. Lets an upload wake Muse within seconds.
            q = [j for j in load(QUEUE_F, {"jobs": []})["jobs"] if j["status"] == "queued"]
            return self._json({"pending": bool(q), "pending_count": len(q),
                               "latest_pending_id": q[-1]["id"] if q else None})
        if path == "/": return self._file("index.html", "text/html")
        if path.startswith(("/samples/", "/results/")):
            ext = path.rsplit(".", 1)[-1].lower()
            base = DATA if path.startswith("/results/") else ROOT
            return self._file(path.lstrip("/"), {"webp": "image/webp", "jpg": "image/jpeg", "png": "image/png"}.get(ext, "application/octet-stream"), base=base)
        if path == "/v1/models":
            if not self._auth("images:read"): return
            return self._json({"object": "list", "data": [{"id": n, **p} for n, p in providers().items()]})
        if path == "/v1/images/jobs":
            k = self._auth("images:read")
            if not k: return
            jobs = [j for j in load(QUEUE_F, {"jobs": []})["jobs"] if j["key_id"] == k["id"] or has_scope(k, "admin")]
            return self._json({"object": "list", "data": jobs[-50:]})
        if path.startswith("/v1/images/jobs/"):
            k = self._auth("images:read")
            if not k: return
            jid = path.rsplit("/", 1)[-1]
            for j in load(QUEUE_F, {"jobs": []})["jobs"]:
                if j["id"] == jid and (j["key_id"] == k["id"] or has_scope(k, "admin")): return self._json(j)
            return self._err(404, "job_not_found")
        if path.startswith("/uploads/"):
            k = self._auth("images:read")
            if not k: return
            fn = path.lstrip("/")
            owner = next((j for j in load(QUEUE_F, {"jobs": []})["jobs"] if j.get("input_image_url") == path), None)
            if not owner or not (owner["key_id"] == k["id"] or has_scope(k, "admin")): return self._err(404, "not_found")
            ext = fn.rsplit(".", 1)[-1].lower()
            return self._file(fn, {"webp": "image/webp", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png"}.get(ext, "application/octet-stream"), base=DATA)
        if path.startswith("/v1/admin/jobs/") and path.endswith("/input"):
            if not self._auth("admin"): return
            jid = path.strip("/").split("/")[3]
            job = next((j for j in load(QUEUE_F, {"jobs": []})["jobs"] if j["id"] == jid), None)
            if not job or not job.get("input_image_url"): return self._err(404, "input_not_found")
            data = (DATA / job["input_image_url"].lstrip("/")).read_bytes()
            return self._json({"id": jid, "ext": job.get("input_ext", "webp"),
                               "image_base64": base64.b64encode(data).decode(), "full_prompt": job["full_prompt"]})
        if path == "/v1/admin/queue":
            if not self._auth("admin"): return
            q = [j for j in load(QUEUE_F, {"jobs": []})["jobs"] if j["status"] in ("queued", "processing")]
            return self._json({"object": "list", "data": q})
        self._err(404, "not_found")

    def do_POST(self):
        path = self.path.split("?")[0]
        if path in ("/v1/images/generations", "/v1/images/edits"):
            k = self._auth("images:generate")
            if not k: return
            b = self._body()
            prompt = (b.get("prompt") or "").strip()  # notes when editing, required when text-only
            model = b.get("model") or "saree-relay"
            n = max(1, min(4, int(b.get("n") or 1)))
            size = b.get("size") or "1024x1536"
            task = b.get("task") or ("saree-to-model" if path.endswith("/edits") else "text-to-image")
            img_b64, img_ext = b.get("image_base64"), (b.get("image_ext") or "webp").lower().lstrip(".")
            img_data = None
            if task == "saree-to-model" or img_b64:
                task = "saree-to-model"
                if not img_b64: return self._err(400, "image_required", "Send the saree photo as image_base64")
                if img_ext not in IMG_EXTS: return self._err(400, "invalid_image_ext", f"image_ext must be one of {sorted(IMG_EXTS)}")
                try: img_data = base64.b64decode(img_b64, validate=True)
                except Exception: return self._err(400, "invalid_image_base64")
                if not img_data or len(img_data) > 15_000_000: return self._err(400, "invalid_image_size", "Image must be under 15 MB")
                if len(prompt) > 300: return self._err(400, "invalid_prompt", "Notes must be under 300 characters")
                style = "model-white-bg"
                out_style = (b.get("output") or "").strip().lower().replace("_", "-")
                low = prompt.lower()
                side_at = min([low.find(k) for k in ("side view", "sideview", "side profile") if k in low] or [-1])
                back_at = min([low.find(k) for k in ("back view", "backview", "back side") if k in low] or [-1])
                if out_style in ("side", "sideview", "side-view", "side-profile"): view = "side"
                elif out_style in ("back", "backview", "back-view"): view = "back"
                elif out_style in ("single", "single-front", "front-single"): view = "single"
                elif out_style in ("collage", "catalog", "catalog-collage", "front", "frontview", "front-view"): view = "collage"
                elif side_at >= 0 and back_at >= 0: view = "side" if side_at < back_at else "back"
                elif side_at >= 0: view = "side"
                elif back_at >= 0: view = "back"
                else: view = "collage"
                template = {"collage": COLLAGE_TEMPLATE, "single": SINGLE_TEMPLATE, "side": SIDE_TEMPLATE, "back": BACK_TEMPLATE}[view]
                full_prompt = template + (f" Client notes: {prompt}" if prompt else "")
            else:
                style = b.get("style") or "catalog-mannequin"
                if not (3 <= len(prompt) <= 300): return self._err(400, "invalid_prompt", "Prompt must be 3-300 characters")
                if style not in STYLES: return self._err(400, "invalid_style", f"style must be one of {list(STYLES)}")
                full_prompt = STYLES[style].format(p=prompt)
            if BLOCKED.search(prompt): return self._err(400, "prompt_not_allowed", "Only modest saree catalog images are allowed")
            if size not in SIZES: return self._err(400, "invalid_size", f"size must be one of {sorted(SIZES)}")
            prov = providers().get(model)
            if not prov: return self._err(400, "unknown_model", f"model must be one of {list(providers())}")
            if not prov["enabled"]: return self._err(503, "provider_not_configured", f"{model} is not configured yet ({prov['note']})")
            if task == "saree-to-model" and prov["kind"] in ("fal", "replicate"):
                return self._err(503, "edit_provider_not_wired", "Paid edit provider wiring lands with the paid key; use saree-relay in test mode")
            d = load(QUEUE_F, {"jobs": []})
            used = sum(1 for j in d["jobs"] if j["key_id"] == k["id"] and j["date"] == today())
            if used + n > int(k.get("daily_cap", 20)):
                return self._err(429, "daily_limit_reached", f"Daily cap {k.get('daily_cap', 20)} reached for this key")
            made = []
            for _ in range(n):
                jid = "job_" + secrets.token_hex(8)
                job = {"id": jid, "object": "image.job", "key_id": k["id"], "task": task,
                       "date": today(), "created": now(), "model": model, "style": style, "size": size,
                       "prompt": prompt, "full_prompt": full_prompt,
                       "output_style": (view if task == "saree-to-model" else "single"),
                       "input_image_url": None, "input_ext": None,
                       "status": "queued", "image_url": None, "error": None,
                       "eta": "a few minutes (test mode)" if model == "saree-relay" else "under a minute"}
                if img_data:
                    fn = f"uploads/{jid}.{img_ext}"; (DATA / fn).write_bytes(img_data)
                    job["input_image_url"], job["input_ext"] = "/" + fn, img_ext
                if prov["kind"] in ("fal", "replicate"):
                    try:
                        data, ext = (call_fal if prov["kind"] == "fal" else call_replicate)(job["full_prompt"])
                        fn = f"results/{job['id']}.{ext}"; (DATA / fn).write_bytes(data)
                        job["status"], job["image_url"] = "done", "/" + fn
                    except Exception as e:
                        job["status"], job["error"] = "failed", f"provider_error: {type(e).__name__}"
                d["jobs"].append(job); made.append(job)
            save(QUEUE_F, d)
            return self._json({"id": made[0]["id"], "status": made[0]["status"], "data": made}, 201)
        if path.startswith("/v1/admin/jobs/"):
            if not self._auth("admin"): return
            parts = path.strip("/").split("/")  # v1 admin jobs {id} {action}
            jid, action = parts[3], parts[4]
            d = load(QUEUE_F, {"jobs": []})
            job = next((j for j in d["jobs"] if j["id"] == jid), None)
            if not job: return self._err(404, "job_not_found")
            b = self._body()
            if action == "claim":
                if job["status"] != "queued": return self._err(409, "job_already_claimed")
                job["status"] = "processing"
            elif action == "fail": job["status"], job["error"] = "failed", (b.get("error") or "failed")[:300]
            elif action == "complete":
                ext = (b.get("ext") or "webp").lower().lstrip(".")
                if ext not in ("webp", "jpg", "jpeg", "png"): return self._err(400, "invalid_ext")
                try: data = base64.b64decode(b.get("image_base64") or "", validate=True)
                except Exception: return self._err(400, "invalid_image_base64")
                if not data or len(data) > 15_000_000: return self._err(400, "invalid_image_size")
                fn = f"results/{jid}.{ext}"; (DATA / fn).write_bytes(data)
                job["status"], job["image_url"], job["completed"] = "done", "/" + fn, now()
            else: return self._err(404, "unknown_action")
            save(QUEUE_F, d); return self._json(job)
        self._err(404, "not_found")
    def log_message(self, *a): pass

if __name__ == "__main__":
    print(f"Saree API Router on :{PORT} providers={ {n: p['enabled'] for n, p in providers().items()} }")
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
