// ---------- The one way to data: the Android shell, which passes most requests on to Python ----------
const waiting = new Map();
const SECONDS = { app_device: 8, app_now: 8, stop: 10, app_stop_fallback: 10, connect: 930, app_signed_in: 330, review: 330, start: 330, resolve_order: 120, app_resume: 90, app_trade_report: 120, shutdown: 50 };

if (window.GrandeHost) GrandeHost.onmessage = ({ data }) => {
  const reply = JSON.parse(data), request = waiting.get(String(reply.id));
  if (!request) return;
  if (reply.ok) request.done(reply.result); else request.fail(Error(reply.error));
};

/** Resolves to the answer; a refusal's text is written for the owner. */
function ask(operation, payload = {}) {
  if (!window.GrandeHost) return Promise.reject(Error("This page cannot reach GRANDE's engine. Close the app and open it again"));
  const id = String(ask.number = (ask.number || 0) + 1);
  return new Promise((done, fail) => {
    const late = setTimeout(() => fail(Error("GRANDE's engine did not answer in time")), Math.max(SECONDS[operation] || 40, device.starting ? 90 : 0) * 1e3);  // A slow phone needs its time for the first start.
    waiting.set(id, { done, fail, late });
    GrandeHost.postMessage(JSON.stringify({ id, operation, payload }));
  }).finally(() => {
    clearTimeout(waiting.get(id).late);
    waiting.delete(id);
  });
}
