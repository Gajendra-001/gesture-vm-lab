/**
 * Persist VM provisioning fields to POST /api/vm/config (in-memory session).
 */
(function () {
  const el = (id) => document.getElementById(id);

  function setStatus(msg, kind) {
    const s = el("vm-config-status");
    if (!s) return;
    s.textContent = msg || "";
    s.classList.remove("ok", "err");
    if (kind === "ok") s.classList.add("ok");
    if (kind === "err") s.classList.add("err");
  }

  async function loadConfig() {
    try {
      const data = await API.getVmConfig();
      if (!data.configured) {
        setStatus("No config saved yet — fill the form and Save.");
        return;
      }
      el("vm-config-name").value = data.vm_name || "";
      el("vm-config-user").value = data.username || "";
      el("vm-config-cpu").value = data.cpu != null ? String(data.cpu) : "2";
      el("vm-config-ram").value = data.ram != null ? String(data.ram) : "2048";
      el("vm-config-pass").value = "";
      setStatus(
        data.has_password
          ? "Config loaded (re-enter password to change it)."
          : "Config loaded — set a password and Save.",
        "ok"
      );
    } catch (e) {
      setStatus(`Could not load config: ${e.message || e}`, "err");
    }
  }

  async function saveConfig() {
    const payload = {
      vm_name: el("vm-config-name").value.trim(),
      username: el("vm-config-user").value.trim(),
      password: el("vm-config-pass").value,
      cpu: parseInt(el("vm-config-cpu").value, 10),
      ram: parseInt(el("vm-config-ram").value, 10),
    };

    if (Number.isNaN(payload.cpu) || Number.isNaN(payload.ram)) {
      setStatus("CPU and RAM must be numbers.", "err");
      return;
    }

    try {
      await API.saveVmConfig(payload);
      setStatus("Saved — you can trigger Create VM with the gesture.", "ok");
      el("vm-config-pass").value = "";
    } catch (e) {
      setStatus(e.message || String(e), "err");
    }
  }

  window.addEventListener("DOMContentLoaded", () => {
    const btn = el("vm-config-save");
    if (btn) btn.addEventListener("click", saveConfig);
    loadConfig();
  });
})();
