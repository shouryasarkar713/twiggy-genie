"use strict";
// Voice in and out. Voice only fills the message box: the user reads it, edits it and presses Send,
// so it passes through exactly the same checks and confirmations as typed text.
const Voice = (() => {
  const $ = (sel) => document.querySelector(sel);
  const LANGUAGES = { "en": "en-IN", "hi": "hi-IN", "hinglish": "en-IN" };
  const ERRORS = {
    "not-allowed": "Microphone permission was denied. Allow it in your browser's site settings, or type your message.",
    "service-not-allowed": "This browser does not allow speech recognition here. Choose server transcription, or type.",
    "audio-capture": "No microphone was found. Connect one, or type your message.",
    "no-speech": "No speech was heard. Try again.",
    "network": "Speech recognition needs a network connection that is not available. Try again, choose server transcription, or type.",
    "language-not-supported": "This browser cannot recognise that language. Pick another, or type.",
  };
  const Recognition = () => window.SpeechRecognition || window.webkitSpeechRecognition;
  let session = null;      // the recording in progress: {cancel(), stop()}
  let serverAvailable = false, serverName = "";

  const say = (text) => { $("#voice-status").textContent = text; };

  function finish(message) {
    session = null;
    $("#mic").classList.remove("listening");
    $("#mic").setAttribute("aria-pressed", "false");
    $("#voice-cancel").hidden = true;
    say(message || "");
  }

  function begin() {
    stopSpeaking(); // do not record our own voice
    $("#mic").classList.add("listening");
    $("#mic").setAttribute("aria-pressed", "true");
    $("#voice-cancel").hidden = false;
  }

  // ---------- recognition in the browser ----------
  function browserSession(language) {
    const input = $("#input"), before = input.value;
    const recognition = new (Recognition())();
    recognition.lang = LANGUAGES[language];
    recognition.interimResults = true;
    let heard = "", confidence = 1, failed = "", cancelled = false;
    const put = (text) => { input.value = [before, text].filter(Boolean).join(" ").slice(0, 1000); };
    const timer = setTimeout(() => recognition.stop(), 20000);
    recognition.onresult = (event) => {
      const results = Array.from(event.results);
      heard = results.map((r) => r[0].transcript).join(" ").trim();
      const finals = results.filter((r) => r.isFinal);
      if (finals.length) confidence = Math.min(...finals.map((r) => r[0].confidence || 1));
      put(heard);
    };
    recognition.onerror = (event) => { failed = event.error; };
    recognition.onend = () => {
      clearTimeout(timer);
      if (cancelled) { input.value = before; return finish("Voice input cancelled."); }
      if (failed && failed !== "aborted") return finish(ERRORS[failed] || `Voice input failed (${failed}). You can type instead.`);
      if (!heard) return finish(ERRORS["no-speech"]);
      input.focus();
      finish(confidence < 0.6 ? "Not sure I heard that correctly. Please check the text before sending." : "Check the text, edit it if needed, then press Send.");
    };
    recognition.start();
    begin();
    say("Listening… speak now. Press the microphone again to stop.");
    return { stop: () => recognition.stop(), cancel: () => { cancelled = true; recognition.abort(); } };
  }

  // ---------- recording for server transcription ----------
  function toWav(samples, rate) {
    const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
    const text = (at, s) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
    text(0, "RIFF"); view.setUint32(4, 36 + samples.length * 2, true); text(8, "WAVEfmt ");
    view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    text(36, "data"); view.setUint32(40, samples.length * 2, true);
    samples.forEach((s, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, s)) * 0x7fff, true));
    return new Blob([view], { type: "audio/wav" });
  }

  async function asWav(blob) {
    const context = new AudioContext();
    try {
      const decoded = await context.decodeAudioData(await blob.arrayBuffer());
      const offline = new OfflineAudioContext(1, Math.ceil(decoded.duration * 16000), 16000);
      const source = offline.createBufferSource();
      source.buffer = decoded;
      source.connect(offline.destination);
      source.start();
      return toWav((await offline.startRendering()).getChannelData(0), 16000);
    } finally {
      context.close();
    }
  }

  async function serverSession(language) {
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (error) {
      say(ERRORS[{ NotAllowedError: "not-allowed", NotFoundError: "audio-capture" }[error.name]] || "The microphone could not be opened. You can type instead.");
      return null;
    }
    const chunks = [], recorder = new MediaRecorder(stream);
    let cancelled = false;
    const timer = setTimeout(() => recorder.state === "recording" && recorder.stop(), 30000);
    recorder.ondataavailable = (event) => chunks.push(event.data);
    recorder.onstop = async () => {
      clearTimeout(timer);
      stream.getTracks().forEach((track) => track.stop());
      if (cancelled) return finish("Voice input cancelled.");
      say("Transcribing…");
      try {
        const response = await fetch(`/api/voice/transcribe?language=${encodeURIComponent(language)}`, {
          method: "POST", headers: { "Content-Type": "audio/wav", Authorization: `Bearer ${sessionStorage.getItem("token")}` },
          body: await asWav(new Blob(chunks, { type: recorder.mimeType })),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error?.message || "Transcription failed. You can type instead.");
        if (cancelled) return finish("Voice input cancelled.");
        const input = $("#input");
        input.value = [input.value, data.transcript].filter(Boolean).join(" ").slice(0, 1000);
        input.focus();
        finish("Check the text, edit it if needed, then press Send.");
      } catch (error) {
        finish(error.message || "Transcription failed. You can type instead.");
      }
    };
    recorder.start();
    begin();
    say("Recording… press the microphone again when you have finished.");
    return { stop: () => recorder.state === "recording" && recorder.stop(), cancel: () => { cancelled = true; if (recorder.state === "recording") recorder.stop(); else finish("Voice input cancelled."); } };
  }

  async function toggle() {
    if (session) return session.stop();
    const language = $("#voice-language").value, method = $("#voice-method").value;
    try {
      session = method === "server" ? await serverSession(language) : browserSession(language);
    } catch {
      finish("Voice input could not start. You can type instead.");
    }
  }

  // ---------- speaking ----------
  const canSpeak = () => Boolean(window.speechSynthesis && window.SpeechSynthesisUtterance);

  function voices() {
    return speechSynthesis.getVoices().filter((v) => /^(en|hi)([-_]|$)/i.test(v.lang));
  }

  function pickVoice(hindi) {
    const all = voices();
    const chosen = all.find((v) => v.name === $("#voice-name").value);
    if (hindi) return all.find((v) => /^hi/i.test(v.lang)) || chosen;
    return chosen || all.find((v) => /en[-_]IN/i.test(v.lang)) || all.find((v) => /^en/i.test(v.lang));
  }

  function fillVoices() {
    const select = $("#voice-name"), before = select.value;
    const options = voices().sort((a, b) => Number(/IN/i.test(b.lang)) - Number(/IN/i.test(a.lang)));
    select.replaceChildren(new Option("Default voice", ""), ...options.map((v) => new Option(`${v.name} (${v.lang})`, v.name)));
    select.value = options.some((v) => v.name === before) ? before : "";
  }

  function stopSpeaking() {
    if (canSpeak()) speechSynthesis.cancel();
    $("#voice-stop").hidden = true;
  }

  function speak(text) {
    if (!canSpeak()) return;
    stopSpeaking();
    const clean = text.replaceAll("**", "").replaceAll("₹", "rupees ").replace(/[•#_`]/g, " ").trim();
    // Hindi script is read by a Hindi voice when there is one; Latin-script Hinglish by the chosen Indian English voice.
    const parts = clean.match(/[\u0900-\u097F][\u0900-\u097F\s,.!?।]*|[^\u0900-\u097F]+/g) || [];
    let missingHindi = false;
    parts.filter((p) => p.trim()).forEach((part, index, all) => {
      const hindi = /[\u0900-\u097F]/.test(part);
      const utterance = new SpeechSynthesisUtterance(part);
      const voice = pickVoice(hindi);
      if (hindi && !(voice && /^hi/i.test(voice.lang))) missingHindi = true;
      if (voice) utterance.voice = voice;
      utterance.lang = voice?.lang || (hindi ? "hi-IN" : "en-IN");
      if (index === all.length - 1) utterance.onend = () => { $("#voice-stop").hidden = true; };
      speechSynthesis.speak(utterance);
    });
    $("#voice-stop").hidden = false;
    if (missingHindi) say("No Hindi voice is installed, so the Hindi part may sound wrong. The text is on screen.");
  }

  // a play button on a finished assistant message; speaks it at once if replies are read aloud
  function reply(node, text, { auto = true } = {}) {
    if (!canSpeak() || !text) return;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "speak";
    button.textContent = "🔊 Play";
    button.setAttribute("aria-label", "Read this reply aloud");
    button.onclick = () => speak(text);
    node.after(button);
    if (auto && $("#speak").checked) speak(text);
  }

  async function setup() {
    const native = Boolean(Recognition());
    const recorder = Boolean(navigator.mediaDevices?.getUserMedia && window.MediaRecorder);
    try {
      const info = await (await fetch("/api/voice/status")).json();
      serverAvailable = info.server_transcription && recorder;
      serverName = info.provider || "";
    } catch {
      serverAvailable = false;
    }
    const methods = [];
    if (native) methods.push(new Option("Browser recognition", "browser"));
    if (serverAvailable) methods.push(new Option(`Server (${serverName})`, "server"));
    $("#voice-method").replaceChildren(...methods);
    $("#mic").hidden = !methods.length;
    $("#voice-options").hidden = !methods.length && !canSpeak();
    $("#voice-input-options").hidden = !methods.length;
    if (!methods.length) say("Voice input is not available in this browser. Type your message instead.");
    $("#voice-output-options").hidden = !canSpeak();
    if (!canSpeak()) say("Spoken replies are not available in this browser.");
    else {
      fillVoices();
      speechSynthesis.onvoiceschanged = fillVoices;
    }
    $("#mic").onclick = toggle;
    $("#voice-cancel").onclick = () => session?.cancel();
    $("#voice-stop").onclick = stopSpeaking;
    $("#voice-method").onchange = (event) => say(event.target.value === "server" ? `Recordings are sent to ${serverName} to be transcribed.` : "");
    window.addEventListener("pagehide", stopSpeaking);
  }

  return { setup, reply, stopSpeaking };
})();
