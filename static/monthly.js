// Monthly km and fuel money per vehicle.

const admin = Boolean($("table").dataset.admin);
const money = (n) => "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 0 });

async function load() {
  const month = $("month").value;
  if (!month) return;
  $("csv").href = "/api/monthly.csv?month=" + month;
  $("status").textContent = "Calculating…";
  const rows = await getJSON("/api/monthly?month=" + month);
  $("status").textContent = "";
  $("table").innerHTML = rows.length ? `<thead><tr><th>Vehicle</th><th>Days</th><th>Km</th><th>✓ Verified</th><th>? Unclear</th><th>! Suspicious</th><th>Client visits</th><th>₹ per km</th><th>Fuel money</th></tr></thead><tbody>` +
    rows.map((v) => `<tr><td><b>${esc(v.device)}</b></td><td>${v.days}</td><td><b>${v.km.toFixed(1)}</b></td><td>${v.verified.toFixed(1)}</td><td>${v.unclear.toFixed(1)}</td><td>${v.suspicious.toFixed(1)}</td><td>${v.client_visits}</td>
      <td>${admin ? `<input class="rate" type="number" min="0" max="1000" step="0.1" value="${v.rate ?? ""}" placeholder="Set" data-device="${esc(v.device)}" aria-label="Rate for ${esc(v.device)}">` : v.rate ?? "–"}</td>
      <td>${v.amount == null ? "Set the rate" : `<b>${money(v.amount)}</b>`}</td></tr>`).join("") + "</tbody>" : "<tr><td>No trips in this month.</td></tr>";
}
$("table").addEventListener("change", async (e) => {
  if (!e.target.dataset.device) return;
  const r = await fetch("/api/rate", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ device: e.target.dataset.device, rate: e.target.value }) });
  await load();
  if (!r.ok) $("status").textContent = (await r.json()).error;
});
$("month").onchange = load;
load();
