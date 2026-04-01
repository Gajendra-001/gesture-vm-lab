/* global Hands, drawConnectors, drawLandmarks, HAND_CONNECTIONS */
/* eslint-disable no-undef */

const logPanel = document.getElementById("log-panel");
const video = document.getElementById("video");
const canvas = document.getElementById("overlay");
const camStatus = document.getElementById("cam-status");
const camLed = document.getElementById("cam-led");
const gestureLabel = document.getElementById("gesture-label");
const vmLoader = document.getElementById("vm-loader");
const camLoading = document.getElementById("cam-loading");
const camError = document.getElementById("cam-error");

function pushLog(msg) {
  const line = document.createElement("div");
  line.className = "log-line";
  line.textContent = `[${new Date().toLocaleTimeString()}] ${msg}`;
  logPanel.appendChild(line);
  logPanel.scrollTop = logPanel.scrollHeight;
}

function setLoader(on) {
  vmLoader.classList.toggle("on", on);
}

function showCamLoading(show) {
  if (camLoading) {
    camLoading.classList.toggle("hidden", !show);
  }
}

function showCamError(msg) {
  if (camError) {
    camError.textContent = msg;
    camError.hidden = false;
  }
  showCamLoading(false);
  camStatus.textContent = "Camera unavailable";
  camLed.classList.add("warn");
}

function hideCamError() {
  if (camError) {
    camError.hidden = true;
    camError.textContent = "";
  }
}

/**
 * Modern getUserMedia with legacy fallback (never use bare navigator.getUserMedia without mediaDevices).
 */
async function getUserMediaStream(constraints) {
  if (navigator.mediaDevices && typeof navigator.mediaDevices.getUserMedia === "function") {
    return navigator.mediaDevices.getUserMedia(constraints);
  }
  const legacy =
    navigator.getUserMedia ||
    navigator.webkitGetUserMedia ||
    navigator.mozGetUserMedia ||
    navigator.msGetUserMedia;
  if (legacy) {
    return new Promise((resolve, reject) => {
      legacy.call(navigator, constraints, resolve, reject);
    });
  }
  throw new Error(
    "Camera API not supported. Use HTTPS (e.g. your Cloudflare tunnel) or a current browser."
  );
}

async function startCamera() {
  console.log("navigator.mediaDevices:", navigator.mediaDevices);
  try {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      console.warn("navigator.mediaDevices missing — trying legacy getUserMedia");
    }
    const stream = await getUserMediaStream({
      video: { facingMode: "user", width: { ideal: 960 }, height: { ideal: 540 } },
      audio: false,
    });
    video.srcObject = stream;
    await video.play();
    console.log("✅ Camera started successfully");
  } catch (err) {
    console.error("❌ Camera error:", err);
    throw err;
  }
}

function isLocalDevHost() {
  const h = location.hostname;
  return (
    h === "localhost" ||
    h === "127.0.0.1" ||
    h === "[::1]" ||
    h === "::1"
  );
}

let ws;
function connectWs() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  ws = new WebSocket(`${proto}//${location.host}/ws/logs`);
  ws.onopen = () => {
    camLed.classList.remove("warn");
    pushLog("Log stream connected");
  };
  ws.onmessage = (ev) => {
    pushLog(ev.data);
    if (
      ev.data.includes("VM ready at IP") ||
      ev.data.includes("ready at IP") ||
      ev.data.includes("SSH ready at") ||
      ev.data.includes("[vm_create] SSH ready")
    ) {
      setLoader(false);
    }
    if (ev.data.includes("vm.sh exited") || ev.data.includes("vm_create.sh exited")) {
      setLoader(false);
    }
  };
  ws.onerror = () => {
    camLed.classList.add("warn");
    pushLog("WebSocket error — ensure tunnel targets port 8000");
  };
  ws.onclose = () => {
    camLed.classList.add("warn");
    setTimeout(connectWs, 2000);
  };
}

let lastClass = -1;
let stableFrames = 0;
const STABLE_NEEDED = 8;
let cooldown = 0;
let inferBusy = false;
let frameTick = 0;
let handsInstance = null;
let frameLoopRunning = false;

function flattenLandmarks(lm) {
  const out = [];
  lm.forEach((p) => out.push(p.x, p.y, p.z));
  return out;
}

async function handleClass(clsId, label) {
  gestureLabel.textContent = `${label} (#${clsId})`;
  if (cooldown > 0) {
    cooldown -= 1;
    return;
  }
  if (clsId !== lastClass) {
    lastClass = clsId;
    stableFrames = 0;
    return;
  }
  stableFrames += 1;
  if (stableFrames < STABLE_NEEDED) return;

  stableFrames = 0;
  cooldown = 45;
  pushLog(`Gesture detected: ${label} (class ${clsId})`);

  try {
    if (clsId === 0) {
      setLoader(true);
      pushLog("VM creation started (cloud-init / gesture trigger)…");
      await API.gestureTrigger("create");
    } else if (clsId === 1) {
      const data = await API.allVms();
      const running = [...data.libvirt, ...data.virtualbox].find(
        (v) => v.status === "running"
      );
      if (!running) {
        pushLog("No running VM to stop.");
        return;
      }
      await API.gestureTrigger("stop", running.name);
      pushLog(`Stop requested for ${running.name}`);
    } else if (clsId === 2) {
      const data = await API.allVms();
      const stopped = data.libvirt.find((v) => v.status === "stopped");
      if (!stopped) {
        pushLog("No stopped libvirt VM to delete.");
        return;
      }
      await API.gestureTrigger("delete", stopped.name);
      pushLog(`Delete requested for ${stopped.name}`);
    }
  } catch (e) {
    pushLog(`Action error: ${e.message || e}`);
    setLoader(false);
  }
}

function heuristicClass(lm) {
  const tip = [8, 12, 16, 20];
  const pip = [6, 10, 14, 18];
  let extended = 0;
  for (let i = 0; i < 4; i += 1) {
    if (lm[tip[i]].y < lm[pip[i]].y) extended += 1;
  }
  if (lm[4].x < lm[3].x) extended += 1;
  if (extended <= 1) return { id: 0, label: "heuristic_sign_1" };
  if (extended === 2) return { id: 1, label: "heuristic_sign_2" };
  return { id: 2, label: "heuristic_sign_3" };
}

async function onResults(results) {
  const ctx = canvas.getContext("2d");
  ctx.save();
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(results.image, 0, 0, canvas.width, canvas.height);

  if (results.multiHandLandmarks && results.multiHandLandmarks.length) {
    const landmarks = results.multiHandLandmarks[0];
    if (typeof drawConnectors === "function" && typeof HAND_CONNECTIONS !== "undefined") {
      drawConnectors(ctx, landmarks, HAND_CONNECTIONS, {
        color: "#22d3ee",
        lineWidth: 2,
      });
    }
    if (typeof drawLandmarks === "function") {
      drawLandmarks(ctx, landmarks, { color: "#a78bfa", lineWidth: 1, radius: 2 });
    }

    frameTick += 1;
    if (inferBusy || frameTick % 2 !== 0) {
      ctx.restore();
      return;
    }

    inferBusy = true;
    try {
      const flat = flattenLandmarks(landmarks);
      try {
        const pred = await API.predictGesture(flat);
        await handleClass(pred.class_id, pred.label);
      } catch {
        const h = heuristicClass(landmarks);
        await handleClass(h.id, h.label);
      }
    } finally {
      inferBusy = false;
    }
  } else {
    gestureLabel.textContent = "Show your hand…";
    lastClass = -1;
    stableFrames = 0;
  }
  ctx.restore();
}

function resizeCanvasToVideo() {
  if (video.videoWidth && video.videoHeight) {
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
  }
}

async function frameLoop() {
  if (!frameLoopRunning || !handsInstance) return;
  if (video.readyState >= 2 && video.videoWidth > 0) {
    try {
      await handsInstance.send({ image: video });
    } catch (e) {
      console.error("MediaPipe send error:", e);
    }
  }
  requestAnimationFrame(frameLoop);
}

async function main() {
  hideCamError();
  camStatus.textContent = "Starting camera…";
  showCamLoading(true);
  camLed.classList.add("warn");

  if (!window.isSecureContext && !isLocalDevHost()) {
    const msg =
      "Camera requires a secure context (HTTPS). Use your Cloudflare tunnel: https://<name>.trycloudflare.com (same port 8000 behind the tunnel) — not http:// on a non-local host.";
    alert("Camera requires HTTPS. Please use a secure URL (e.g. Cloudflare tunnel).");
    showCamError(msg);
    pushLog(msg);
    return;
  }

  connectWs();
  try {
    await API.health();
  } catch (e) {
    pushLog(`API health check failed: ${e.message}`);
  }

  try {
    await startCamera();
  } catch (err) {
    const msg =
      err && err.message
        ? err.message
        : "Camera access failed. Grant permission and use HTTPS (Cloudflare tunnel) if not on localhost.";
    console.error("❌ Camera error:", err);
    alert(msg);
    showCamError(msg);
    pushLog(`Camera error: ${msg}`);
    return;
  } finally {
    showCamLoading(false);
  }

  resizeCanvasToVideo();
  video.addEventListener("loadeddata", resizeCanvasToVideo);

  handsInstance = new Hands({
    locateFile: (file) =>
      `https://cdn.jsdelivr.net/npm/@mediapipe/hands/${file}`,
  });
  handsInstance.setOptions({
    maxNumHands: 1,
    modelComplexity: 1,
    minDetectionConfidence: 0.65,
    minTrackingConfidence: 0.6,
  });
  handsInstance.onResults(onResults);

  frameLoopRunning = true;
  requestAnimationFrame(frameLoop);

  camStatus.textContent = "Camera live · gesture-controlled";
  camLed.classList.remove("warn");
}

window.onload = () => {
  main().catch((e) => {
    console.error(e);
    showCamError(String(e));
    camStatus.textContent = "Camera error";
    camLed.classList.add("warn");
    pushLog(String(e));
  });
};
