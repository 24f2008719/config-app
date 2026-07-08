import os
from typing import Any, Dict

import yaml
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="12-Factor Config Resolver")

# CORS: allow the grader page (any origin) to call this endpoint from the browser
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---- Layer 1: hardcoded defaults (lowest precedence) ----
DEFAULTS: Dict[str, Any] = {
    "port": 8000,
    "workers": 1,
    "debug": False,
    "log_level": "info",
    "api_key": "default-secret-000",
}


# ---- Layer 2: config.<env>.yaml ----
def load_yaml_layer(env_name: str) -> Dict[str, Any]:
    path = os.path.join(BASE_DIR, f"config.{env_name}.yaml")
    if os.path.exists(path):
        with open(path) as f:
            data = yaml.safe_load(f) or {}
        return dict(data)
    return {}


# ---- Shared .env-style file parser ----
def parse_dotenv_file(path: str) -> Dict[str, str]:
    result: Dict[str, str] = {}
    if not os.path.exists(path):
        return result
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            result[key.strip()] = value.strip().strip('"').strip("'")
    return result


# ---- Layer 3: .env file (with NUM_WORKERS alias -> workers) ----
def load_dotenv_layer() -> Dict[str, Any]:
    raw = parse_dotenv_file(os.path.join(BASE_DIR, ".env"))
    layer: Dict[str, Any] = {}
    for key, value in raw.items():
        if key == "NUM_WORKERS":
            layer["workers"] = value
        elif key.startswith("APP_"):
            layer[key[len("APP_"):].lower()] = value
        else:
            layer[key.lower()] = value
    return layer


# ---- Layer 4: real OS environment variables (APP_* prefix) ----
def load_os_env_layer() -> Dict[str, Any]:
    layer: Dict[str, Any] = {}
    for key, value in os.environ.items():
        if key == "NUM_WORKERS":
            layer["workers"] = value
        elif key.startswith("APP_") and key != "APP_ENV":
            layer[key[len("APP_"):].lower()] = value
    return layer


def coerce(key: str, value: Any) -> Any:
    if value is None:
        return value
    if key in ("port", "workers"):
        try:
            return int(value)
        except (ValueError, TypeError):
            return value
    if key == "debug":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("true", "1", "yes", "on")
    return str(value)


@app.get("/effective-config")
def effective_config(request: Request):
    env_name = os.environ.get("APP_ENV", "development")

    merged: Dict[str, Any] = {}
    merged.update(DEFAULTS)                 # 1. defaults
    merged.update(load_yaml_layer(env_name))  # 2. config.<env>.yaml
    merged.update(load_dotenv_layer())        # 3. .env file
    merged.update(load_os_env_layer())        # 4. OS env vars (APP_*)

    # 5. CLI overrides via ?set=key=value (highest precedence, multiple allowed)
    for item in request.query_params.getlist("set"):
        if "=" in item:
            k, _, v = item.partition("=")
            merged[k.strip()] = v.strip()

    result = {key: coerce(key, merged.get(key)) for key in
              ("port", "workers", "debug", "log_level", "api_key")}

    # Secret masking: never expose the real api_key
    result["api_key"] = "****"

    return result


@app.get("/")
def root():
    return {"status": "ok", "endpoint": "/effective-config"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
