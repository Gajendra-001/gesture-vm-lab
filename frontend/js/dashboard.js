const grid = document.getElementById("vm-grid");
const refreshBtn = document.getElementById("refresh");
const logSection = document.getElementById("log-section");
const logBody = document.getElementById("log-body");
const logTitle = document.getElementById("log-title");
const logClose = document.getElementById("log-close");

const SSH_USER = window.SSH_USER || "core";

function statusBadge(status) {
  const s = (status || "").toLowerCase();
  const ok = s === "running";
  const cls = ok ? "ok" : "bad";
  const label = ok ? "running" : s || "unknown";
  return `<span class="badge ${cls}">${label}</span>`;
}

/** True only for a real routable IP (SSH / noVNC to guest). */
function ipUsable(ip) {
  if (ip == null || ip === undefined) return false;
  const t = String(ip).trim();
  if (!t || t === "—") return false;
  if (t === "Not Available" || t === "Unknown") return false;
  if (/^\d{1,3}(\.\d{1,3}){3}$/.test(t)) return true;
  if (t.includes(":") && t.length >= 4) return true;
  return false;
}

function novncUrlForGuestIp(ip) {
  return `http://${ip}:6080/vnc.html`;
}

function esc(s) {
  const d = document.createElement("div");
  d.textContent = s;
  return d.innerHTML;
}

function attrEscape(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;");
}

function card(vm) {
  const rawIp = vm.ip;
  const ipStr = rawIp != null && rawIp !== "" ? String(rawIp) : "";
  const displayIp = ipStr || "Not Available";
  const hasIp = ipUsable(rawIp);
  const isVb = vm.provider === "virtualbox";
  const ipErr = vm.ip_error ? String(vm.ip_error) : "";
  const hint = vm.network_hint ? String(vm.network_hint) : "";
  const sshDis = hasIp ? "" : " disabled";
  const guiDis = hasIp ? "" : " disabled";
  const sshTitle = hasIp
    ? ""
    : ' title="Need guest IP (Guest Additions + running VM, or ARP match)"';
  const guiTitle = hasIp ? "" : ' title="Need guest IP for noVNC on the VM"';

  return `
    <article class="glass vm-card" data-name="${attrEscape(vm.name)}" data-provider="${attrEscape(vm.provider)}" data-ip="${attrEscape(ipStr)}">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:.5rem;">
        <h3>${esc(vm.name)}</h3>
        ${statusBadge(vm.status)}
      </div>
      <div class="vm-meta">
        <div><strong>Provider:</strong> ${esc(vm.provider)}</div>
        <div><strong>IP:</strong> ${esc(displayIp)}</div>
        ${
          isVb && ipErr
            ? `<div style="font-size:0.82rem;color:var(--danger);margin-top:0.35rem">${esc(ipErr)}</div>`
            : ""
        }
        ${
          isVb && !ipErr && !hasIp && (vm.status || "").toLowerCase() === "running"
            ? `<div style="font-size:0.82rem;color:var(--muted);margin-top:0.35rem">Install Guest Additions inside the VM to enable automatic IP detection.</div>`
            : ""
        }
        ${
          hint
            ? `<div style="font-size:0.8rem;color:var(--accent2);margin-top:0.35rem">${esc(hint)}</div>`
            : ""
        }
      </div>
      <div class="vm-actions">
        <button class="btn" data-act="start">Start</button>
        <button class="btn secondary" data-act="stop">Stop</button>
        <button class="btn secondary" data-act="ssh"${sshDis}${sshTitle}>SSH</button>
        <button class="btn secondary" data-act="gui"${guiDis}${guiTitle}>GUI</button>
        <button class="btn ghost" data-act="logs">Logs</button>
      </div>
    </article>
  `;
}

async function load(silent = false) {
  if (!silent) {
    grid.innerHTML = `<div class="glass panel dashboard-loading"><div class="dash-spinner"></div><p>Loading VMs…</p></div>`;
  }
  try {
    const data = await API.allVms();
    const rows = [...data.libvirt, ...data.virtualbox];
    grid.innerHTML = rows.length
      ? rows.map(card).join("")
      : `<div class="glass panel">No VMs found.</div>`;
    grid.querySelectorAll(".vm-card").forEach(bindCard);
  } catch (e) {
    if (!silent) {
      grid.innerHTML = `<div class="glass panel" style="color:var(--danger)">${esc(e.message)}</div>`;
    } else {
      console.warn("VM refresh failed:", e.message);
    }
  }
}

function bindCard(el) {
  const name = el.getAttribute("data-name");
  el.querySelectorAll("button").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (btn.disabled) return;
      const act = btn.getAttribute("data-act");
      const ip = el.getAttribute("data-ip") || "";
      try {
        if (act === "start") {
          btn.disabled = true;
          await API.startVm(name);
        }
        if (act === "stop") {
          btn.disabled = true;
          await API.stopVm(name);
        }
        if (act === "ssh") {
          if (!ipUsable(ip)) {
            alert(
              "No valid guest IP. Install Guest Additions in the VM, ensure it is running, or check bridged DHCP / router leases."
            );
            return;
          }
          window.open(
            `/terminal.html?ip=${encodeURIComponent(ip)}`,
            "_blank",
            "noopener,noreferrer"
          );
        }
        if (act === "gui") {
          if (!ipUsable(ip)) {
            alert("GUI (noVNC) needs a valid guest IP.");
            return;
          }
          window.open(novncUrlForGuestIp(ip), "_blank", "noopener,noreferrer");
        }
        if (act === "logs") {
          const res = await API.logsVm(name);
          logTitle.textContent = `Logs — ${name}`;
          logBody.textContent = res.logs || "";
          logSection.style.display = "block";
        }
        await load(true);
      } catch (e) {
        alert(e.message || e);
      } finally {
        btn.disabled = false;
      }
    });
  });
}

refreshBtn.addEventListener("click", () => load(false));
logClose.addEventListener("click", () => {
  logSection.style.display = "none";
});

document.getElementById("logout").addEventListener("click", async () => {
  await API.logout();
  window.location.href = "/login.html";
});

load(false);
setInterval(() => load(true), 5000);
