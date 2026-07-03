const SpeechRecognitionAPI =
  window.SpeechRecognition || window.webkitSpeechRecognition;

let recognition;
let audioCtx;
let flowRunning = false;

const statusDiv = () => document.getElementById("status");

function updateStatus(text) {
  statusDiv().innerText = text;
}

function isLocalhost() {
  return (
    window.location.hostname === "localhost" ||
    window.location.hostname === "127.0.0.1"
  );
}

function createRecognition() {
  if (!SpeechRecognitionAPI) {
    return null;
  }

  const instance = new SpeechRecognitionAPI();
  instance.lang = "en-US";
  instance.interimResults = false;
  instance.maxAlternatives = 1;
  return instance;
}

function ensureSecureOrigin() {
  if (window.isSecureContext || isLocalhost()) {
    return true;
  }

  updateStatus("Open this app on HTTPS or localhost to use the microphone.");
  return false;
}

// Short beep before each listening stage.
function beep() {
  try {
    if (!audioCtx) {
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    }

    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    gain.gain.value = 0.1;
    osc.type = "sine";
    osc.frequency.setValueAtTime(800, audioCtx.currentTime);
    osc.connect(gain);
    gain.connect(audioCtx.destination);
    osc.start();
    osc.stop(audioCtx.currentTime + 0.12);
  } catch (err) {
    // Do nothing if browser blocks audio context setup.
  }
}

function speak(text) {
  return new Promise((resolve) => {
    if (!("speechSynthesis" in window)) {
      resolve();
      return;
    }

    const utter = new SpeechSynthesisUtterance(text);
    utter.onend = resolve;
    utter.onerror = resolve;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utter);
  });
}

async function requestMicPermission() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    throw new Error("mic_unsupported");
  }

  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  stream.getTracks().forEach((track) => track.stop());
}

function listenOnce() {
  return new Promise((resolve, reject) => {
    updateStatus("Listening...");
    beep();

    let resolved = false;

    recognition.onresult = (event) => {
      resolved = true;
      recognition.stop();
      resolve(event.results[0][0].transcript);
    };

    recognition.onerror = (event) => {
      resolved = true;
      reject(new Error(event.error));
    };

    recognition.onend = () => {
      if (!resolved) {
        reject(new Error("no-speech"));
      }
    };

    try {
      recognition.start();
    } catch (err) {
      reject(err);
    }
  });
}

function toMessage(err) {
  switch (err.message) {
    case "not-allowed":
    case "service-not-allowed":
      return "Microphone permission was denied in the browser.";
    case "audio-capture":
      return "No microphone was found. Check your device settings.";
    case "network":
      return "Speech service is unavailable. Check your internet connection.";
    case "no-speech":
      return "No speech detected. Click Any Button or press any key and try again.";
    case "mic_unsupported":
      return "This browser cannot request microphone access.";
    default:
      return "Voice input failed. Click Any Button or press any key and try again.";
  }
}

function normalizeSpokenEmail(rawText) {
  if (!rawText) return "";
  let email = rawText.toLowerCase().trim();

  // Multi-word "@" phrases (longest first)
  email = email
    .replace(/\bat the rate of\b/gi, "@")
    .replace(/\bat the rate\b/gi, "@")
    .replace(/\badd the rate of\b/gi, "@")
    .replace(/\badd the rate\b/gi, "@")
    .replace(/\band the rate\b/gi, "@")
    .replace(/\bat rate\b/gi, "@")
    .replace(/\bat sign\b/gi, "@")
    .replace(/\bat symbol\b/gi, "@")
    .replace(/\bad sign\b/gi, "@")
    .replace(/\bad symbol\b/gi, "@")
    .replace(/\badd sign\b/gi, "@")
    .replace(/\badd symbol\b/gi, "@");

  // Single-word "at" → "@" (only if no @ yet)
  if (!email.includes("@")) email = email.replace(/\bat\b/g, "@");
  if (!email.includes("@")) email = email.replace(/\badd\b/g, "@");
  if (!email.includes("@")) email = email.replace(/\bad\b/g, "@");

  // "dot" / "point" / "period" / "full stop" → "."
  email = email
    .replace(/\bfull stop\b/g, ".")
    .replace(/\bdot\b/g, ".")
    .replace(/\bpoint\b/g, ".")
    .replace(/\bperiod\b/g, ".");

  // Fix split domain names
  email = email
    .replace(/g\s+mail/g, "gmail")
    .replace(/hot\s+mail/g, "hotmail")
    .replace(/out\s+look/g, "outlook")
    .replace(/ya\s+hoo/g, "yahoo");

  // Number words → digits
  email = email
    .replace(/\bzero\b/g, "0").replace(/\boh\b/g, "0")
    .replace(/\bone\b/g, "1").replace(/\btwo\b/g, "2").replace(/\btoo\b/g, "2").replace(/\bto\b/g, "2")
    .replace(/\bthree\b/g, "3").replace(/\bfour\b/g, "4").replace(/\bfor\b/g, "4")
    .replace(/\bfive\b/g, "5").replace(/\bsix\b/g, "6")
    .replace(/\bseven\b/g, "7").replace(/\beight\b/g, "8").replace(/\bate\b/g, "8")
    .replace(/\bnine\b/g, "9");

  // Remove all spaces
  email = email.replace(/\s+/g, "");

  // Fallback: insert @ before common domains if still missing
  if (!email.includes("@")) {
    const domains = ["gmail.com","yahoo.com","outlook.com","hotmail.com",
                     "mail.com","live.com","icloud.com","aol.com",
                     "gmail","yahoo","outlook","hotmail"];
    for (const d of domains) {
      const idx = email.indexOf(d);
      if (idx > 0) { email = email.substring(0, idx) + "@" + email.substring(idx); break; }
    }
  }

  // Clean up stray punctuation around @
  email = email.replace(/\.@/g, "@").replace(/@\./g, "@");
  const firstAt = email.indexOf("@");
  if (firstAt !== -1) {
    email = email.substring(0, firstAt + 1) + email.substring(firstAt + 1).replace(/@/g, "");
  }

  return email;
}

async function captureIntoField(fieldId, prompt, confirmPrefix) {
  await speak(prompt);
  const text = await listenOnce();
  let value = text;
  // Normalize email addresses for the recipient field
  if (fieldId === "to") {
    value = normalizeSpokenEmail(text);
    console.log("Email normalized:", text, "→", value);
  }
  document.getElementById(fieldId).value = value;
  updateStatus("Captured " + fieldId + ".");
  if (fieldId === "to") {
    const spelled = value.replace(/@/g, " at ").replace(/\./g, " dot ");
    await speak(confirmPrefix + spelled);
  } else {
    await speak(confirmPrefix + text);
  }
}

async function runVoiceFlow(button) {
  if (flowRunning) {
    return;
  }

  if (!ensureSecureOrigin()) {
    return;
  }

  if (!recognition) {
    recognition = createRecognition();
  }

  if (!recognition) {
    updateStatus("Speech recognition is not supported in this browser.");
    return;
  }

  flowRunning = true;
  button.disabled = true;

  try {
    updateStatus("Requesting microphone permission...");
    await requestMicPermission();
    await speak("Voice assistant activated.");

    await captureIntoField(
      "to",
      "Please say the recipient email address.",
      "You said "
    );
    await captureIntoField("subject", "Now please say the subject.", "Subject is ");
    await captureIntoField(
      "message",
      "Now please say the message.",
      "Message recorded. "
    );

    updateStatus("All fields captured. You can send the email now.");
    await speak("All fields are captured. You can now send the email.");
  } catch (err) {
    updateStatus(toMessage(err));
  } finally {
    flowRunning = false;
    button.disabled = false;
  }
}

window.addEventListener("load", () => {
  const startBtn = document.getElementById("startVoice");
  if (!startBtn) {
    return;
  }

  if (!SpeechRecognitionAPI) {
    updateStatus("Speech recognition is not supported in this browser.");
    startBtn.disabled = true;
    return;
  }

  updateStatus("Click Any Button or press any key to begin.");
  startBtn.addEventListener("click", () => runVoiceFlow(startBtn));
  document.addEventListener(
    "keydown",
    () => {
      runVoiceFlow(startBtn);
    },
    { once: true }
  );
});