// Ponte WhatsApp Web (Baileys) <-> servidor Genius Agenda AI.
//
// Conecta no WhatsApp do usuário pelo QR code e escuta SÓ a conversa
// "Você" (mensagens para si mesmo). Cada mensagem vai para o servidor
// Python (POST /bridge/message), e a resposta volta para a mesma conversa.
// Também expõe POST /send em localhost, usado pelos lembretes e pelos cards.
//
// Uso: node index.js   (lê BRIDGE_SECRET, BRIDGE_PORT e APP_URL do ../.env)

const fs = require("fs");
const http = require("http");
const path = require("path");
const pino = require("pino");
const qrcode = require("qrcode-terminal");
const {
  default: makeWASocket,
  useMultiFileAuthState,
  fetchLatestBaileysVersion,
  jidNormalizedUser,
  DisconnectReason,
} = require("@whiskeysockets/baileys");

// --- configuração (.env do projeto) ---------------------------------------
function loadEnv(file) {
  const env = {};
  if (!fs.existsSync(file)) return env;
  for (const line of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    const m = line.match(/^([A-Z0-9_]+)=(.*)$/);
    if (m) env[m[1]] = m[2].trim();
  }
  return env;
}
const env = { ...loadEnv(path.join(__dirname, "..", ".env")), ...process.env };
const SECRET = env.BRIDGE_SECRET;
const PORT = Number(env.BRIDGE_PORT || 3001);
const APP_URL = (env.APP_URL || "http://localhost:8000").replace(/\/$/, "");
const BOT_PREFIX = "🤖 ";
const MAX_BODY = 8 * 1024 * 1024; // cards em base64 cabem com folga
if (!SECRET) {
  console.error("Defina BRIDGE_SECRET no .env");
  process.exit(1);
}

const logger = pino({ level: "warn" });
const startedAt = Math.floor(Date.now() / 1000);
const sentByBot = new Set(); // ids das mensagens do bot, para não responder a si mesmo
let sock = null;
let selfJids = new Set();
let selfChat = null; // conversa "Você" como o WhatsApp a identifica (pode ser @lid)

function remember(id) {
  if (!id) return;
  sentByBot.add(id);
  if (sentByBot.size > 1000) sentByBot.delete(sentByBot.values().next().value);
}

function textOf(message) {
  const m = message?.message;
  if (!m) return null;
  return (
    m.conversation ||
    m.extendedTextMessage?.text ||
    m.ephemeralMessage?.message?.extendedTextMessage?.text ||
    m.ephemeralMessage?.message?.conversation ||
    null
  );
}

function selfTarget() {
  // Responde na mesma conversa de onde veio a mensagem; o formato @lid é o atual
  return selfChat || jidNormalizedUser(sock.user.lid || sock.user.id);
}

async function sendText(text) {
  const sent = await sock.sendMessage(selfTarget(), { text: BOT_PREFIX + text });
  remember(sent?.key?.id);
  return sent?.key?.id;
}

async function sendImage(buffer, caption, mimetype) {
  const sent = await sock.sendMessage(selfTarget(), {
    image: buffer,
    caption: BOT_PREFIX + (caption || ""),
    mimetype: mimetype || "image/jpeg",
  });
  remember(sent?.key?.id);
  return sent?.key?.id;
}

async function askServer(id, text) {
  const res = await fetch(`${APP_URL}/bridge/message`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Bridge-Secret": SECRET },
    body: JSON.stringify({ id, text, sender: jidNormalizedUser(sock.user.id) }),
  });
  if (!res.ok) throw new Error(`servidor respondeu HTTP ${res.status}`);
  return (await res.json()).reply;
}

async function onMessage(msg) {
  const id = msg.key?.id;
  const chat = jidNormalizedUser(msg.key?.remoteJid || "");
  if (env.BRIDGE_DEBUG) {
    console.log("[debug]", JSON.stringify({ chat, fromMe: msg.key?.fromMe, self: [...selfJids],
      ts: Number(msg.messageTimestamp || 0), startedAt, hasText: Boolean(textOf(msg)),
      keys: Object.keys(msg.message || {}) }));
  }
  if (!id || !msg.key.fromMe || !selfJids.has(chat)) return; // só a conversa "Você"
  if (sentByBot.has(id)) return;
  const text = textOf(msg);
  if (!text || text.startsWith(BOT_PREFIX)) return;
  if (Number(msg.messageTimestamp || 0) < startedAt - 30) return; // ignora histórico

  selfChat = msg.key.remoteJid;
  console.log(`[mensagem] ${id} (${text.length} caracteres)`); // sem conteúdo: privacidade
  try {
    const reply = await askServer(id, text);
    if (reply) await sendText(reply);
  } catch (err) {
    console.error("[erro]", err.message);
    await sendText("Não consegui processar agora. O servidor do assistente está rodando?");
  }
}

async function connect() {
  const { state, saveCreds } = await useMultiFileAuthState(path.join(__dirname, "auth"));
  const { version } = await fetchLatestBaileysVersion();
  sock = makeWASocket({ version, auth: state, logger, markOnlineOnConnect: false });

  sock.ev.on("creds.update", saveCreds);
  sock.ev.on("connection.update", ({ connection, lastDisconnect, qr }) => {
    if (qr) {
      console.log("\nEscaneie no WhatsApp: Configurações > Aparelhos conectados > Conectar aparelho\n");
      qrcode.generate(qr, { small: true });
    }
    if (connection === "open") {
      selfJids = new Set([sock.user.id, sock.user.lid].filter(Boolean).map(jidNormalizedUser));
      console.log("[conectado] Converse com o assistente na conversa 'Você' do WhatsApp.");
    }
    if (connection === "close") {
      const code = lastDisconnect?.error?.output?.statusCode;
      if (code === DisconnectReason.loggedOut) {
        console.error("[desconectado] Sessão encerrada. Apague a pasta bridge/auth e rode de novo.");
        process.exit(1);
      }
      console.log("[reconectando]", code ?? "");
      setTimeout(connect, 2000);
    }
  });
  sock.ev.on("messages.upsert", ({ messages }) => {
    for (const msg of messages) onMessage(msg).catch((e) => console.error("[erro]", e.message));
  });
}

// --- POST /send (lembretes e cards) ----------------------------------------
http
  .createServer((req, res) => {
    if (req.method !== "POST" || req.url !== "/send") return res.writeHead(404).end();
    if (req.headers["x-bridge-secret"] !== SECRET) return res.writeHead(401).end();
    let body = "";
    req.on("data", (chunk) => {
      body += chunk;
      if (body.length > MAX_BODY) req.destroy();
    });
    req.on("end", async () => {
      try {
        if (!sock?.user) throw new Error("WhatsApp não conectado");
        const payload = JSON.parse(body);
        const id = payload.image_base64
          ? await sendImage(Buffer.from(payload.image_base64, "base64"), payload.caption, payload.mime_type)
          : await sendText(payload.text || "");
        res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ id }));
      } catch (err) {
        res.writeHead(503, { "Content-Type": "application/json" })
          .end(JSON.stringify({ error: err.message }));
      }
    });
  })
  .listen(PORT, "127.0.0.1", () => console.log(`[ponte] envio local em http://127.0.0.1:${PORT}/send`));

// Logo após parear, o Baileys pede reenvio de mensagens que ainda não consegue
// decifrar, e o WhatsApp às vezes responde "bad-request". Esse erro escapa como
// promessa rejeitada e derrubava a ponte; registra e segue conectado.
process.on("unhandledRejection", (err) => {
  console.error("[aviso] erro interno ignorado:", err?.message || err);
});

connect();
