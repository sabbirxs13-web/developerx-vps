// Mini Node bot demo: heartbeat + command reply. Run: node mini_node_bot.js
console.log("MINI_NODE_BOT_START");
for (const cmd of ["ping", "status", "hello"])
  console.log(`cmd=${cmd} reply=${cmd === "ping" ? "pong" : cmd === "status" ? "ok" : "hello Isabella"}`);
let i = 0;
const t = setInterval(() => {
  console.log(`MINI_NODE_HEARTBEAT ${++i}`);
  if (i >= 5) { clearInterval(t); console.log("MINI_NODE_BOT_PASS"); }
}, 500);
