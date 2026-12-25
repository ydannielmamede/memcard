#!/usr/bin/env node
// Captura screenshots do frontend sob tamanho controlado. Sobe o Vite internamente (mesma rede/sandbox).
// Uso: node scripts/shot.mjs [--browser firefox|chromium|webkit] [--size 1440x900] [--theme dark|light] [--compact] [--click "<nome do botão>"] [--wait-ms <ms>] <rota>=<saida.png> ...
// Ex.: node scripts/shot.mjs --browser firefox --size 1440x900 /overview=/tmp/shots/overview.png /games=/tmp/shots/games.png
import { chromium, firefox, webkit } from "playwright";
import { createServer } from "vite";

const args = process.argv.slice(2);
let browserName = process.env.PLAYWRIGHT_BROWSER || "firefox";
let width = 1440;
let height = 900;
let theme = "dark";
let compact = false;
const clicks = [];
let waitMs = 0;
const jobs = [];
for (let i = 0; i < args.length; i++) {
  const a = args[i];
  if (a === "--browser") browserName = args[++i];
  else if (a === "--size") [width, height] = args[++i].split("x").map(Number);
  else if (a === "--theme") theme = args[++i];
  else if (a === "--compact") compact = true;
  else if (a === "--click") clicks.push(args[++i]);
  else if (a === "--wait-ms") waitMs = Number(args[++i]);
  else {
    const eq = a.lastIndexOf("=");
    jobs.push([a.slice(0, eq), a.slice(eq + 1)]);
  }
}

const engines = { chromium, firefox, webkit };
if (!engines[browserName]) {
  console.error(`Browser não suportado: ${browserName} (use firefox, chromium ou webkit)`);
  process.exit(1);
}

const root = new URL("..", import.meta.url).pathname;
const server = await createServer({ root, server: { port: 0, host: "127.0.0.1" }, logLevel: "error" });
await server.listen();
const base = `http://127.0.0.1:${server.httpServer.address().port}`;
const browser = await engines[browserName].launch();
let failed = false;
try {
  for (const [route, out] of jobs) {
    const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 1 });
    const errors = [];
    page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
    page.on("pageerror", (e) => errors.push(String(e)));
    await page.addInitScript(
      ({ t, c }) => {
        localStorage.setItem("memcard.theme", t);
        localStorage.setItem("memcard.compact", String(c));
      },
      { t: theme, c: compact },
    );
    await page.goto(base + route, { waitUntil: "networkidle" });
    for (const label of clicks) {
      await page.getByRole("button", { name: label }).first().click();
    }
    if (waitMs > 0) await page.waitForTimeout(waitMs);
    await page.evaluate(() => document.fonts.ready);
    await page.addStyleTag({ content: "*{animation:none!important;transition:none!important;caret-color:transparent!important}" });
    await page.screenshot({ path: out });
    await page.close();
    if (errors.length) {
      failed = true;
      console.error(`Erros de console em ${route}:\n` + errors.join("\n"));
    }
    console.log("ok", route, "->", out);
  }
} finally {
  await browser.close();
  await server.close();
}
process.exit(failed ? 1 : 0);
