/**
 * API client — always same-origin as the UI (Cloudflare tunnel or localhost).
 */
const API_BASE = window.location.origin;

const API = {
  base: API_BASE,

  async json(path, options = {}) {
    const res = await fetch(`${this.base}${path}`, {
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
      ...options,
    });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const j = await res.json();
        detail = j.detail || JSON.stringify(j);
      } catch {
        /* ignore */
      }
      throw new Error(detail);
    }
    if (res.status === 204) return null;
    return res.json();
  },

  health() {
    return this.json("/api/health");
  },

  /** Combined libvirt + VirtualBox (same as GET /vms). */
  listVms() {
    return this.json("/vms");
  },

  allVms() {
    return this.json("/api/vms/all");
  },

  /** Cloud-init create using saved /api/vm/config (same as gesture create). */
  createVm() {
    return this.json("/create", { method: "POST", body: "{}" });
  },

  /** Unified start (backend picks libvirt vs VirtualBox). */
  startVm(name) {
    return this.json(`/start/${encodeURIComponent(name)}`, {
      method: "POST",
      body: "{}",
    });
  },

  stopVm(name) {
    return this.json(`/stop/${encodeURIComponent(name)}`, {
      method: "POST",
      body: "{}",
    });
  },

  logsVm(name) {
    return this.json(`/logs/${encodeURIComponent(name)}`);
  },

  vboxStatus(name) {
    return this.json(`/vbox/status/${encodeURIComponent(name)}`);
  },

  vboxIp(name) {
    return this.json(`/vbox/ip/${encodeURIComponent(name)}`);
  },

  vboxStop(name) {
    return this.json(`/vbox/stop/${encodeURIComponent(name)}`, {
      method: "POST",
      body: "{}",
    });
  },

  predictGesture(landmarks) {
    return this.json("/api/gesture/predict", {
      method: "POST",
      body: JSON.stringify({ landmarks }),
    });
  },

  getVmConfig() {
    return this.json("/api/vm/config");
  },

  saveVmConfig(body) {
    return this.json("/api/vm/config", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  gestureTrigger(action, vmName) {
    return this.json("/api/gesture/trigger", {
      method: "POST",
      body: JSON.stringify({ action, vm_name: vmName }),
    });
  },

  login(username, password) {
    return this.json("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
  },

  me() {
    return this.json("/api/auth/me");
  },

  logout() {
    return this.json("/api/auth/logout", { method: "POST", body: "{}" });
  },
};

window.API_BASE = API_BASE;
window.API = API;
