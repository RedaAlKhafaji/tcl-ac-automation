// TCL Grid Guard heartbeat for Shelly Gen2 / Gen3 / Gen4 devices (Plus, Pro, Mini, Plug S...).
// Plug the Shelly into a GRID-ONLY outlet. While the grid is up it sends {"grid":"on"} every
// INTERVAL_S seconds. When the grid drops, the Shelly loses power and goes silent; Grid Guard
// treats the silence as an outage (WEBHOOK_STALE_ACTION=off).

let CONFIG = {
  url: "https://YOUR-SERVICE.onrender.com/webhook",
  secret: "PASTE_YOUR_WEBHOOK_SECRET_HERE",
  interval_s: 60,
};

function sendHeartbeat() {
  Shelly.call(
    "HTTP.Request",
    {
      method: "POST",
      url: CONFIG.url,
      headers: { "X-Webhook-Secret": CONFIG.secret, "Content-Type": "application/json" },
      body: JSON.stringify({ grid: "on" }),
      timeout: 10,
    },
    function (res, errCode, errMsg) {
      if (errCode !== 0) {
        print("Grid Guard: request failed: " + errMsg);
      } else if (res.code !== 200) {
        print("Grid Guard: HTTP " + res.code + " " + res.body);
      }
    }
  );
}

sendHeartbeat();
Timer.set(CONFIG.interval_s * 1000, true, sendHeartbeat);
