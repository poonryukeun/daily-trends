#!/usr/bin/env node
// Local visual QA helper. Requires Chrome started with --remote-debugging-port=9222.

import fs from "node:fs/promises";

const width = Number(process.argv[2] || 390);
const height = Number(process.argv[3] || 1600);
const output = process.argv[4] || `/tmp/trend-${width}.png`;
const url =
  "file:///Users/kkpoon/Documents/ChatGPT/%E6%AF%8F%E6%97%A5%E7%BD%91%E7%BB%9C%E7%83%AD%E8%AF%8D/site/index.html?layout-debug=1";

const targets = await fetch("http://127.0.0.1:9222/json").then((response) =>
  response.json(),
);
const target = targets.find((entry) => entry.type === "page");
if (!target) throw new Error("No Chrome page target found");

const socket = new WebSocket(target.webSocketDebuggerUrl);
const pending = new Map();
let sequence = 0;

socket.addEventListener("message", (event) => {
  const message = JSON.parse(event.data);
  if (!message.id || !pending.has(message.id)) return;
  const { resolve, reject } = pending.get(message.id);
  pending.delete(message.id);
  if (message.error) reject(new Error(message.error.message));
  else resolve(message.result);
});

await new Promise((resolve, reject) => {
  socket.addEventListener("open", resolve, { once: true });
  socket.addEventListener("error", reject, { once: true });
});

function command(method, params = {}) {
  const id = ++sequence;
  socket.send(JSON.stringify({ id, method, params }));
  return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
}

await command("Page.enable");
await command("Runtime.enable");
await command("Emulation.setDeviceMetricsOverride", {
  width,
  height,
  deviceScaleFactor: 1,
  mobile: width < 768,
  screenWidth: width,
  screenHeight: height,
});
await command("Page.navigate", { url });
await new Promise((resolve) => setTimeout(resolve, 2500));

const metrics = await command("Runtime.evaluate", {
  expression: `JSON.stringify({
    viewport: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
    ready: Boolean(document.querySelector(".topic-row")),
    overflow: [...document.querySelectorAll("body *")]
      .filter((element) => {
        const rect = element.getBoundingClientRect();
        return rect.right > document.documentElement.clientWidth + 1 || rect.left < -1;
      })
      .slice(0, 12)
      .map((element) => element.tagName.toLowerCase() + "." + element.className)
  })`,
  returnByValue: true,
});
const interactionChecks = await command("Runtime.evaluate", {
  expression: `(() => {
    const search = document.querySelector("#topic-search");
    const countRows = () => document.querySelectorAll(".topic-row").length;
    search.value = "东北师范";
    search.dispatchEvent(new Event("input", { bubbles: true }));
    const searchCount = countRows();
    document.querySelector("#reset-filters").click();
    document.querySelector('[data-source="weibo"]').click();
    const sourceCount = countRows();
    search.value = "__no_matching_topic__";
    search.dispatchEvent(new Event("input", { bubbles: true }));
    const emptyCount = countRows();
    const emptyShown = !document.querySelector("#empty-state").hidden;
    document.querySelector("#reset-filters").click();
    return JSON.stringify({
      initialTopics: document.querySelectorAll(".topic-row").length,
      searchCount,
      sourceCount,
      emptyCount,
      emptyShown,
      detailsCount: document.querySelectorAll(".topic-details").length,
      archiveLinks: document.querySelectorAll("#archive-list a").length,
    });
  })()`,
  returnByValue: true,
});
const screenshot = await command("Page.captureScreenshot", {
  format: "png",
  captureBeyondViewport: false,
});
await fs.writeFile(output, Buffer.from(screenshot.data, "base64"));
console.log(metrics.result.value);
console.log(interactionChecks.result.value);
console.log(`Wrote ${output}`);
socket.close();
