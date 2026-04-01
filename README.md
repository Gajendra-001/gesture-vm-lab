# Gesture VM Lab (AI Powered DevOps Lab Manager)

Production-style lab: **VMs are created only from hand gestures** on the home page (no “Create Lab” button, no VM list on the home screen). The dashboard lists **libvirt** and **VirtualBox** VMs with start/stop, SSH, noVNC, and logs.

## Quick start

```bash
cd /home/gajendra/gesture-vm-lab
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
chmod +x vm.sh scripts/vm.sh
python run_platform.py
```

Open `http://localhost:8000`. Use the **Dashboard** link (optional login: see `.env`).

### Cloudflare tunnel (port alignment)

Run the tunnel on **the same port as the API** (8000):

```bash
cloudflared tunnel --url http://localhost:8000
```

Open the app in the browser at the **https://** URL the tunnel prints (for example `https://<subdomain>.trycloudflare.com`). The home page needs that secure origin so `navigator.mediaDevices.getUserMedia` works; plain `http://` on a non-local hostname will not expose the camera API.

## Architecture

- **Backend**: FastAPI on **port 8000**, CORS enabled for browser access, WebSocket log stream at `/ws/logs`.
- **VM creation**: `POST /create` runs **`bash` on the real script** (default: `/home/gajendra/gesture-vm-lab/vm.sh`, which delegates to `scripts/vm.sh`). Logs are streamed line-by-line over WebSockets (not a placeholder).
- **Gestures**: Browser **MediaPipe Hands**; landmarks are sent to `POST /api/gesture/predict` (`ai/inference.py`). Train with `ai/dataset_collector.py` + `ai/train_model.py` → `ai/gesture_model.pkl`. Without a model, a **heuristic** maps finger poses to three classes.

### API summary

| Area        | Endpoint              | Description                          |
|------------|------------------------|--------------------------------------|
| Libvirt    | `GET /vms`             | `virsh list --all` (parsed)          |
|            | `POST /start/{vm}`     | Start domain                         |
|            | `POST /stop/{vm}`      | Stop domain                          |
|            | `GET /logs/{vm}`       | Best-effort logs / XML snippet       |
|            | `POST /create`         | Run `vm.sh` with live WS logs       |
| VirtualBox | `GET /vbox/vms`        | `VBoxManage list vms`                |
|            | `POST /vbox/start/{vm}`| `VBoxManage startvm`               |
| Combined   | `GET /api/vms/all`     | Libvirt + VirtualBox for dashboard |
| Logs WS    | `WS /ws/logs`          | Stream from `vm.sh` and backend      |

### AI dataset & training

```bash
# Collect images per class
python ai/dataset_collector.py --class-id 0 --output ai/dataset/class_0
python ai/dataset_collector.py --class-id 1 --output ai/dataset/class_1
python ai/dataset_collector.py --class-id 2 --output ai/dataset/class_2

python ai/train_model.py --data ai/dataset --out ai/gesture_model.pkl
```

### noVNC / GUI

Point the **GUI** button at `http://<vm-ip>:6080/vnc.html` after you install **XFCE**, **TightVNC/tigervnc**, and **websockify/noVNC** in the guest (or on the host forwarding to the guest). The dashboard opens that URL when an IP is known.

### Permissions

- **libvirt**: user must be in `libvirt` group (or run as root — not recommended).
- **VirtualBox**: `VBoxManage` must be on `PATH`.

## Layout

```
gesture-vm-lab/
├── backend/           # FastAPI app
├── frontend/          # Static UI (home + dashboard + login)
├── ai/                # Dataset, training, inference
├── scripts/vm.sh      # Real provisioning script
├── vm.sh              # Wrapper (same as absolute path in docs)
├── run_platform.py
├── .env
└── requirements.txt
```

## Security

Change `DASHBOARD_PASSWORD` and `SESSION_SECRET` in `.env` before exposing to the internet. The optional login protects the dashboard only; tune reverse-proxy auth for stronger guarantees.
