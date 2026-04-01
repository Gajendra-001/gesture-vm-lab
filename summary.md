# Gesture VM Lab — Project Summary

## संक्षेप (हिंदी)

**Gesture VM Lab** एक वेब ऐप है जो **हाथ के जेस्चर** (MediaPipe) और **डैशबोर्ड** से **libvirt** तथा **VirtualBox** वर्चुअल मशीनों को देखने/चालू-बंद करने, **SSH टर्मिनल** (ब्राउज़र में xterm.js), **लॉग स्ट्रीम** (WebSocket), और ऑप्शनल **gesture + AI** (डेटासेट, SVM ट्रेनिंग, इन्फेरेंस) को जोड़ता है। सर्वर **FastAPI + uvicorn** पर चलता है, डिफ़ॉल्ट पोर्ट **8000**।

---

## 1. What this project does

| Area | Description |
|------|-------------|
| **Home (`/`)** | Camera + MediaPipe Hands; gestures can trigger VM create / predict via API. |
| **Dashboard** | Lists libvirt + VirtualBox VMs; start/stop, logs, GUI (noVNC URL), SSH opens `terminal.html?ip=…`. |
| **Provisioning** | `POST /create` runs `scripts/vm.sh` (bash); output streams on `WS /ws/logs`. |
| **Browser SSH** | `terminal.html` + `WS /ws/ssh` (Paramiko shell). |
| **AI** | Image dataset under `dataset/<class>/`, train → `ai/gesture_model.pkl`; browser predict uses landmarks + heuristic or legacy landmark model (see `ai/inference.py`). |

---

## 2. Entry points (मुख्य शुरुआती फ़ाइलें)

| File | Role |
|------|------|
| `run_platform.py` | **Main launcher**: `chdir` to repo root, `uvicorn.run("backend.main:app", host, port)`. Env: `HOST`, `PORT`, `RELOAD`. |
| `backend/main.py` | **FastAPI `app`**: routes, CORS, sessions, static pages, WebSockets, gesture APIs. |
| `vm.sh` | Thin wrapper → `exec bash scripts/vm.sh` (so absolute path `…/vm.sh` works). |
| `scripts/vm.sh` | Real **VM provisioning** (virsh / virt-install / cloud image env vars). |

---

## 3. Directory layout (महत्वपूर्ण paths)

```
gesture-vm-lab/
├── run_platform.py          # Start server
├── .env                     # PORT, auth, VM_SCRIPT_PATH, GESTURE_MODEL_PATH, …
├── requirements.txt         # Python deps
├── vm.sh                    # Wrapper → scripts/vm.sh
├── scripts/vm.sh            # Provisioning (streamed to /ws/logs)
├── backend/
│   ├── main.py              # FastAPI app, all HTTP + WS routes
│   ├── config.py            # Paths + env (dotenv)
│   ├── vm_manager.py        # libvirt / virsh
│   ├── ssh_terminal.py      # ssh_terminal_session(websocket)
│   └── websocket_logs.py    # LogBroadcaster → /ws/logs
├── services/
│   └── vbox_manager.py      # VirtualBox: list, IP, start/stop
├── frontend/                # Static UI (served by FastAPI)
│   ├── index.html           # Home (gesture + create)
│   ├── dashboard.html       # VM table (session-protected)
│   ├── login.html
│   ├── css/style.css
│   └── js/
│       ├── api.js           # fetch helpers → backend
│       ├── gesture.js       # MediaPipe + /api/gesture/predict
│       └── dashboard.js     # Dashboard VM actions, terminal link
├── webapp/
│   └── terminal.html        # xterm.js + WS /ws/ssh
├── ai/
│   ├── train_model.py       # SVM on 64×64 grayscale → gesture_model.pkl
│   ├── dataset_collector.py # OpenCV save frames per --label
│   ├── inference.py         # predict(landmarks), predict_image_bgr, run_webcam_and_trigger
│   ├── gesture_inference.py # Re-export predict
│   └── gesture_model.pkl    # Trained bundle (after train_model.py)
├── gesture/
│   └── dataset_creator.py   # Rich collector: keys c/s/d/t → folders
└── dataset/                 # Training images: <class_name>/*.png
```

*(Virtualenv folder `venv/` or `.venv/` is not part of application source.)*

---

## 4. Backend — main modules & functions

### `backend/main.py`

- **`app`** — FastAPI application.
- **`_combined_vm_rows()`** — Merges libvirt + VirtualBox VM list for dashboard.
- **`_provider_for_vm(vm)`** — Resolves libvirt vs virtualbox.
- **`_stream_vm_script()`** — Async subprocess `bash <VM_SCRIPT_PATH>`, broadcasts lines via `log_broadcaster`.
- **HTTP highlights:**
  - `GET /api/health` — health + script path
  - `GET /vms`, `GET /api/vms/all` — VM lists
  - `POST /start/{vm}`, `POST /stop/{vm}`, `GET /logs/{vm}` — unified libvirt/VBox
  - `POST /create` — start provisioning script (async task)
  - `GET/POST /vbox/...` — VirtualBox-specific endpoints
  - `POST /api/gesture/predict` — body `{ landmarks }` → `gesture_inference.predict`
  - `POST /api/gesture/trigger` — `action`: create | stop | delete
  - `POST /api/auth/login|logout`, `GET /api/auth/me` — optional dashboard auth
  - Static: `/`, `/dashboard.html`, `/login.html`, `/terminal.html`, `/js/*`, `/css/*`
- **WebSockets:**
  - `WS /ws/logs` — `log_broadcaster.connect` / broadcast
  - `WS /ws/ssh` — `ssh_terminal_session(websocket)`

### `backend/config.py`

- Loads **`.env`** from repo root.
- **`VM_SCRIPT_PATH`** — default `scripts/vm.sh`
- **`FRONTEND_DIR`**, **`WEBAPP_DIR`**
- **`AUTH_USERNAME` / `AUTH_PASSWORD`** (`DASHBOARD_*` env)
- **`SESSION_SECRET`**, **`NOVNC_DEFAULT_PORT`**, **`GESTURE_MODEL_PATH`**

### `backend/vm_manager.py`

- **`list_vms()`** — `virsh list --all`
- **`start_vm` / `stop_vm` / `delete_vm`**
- **`vm_logs`**, **`vm_dominfo`**
- **`_dom_ip(name)`** — `virsh domifaddr`

### `services/vbox_manager.py`

- **`list_vms()`**, **`get_vm_status()`**, **`get_vm_ip()`** (guestproperty + ARP-style hints)
- **`start_vm` / `stop_vm`**, **`vm_logs`**

### `backend/ssh_terminal.py`

- **`ssh_terminal_session(websocket)`** — Accept WS, read first JSON `{ip, username, password, port}`, Paramiko `invoke_shell`, pump stdin/stdout.

### `backend/websocket_logs.py`

- **`LogBroadcaster`**: `connect`, `disconnect`, `broadcast`
- **`log_broadcaster`** — singleton used by `main.py` and VM script stream

---

## 5. Frontend — main files

| File | Purpose |
|------|---------|
| `frontend/index.html` | Home UI; includes video, overlay canvas, log panel. |
| `frontend/js/gesture.js` | `getUserMedia`, MediaPipe Hands, sends landmarks to `/api/gesture/predict`, handles create flow / UI. |
| `frontend/js/api.js` | `API.json`, `health`, `listVms`, `allVms`, `createVm`, `startVm`, `stopVm`, etc. |
| `frontend/dashboard.html` | VM dashboard layout. |
| `frontend/js/dashboard.js` | Loads `/api/vms/all`, start/stop, logs, SSH → `/terminal.html?ip=…`. |
| `frontend/login.html` | Dashboard login → session cookie. |
| `frontend/css/style.css` | Global styles (including legacy `#terminal-wrap` rules). |

### `webapp/terminal.html`

- SSH login form; after connect, **xterm.js** + **@xterm/addon-fit**; WebSocket to `/ws/ssh`.

---

## 6. AI / gesture pipeline

| File | Main API |
|------|----------|
| `gesture/dataset_creator.py` | **`main()`** — webcam; keys **c/s/d/t** save to `dataset/create_vm`, `start_vm`, `delete_vm`, `terminal` (+ flip aug). |
| `ai/dataset_collector.py` | **`main()`** — `--label`, `--dataset-root`; **s** save, **q** quit. |
| `ai/train_model.py` | **`load_dataset(root)`**, **`main()`** — reads `dataset/<class>/*.{png,jpg}`, trains **SVC pipeline**, **`joblib.dump`** → `ai/gesture_model.pkl` (`kind: svm_image_64`). |
| `ai/inference.py` | **`predict(landmarks)`** — browser API path; **`predict_image_bgr`** — image SVM; **`run_webcam_and_trigger`** — OpenCV + HTTP actions; **`_map_label_to_action`** — `create_vm`, `stop_vm`, `delete_vm`. |

**Note:** Trained **`svm_image_64`** model is used for **image** inference. **`POST /api/gesture/predict`** still uses **landmark** input; if only the image model exists, behavior falls back to **heuristic** finger logic (see `predict()` in `inference.py`).

---

## 7. Environment variables (`.env` — common)

| Variable | Meaning |
|----------|---------|
| `PORT`, `HOST` | Uvicorn bind (defaults 8000, 0.0.0.0). |
| `RELOAD` | `1` to enable dev reload. |
| `VM_SCRIPT_PATH` | Override provisioning script path. |
| `FRONTEND_DIR`, `WEBAPP_DIR` | Static file roots. |
| `DASHBOARD_USERNAME`, `DASHBOARD_PASSWORD` | Dashboard login. |
| `SESSION_SECRET` | Cookie signing. |
| `GESTURE_MODEL_PATH` | Path to `gesture_model.pkl`. |
| `VBOX_DEBUG` | Verbose VirtualBox logging. |
| `NOVNC_DEFAULT_PORT` | Default noVNC port hint (6080). |

Provisioning script may use **`GESTURE_VM_NAME`**, **`GESTURE_LIBVIRT_NETWORK`**, **`GESTURE_CLOUD_IMAGE`**, **`GESTURE_VM_DISK`** (see `scripts/vm.sh`).

---

## 8. Quick commands

```bash
# Run platform
python run_platform.py

# Collect dataset (rich keys)
python gesture/dataset_creator.py

# Train SVM
python ai/train_model.py --data dataset --out ai/gesture_model.pkl

# OpenCV demo that uses image model + POST /create etc.
python ai/inference.py --backend http://127.0.0.1:8000
```

---

## 9. API cheat sheet

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/health` | Health check |
| GET | `/vms` | All VMs (combined) |
| GET | `/api/vms/all` | `{ libvirt, virtualbox }` |
| POST | `/create` | Start `vm.sh` |
| POST | `/start/{vm}`, `/stop/{vm}` | Unified start/stop |
| GET | `/logs/{vm}` | Logs / dominfo text |
| POST | `/api/gesture/predict` | `{ "landmarks": [...] }` |
| POST | `/api/gesture/trigger` | `{ "action": "create"|"stop"|"delete", "vm_name"? }` |
| WS | `/ws/logs` | Live provisioning logs |
| WS | `/ws/ssh` | Browser SSH (JSON auth first message) |

---

*Generated for the Gesture VM Lab codebase. Update this file when you add major routes or folders.*
