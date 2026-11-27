// Dashboard: opens the WebRTC call, then polls the server for what the agent is doing.

const $ = (id) => document.getElementById(id);
const els = {
  talk: $("talk"), mute: $("mute"), status: $("status"), notice: $("notice"),
  transcript: $("transcript"), audio: $("agent-audio"), days: $("days"), grid: $("grid"),
};

let call = null; // everything belonging to the current call
let clinic = null;
let selectedDate = null;
let slip = {};
let stage = "collecting";

// ---------- helpers ----------

async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || data.message || `Request failed (${response.status})`);
  return data;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text; // never innerHTML: text comes from speech
  return node;
}

const isoDate = (d) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

const prettyDate = (iso, options = { weekday: "long", day: "numeric", month: "long" }) =>
  new Date(`${iso}T00:00`).toLocaleDateString("en-IN", options);

function setStatus(state, label) {
  if (els.status.dataset.state === state && els.status.textContent === label) return;
  els.status.dataset.state = state;
  els.status.textContent = label;
}

function showNotice(message) {
  els.notice.textContent = message || "";
  els.notice.hidden = !message;
}

// ---------- appointment slip ----------

function renderSlip() {
  document.querySelector(".slip").dataset.stage = stage;
  $("stage").textContent = { collecting: "Open", review: "Awaiting your yes", confirmed: "Confirmed" }[stage];
  for (const key of ["patient_name", "doctor_name", "specialty", "reason"]) $(`f-${key}`).textContent = slip[key] || "";
  $("f-time").textContent = slip.time || "--:--";
  $("f-time").classList.toggle("blank", !slip.time);
  $("f-date").textContent = slip.date ? prettyDate(slip.date) : "Date to be chosen";
  $("f-id").textContent = stage === "confirmed" ? slip.id : "Pending";
}

// ---------- availability board ----------

function buildDays() {
  const day = new Date();
  while (els.days.children.length < 7) {
    if (day.getDay() !== 0) {
      const iso = isoDate(day);
      const button = el("button", "", prettyDate(iso, { weekday: "short", day: "numeric" }));
      button.type = "button";
      button.dataset.date = iso;
      button.onclick = () => selectDate(iso);
      els.days.append(button);
    }
    day.setDate(day.getDate() + 1);
  }
  selectedDate = els.days.firstChild.dataset.date;
}

function selectDate(iso) {
  selectedDate = iso;
  if (!els.days.querySelector(`[data-date="${iso}"]`)) {
    const button = el("button", "", prettyDate(iso, { day: "numeric", month: "short" }));
    button.type = "button";
    button.dataset.date = iso;
    button.onclick = () => selectDate(iso);
    els.days.append(button);
  }
  for (const b of els.days.children) b.setAttribute("aria-pressed", b.dataset.date === iso);
  refreshBoard();
}

async function refreshBoard() {
  if (!clinic) return;
  const date = selectedDate;
  try {
    const { open } = await api(`/api/slots?date=${date}`);
    if (date !== selectedDate) return; // a newer date was picked while loading
    const head = el("div", "row times");
    head.append(el("span"), ...clinic.slot_times.map((t) => el("span", "", t)));
    const rows = clinic.doctors.map((doctor) => {
      const row = el("div", "row");
      const name = el("p", "doc", doctor.name);
      name.append(el("small", "", doctor.specialty));
      row.append(name);
      for (const time of clinic.slot_times) {
        const isOpen = open[doctor.id].includes(time);
        const held = slip.doctor_id === doctor.id && slip.date === date && slip.time === time;
        const cell = el("div", held ? `cell held${stage === "confirmed" ? " done" : ""}` : `cell${isOpen ? "" : " taken"}`);
        cell.title = `${doctor.name}, ${time}: ${held ? "this call" : isOpen ? "open" : "unavailable"}`;
        cell.setAttribute("role", "img");
        cell.setAttribute("aria-label", cell.title);
        row.append(cell);
      }
      return row;
    });
    els.grid.style.setProperty("--slots", clinic.slot_times.length);
    els.grid.replaceChildren(head, ...rows);
    // On narrow screens, bring the chosen time into view.
    const chosen = els.grid.querySelector(".held");
    if (chosen) els.grid.parentElement.scrollLeft = chosen.offsetLeft - els.grid.parentElement.clientWidth / 1.5;
  } catch (error) {
    els.grid.replaceChildren(el("p", "empty", error.message));
  }
}

async function refreshAppointments() {
  try {
    const { appointments } = await api("/api/appointments");
    $("count").textContent = appointments.length;
    const items = appointments.map((a) => {
      const item = el("li");
      item.append(
        el("strong", "", `${prettyDate(a.date, { day: "numeric", month: "short" })}, ${a.time}`),
        el("span", "", a.patient_name),
        el("span", "", a.doctor_name),
        el("span", "empty", a.reason),
        el("span", "", a.id),
      );
      return item;
    });
    $("list").replaceChildren(...(items.length ? items : [el("li", "empty", "No appointments yet.")]));
  } catch {
    $("list").replaceChildren(el("li", "empty", "Could not load appointments."));
  }
}

// ---------- live call state ----------

function applySession(state) {
  if (state.transcript.length !== els.transcript.children.length) {
    els.transcript.replaceChildren(...state.transcript.map((line) => {
      const item = el("li", line.role);
      item.append(el("b", "", line.role === "agent" ? "Mira" : "You"), el("span", "", line.text));
      return item;
    }));
    els.transcript.scrollTop = els.transcript.scrollHeight;
  }
  const changed = JSON.stringify([state.slip, state.stage]) !== JSON.stringify([slip, stage]);
  if (changed) {
    slip = state.slip;
    stage = state.stage;
    renderSlip();
    if (slip.date) selectDate(slip.date);
    else refreshBoard();
    if (stage === "confirmed") refreshAppointments();
  }
  if (state.error) showNotice(state.error);
}

async function poll(current) {
  if (call !== current) return;
  try {
    const state = await api(`/api/sessions/${encodeURIComponent(current.id)}`);
    if (call !== current) return;
    applySession(state);
    current.live = state.status === "live";
    current.failures = 0;
    if (state.status === "ended" || state.status === "error") return hangUp(state.error);
  } catch {
    if (++current.failures > 4) return hangUp("Lost contact with the server.");
  }
  setTimeout(() => poll(current), 700);
}

// ---------- microphone and WebRTC ----------

function micMessage(error) {
  if (error.name === "NotAllowedError") return "Microphone blocked. Allow it from the address bar, then try again.";
  if (error.name === "NotFoundError") return "No microphone found. Connect one and try again.";
  if (error.name === "NotReadableError") return "The microphone is in use by another app.";
  return error.message;
}

function gatherCandidates(pc) {
  if (pc.iceGatheringState === "complete") return Promise.resolve();
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, 3000);
    pc.addEventListener("icegatheringstatechange", () => {
      if (pc.iceGatheringState === "complete") { clearTimeout(timer); resolve(); }
    });
  });
}

async function startCall() {
  showNotice("");
  const current = { failures: 0, live: false };
  call = current;
  els.talk.textContent = "Cancel";
  setStatus("connecting", "Connecting");
  slip = {};
  stage = "collecting";
  renderSlip();
  els.transcript.replaceChildren();

  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("Open this page on http://localhost to use the microphone.");
    current.audioContext = new AudioContext();
    const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    if (call !== current) return mic.getTracks().forEach((t) => t.stop());
    current.mic = mic;
    current.micLevel = analyser(current.audioContext, mic);

    const pc = (current.pc = new RTCPeerConnection());
    // Pipecat expects these in this order: audio, camera, screen.
    pc.addTransceiver(mic.getAudioTracks()[0], { direction: "sendrecv", streams: [mic] });
    pc.addTransceiver("video", { direction: "sendrecv" });
    pc.addTransceiver("video", { direction: "sendrecv" });
    pc.ontrack = ({ track }) => {
      if (track.kind !== "audio") return;
      const stream = new MediaStream([track]);
      els.audio.srcObject = stream;
      els.audio.play().catch(() => showNotice("Your browser blocked audio. Click anywhere to hear the agent."));
      current.agentLevel = analyser(current.audioContext, stream);
    };
    pc.onconnectionstatechange = () => {
      if (call === current && pc.connectionState === "failed") hangUp("The audio connection failed. Please try again.");
    };

    // The server uses these pings to know the browser is still there.
    const channel = pc.createDataChannel("chat", { ordered: true });
    channel.onopen = () => { current.ping = setInterval(() => channel.send("ping"), 1000); };

    await pc.setLocalDescription(await pc.createOffer());
    await gatherCandidates(pc);
    if (call !== current) return;
    const answer = await api("/api/offer", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sdp: pc.localDescription.sdp, type: pc.localDescription.type }),
    });
    console.log("WEBRTC ANSWER:", answer);
console.log("RECEIVED PC ID:", answer.pc_id);
    current.id = answer.pc_id;
    if (call !== current) return api(`/api/sessions/${encodeURIComponent(current.id)}/end`, { method: "POST" });
    await pc.setRemoteDescription({ sdp: answer.sdp, type: answer.type });

    els.talk.textContent = "End call";
    els.talk.classList.add("live");
    els.mute.hidden = false;
    current.timeout = setTimeout(() => {
      if (call === current && !current.live) hangUp("The agent did not connect. Check the server log.");
    }, 20000);
    poll(current);
  } catch (error) {
    if (call === current) hangUp(micMessage(error));
  }
}

function hangUp(problem) {
  const current = call;
  if (!current) return;
  call = null;
  clearInterval(current.ping);
  clearTimeout(current.timeout);
  if (current.id) fetch(`/api/sessions/${encodeURIComponent(current.id)}/end`, { method: "POST" }).catch(() => {});
  current.mic?.getTracks().forEach((t) => t.stop());
  current.pc?.close();
  current.audioContext?.close();
  els.audio.srcObject = null;
  els.talk.textContent = "Start call";
  els.talk.classList.remove("live");
  els.mute.hidden = true;
  els.mute.setAttribute("aria-pressed", "false");
  els.mute.textContent = "Mute";
  if (problem) showNotice(problem);
  setStatus(problem ? "error" : "idle", problem ? "Call stopped" : "Call ended");
  refreshAppointments();
  refreshBoard();
}

els.talk.onclick = () => (call ? hangUp() : startCall());
els.mute.onclick = () => {
  const track = call?.mic?.getAudioTracks()[0];
  if (!track) return;
  track.enabled = !track.enabled;
  els.mute.setAttribute("aria-pressed", !track.enabled);
  els.mute.textContent = track.enabled ? "Mute" : "Unmute";
};
document.addEventListener("click", () => els.audio.srcObject && els.audio.play().catch(() => {}));
window.addEventListener("pagehide", () => call?.id && navigator.sendBeacon(`/api/sessions/${encodeURIComponent(call.id)}/end`));

// ---------- live waveform, driven by the real audio ----------

function analyser(context, stream) {
  const node = context.createAnalyser();
  node.fftSize = 256;
  context.createMediaStreamSource(stream).connect(node);
  const data = new Uint8Array(node.frequencyBinCount);
  return () => { node.getByteFrequencyData(data); return data; };
}

const canvas = $("wave");
const pen = canvas.getContext("2d");
let lastVoice = 0;

function draw(now) {
  const bars = 48;
  const mine = call?.micLevel?.();
  const theirs = call?.agentLevel?.();
  const loudness = (d) => (d ? d.slice(0, bars).reduce((a, b) => a + b, 0) / bars : 0);
  if (loudness(theirs) > 12) lastVoice = now;
  const speaking = now - lastVoice < 500;
  const data = speaking ? theirs : mine;

  pen.clearRect(0, 0, canvas.width, canvas.height);
  pen.fillStyle = speaking ? "#ffffff" : "#c8f26a";
  const step = canvas.width / bars;
  for (let i = 0; i < bars; i++) {
    const height = Math.max(6, ((data?.[i] || 0) / 255) * canvas.height);
    pen.globalAlpha = data ? 1 : 0.3;
    pen.beginPath();
    pen.roundRect(i * step + 3, (canvas.height - height) / 2, step - 6, height, 4);
    pen.fill();
  }
  if (call?.live) setStatus(speaking ? "speaking" : "listening", speaking ? "Mira is speaking" : "Listening");
  requestAnimationFrame(draw);
}

// ---------- start up ----------

async function init() {
  buildDays();
  renderSlip();
  requestAnimationFrame(draw);
  els.talk.disabled = true;
  try {
    const health = await api("/api/health");
    if (!health.voice_ready) { showNotice(health.problem); setStatus("error", "Voice not set up"); }
    els.talk.disabled = !health.voice_ready;
    clinic = await api("/api/clinic");
    selectDate(selectedDate);
    // Move to the next open day if today has no times left.
    const { open } = await api(`/api/slots?date=${selectedDate}`);
    if (Object.values(open).every((s) => !s.length)) selectDate(els.days.children[1].dataset.date);
    refreshAppointments();
  } catch {
    showNotice("Cannot reach the server. Start it with: python run.py");
    setStatus("error", "Offline");
  }
}

init();
