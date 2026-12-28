"use strict";
// Plays the made-up payments through the model and shows what happens. The scoring is in model.js, the data in data.js and map.js.
const service = Fraud.load(FRAUD), $ = id => document.getElementById(id);
const HOUR = 3600, PACE = HOUR;                                        // one second here is one hour of payments
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches, mouse = matchMedia("(hover: hover)").matches;
const colour = name => getComputedStyle(document.documentElement).getPropertyValue("--" + name).trim();
const usd = (n, cents = 2) => n.toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: cents, maximumFractionDigits: cents });
const say = word => word.replaceAll("_", " ");
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const day = t => DAYS[new Date(t * 1000).getUTCDay()], hour = t => new Date(t * 1000).toISOString().slice(11, 16);
const make = (tag, text = "", cls = "") => { const e = document.createElement(tag); e.textContent = text; if (cls) e.className = cls; return e; };
// The other country in a payment: where the card is used, or else where the goods go.
const abroad = p => p.used !== p.home ? p.used : p.to !== p.home ? p.to : null;
const DECISION = { allowed: "Allowed", person: "For review", blocked: "Blocked" };

let run, bug = false, codes = null, paused = false, clock = 0;         // clock: seconds this page has been playing
const anyStart = () => service.starts[Math.floor(Math.random() * service.starts.length)];

function begin() {
  run = { now: service.start, next: 0, checked: 0, frauds: 0, stopped: 0, missed: 0, lost: 0, honest: 0, steps: [[service.start, 0]], spells: [], days: new Map() };
  if (bug) run.spells.push({ from: run.now });
  map.clear(); lists.missed.clear(); lists.stopped.clear();
}

function advance(seconds) {
  clock += seconds;
  run.now += seconds * PACE;
  while (run.next < service.count) {
    const p = service.payment(run.next);
    if (p.time > run.now) break;
    run.next++;
    take(p);
  }
  if (run.next === service.count && run.now > service.payment(service.count - 1).time + 4 * HOUR) begin();       // the week is over: once more
}

function take(p) {
  const decision = service.decide(service.score(p, codes)), fraud = p.kind !== "none", allowed = decision === "allowed";
  const name = day(p.time), d = run.days.get(name) ?? { checked: 0, frauds: 0, stopped: 0, missed: 0, lost: 0, honest: 0 };
  run.days.set(name, d);
  for (const s of [run, d]) {
    s.checked++;
    if (fraud) { s.frauds++; if (allowed) { s.missed++; s.lost += p.amount; } else s.stopped++; } else if (!allowed) s.honest++;
  }
  if (fraud && allowed) run.steps.push([p.time, run.lost]);
  const fate = !allowed ? "stopped" : fraud ? "missed" : "fine";
  map.add(p, fate);
  if (fate !== "fine") lists[fate].add({ ...p, decision, fraud, codes });
}

// ---- The map: a lamp lights up in the country where the payment is made ----
const map = (() => {
  const canvas = $("map"), box = canvas.parentElement, ctx = canvas.getContext("2d"), land = document.createElement("canvas");
  const C = Object.fromEntries(["land", "fine", "stopped", "missed", "stage"].map(n => [n, colour(n)]));
  const lit = new Map(), flashes = [], marks = [];
  let size = 6, left = 0, top = 0, ratio = 1;
  const spot = cell => [left + (cell % MAP.cols + .5) * size, top + (Math.floor(cell / MAP.cols) + .5) * size];
  const lamp = (country, n) => MAP.lamps[country][n % MAP.lamps[country].length];
  const dot = (c, [x, y], r) => { c.beginPath(); c.arc(x, y, r, 0, 7); c.fill(); };

  function resize() {
    ratio = Math.min(2, devicePixelRatio || 1);
    const w = box.clientWidth, h = box.clientHeight;
    for (const c of [canvas, land]) { c.width = Math.round(w * ratio); c.height = Math.round(h * ratio); }
    size = Math.min(w / MAP.cols, h / MAP.rows); left = (w - size * MAP.cols) / 2; top = (h - size * MAP.rows) / 2;
    const l = land.getContext("2d");
    l.scale(ratio, ratio); l.fillStyle = C.land;
    MAP.land.forEach((row, r) => [...row].forEach((x, c) => { if (x === "#") dot(l, spot(r * MAP.cols + c), size * .36); }));
  }

  function arc(a, b, part) {                                           // from the card's country to the other one
    const [x0, y0] = spot(a), [x1, y1] = spot(b), cx = (x0 + x1) / 2, cy = (y0 + y1) / 2 - Math.hypot(x1 - x0, y1 - y0) * .28;
    ctx.beginPath(); ctx.moveTo(x0, y0);
    for (let i = 1; i <= 28; i++) { const t = i / 28 * part, u = 1 - t; ctx.lineTo(u * u * x0 + 2 * u * t * cx + t * t * x1, u * u * y0 + 2 * u * t * cy + t * t * y1); }
    ctx.stroke();
  }

  function draw() {
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, canvas.width, canvas.height); ctx.globalAlpha = 1; ctx.drawImage(land, 0, 0); ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.fillStyle = C.fine;
    for (const [cell, born] of lit) { const a = 1 - (clock - born) / 1.1; if (a <= 0) lit.delete(cell); else { ctx.globalAlpha = Math.min(1, a * 1.4); dot(ctx, spot(cell), size * .42); } }
    ctx.strokeStyle = C.stopped;
    while (flashes.length && clock - flashes[0].born > 1.7) flashes.shift();
    for (const f of flashes) {
      const age = clock - f.born, a = Math.min(1, (1.7 - age) / .8);
      if (f.far !== null && !calm) { ctx.globalAlpha = a * .75; ctx.lineWidth = 1.2; arc(f.near, f.far, Math.min(1, age / .35)); }
      ctx.globalAlpha = a; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(...spot(f.cell), Math.max(4, size * .75), 0, 7); ctx.stroke();
    }
    ctx.strokeStyle = C.missed;
    for (const m of marks) {
      const age = clock - m.born;
      if (age < 4 && m.far !== null) { ctx.globalAlpha = Math.min(1, 4 - age); ctx.lineWidth = 2; arc(m.near, m.far, calm ? 1 : Math.min(1, age / .4)); }
      if (age < 1.2 && !calm) { ctx.globalAlpha = 1 - age / 1.2; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(...spot(m.cell), size + age * 26, 0, 7); ctx.stroke(); }
    }
    ctx.globalAlpha = 1;
    for (const m of marks) { const r = Math.max(3.6, size * .68); ctx.fillStyle = "#fff"; dot(ctx, spot(m.cell), r + 1.5); ctx.fillStyle = C.missed; dot(ctx, spot(m.cell), r); }
    const last = marks.at(-1);
    if (last && clock - last.born < 3.4) {                             // name the newest one
      const text = usd(last.amount) + " got through", [x, y] = spot(last.cell);
      ctx.font = `600 ${size < 4 ? 13 : 15}px "Atkinson Hyperlegible Next", sans-serif`;
      const w = ctx.measureText(text).width + 18, right = x + 14 + w < box.clientWidth, bx = Math.max(0, right ? x + 14 : x - 14 - w), by = Math.max(2, y - 13);
      ctx.fillStyle = C.missed; ctx.beginPath(); ctx.roundRect(bx, by, w, 26, 6); ctx.fill();
      ctx.fillStyle = "#2A0803"; ctx.textBaseline = "middle"; ctx.fillText(text, bx + 9, by + 14);
    }
  }

  new ResizeObserver(() => { resize(); draw(); }).observe(box);
  resize();
  return {
    draw, clear() { lit.clear(); flashes.length = marks.length = 0; },
    add(p, fate) {
      const cell = lamp(p.used, p.time * 7 + p.user), other = abroad(p);
      const thing = { cell, near: p.used === p.home ? cell : lamp(p.home, p.user), far: other && (other === p.used ? cell : lamp(other, p.user)), amount: p.amount, born: clock };
      if (fate === "missed") marks.push(thing); else if (fate === "stopped") flashes.push(thing); else if (!calm) lit.set(cell, clock);
    },
  };
})();

// ---- The two lists ----
function makeList(id, most, second, side) {
  const box = $(id), ol = box.querySelector("ol"), count = box.querySelector("h2 span"), waiting = [];
  let rows = [], total = 0;
  const fill = r => {
    const p = r.last, many = r.n > 1;
    const where = many && r.homes.size > 1 ? `Cards from ${r.homes.size} countries, used in ${MAP.names[p.used]}`
      : p.used !== p.home ? `Card from ${MAP.names[p.home]}, used in ${MAP.names[p.used]}` : p.to !== p.home ? `Paid in ${MAP.names[p.home]}, sent to ${MAP.names[p.to]}` : `Paid and sent in ${MAP.names[p.home]}`;
    const what = make("span"), b = make("b", usd(r.sum)), lower = second(p, where);
    what.append(b, many ? ` in ${r.n} payments` : ` ${say(p.shop)}`);
    r.button.replaceChildren(what, make("small", `${day(p.time).slice(0, 3)} ${hour(p.time)}`), make("small", ...lower), make("small", side(p)));
  };
  return {
    add(p) { waiting.push(p); count.textContent = (++total).toLocaleString("en-US"); },
    clear() { rows = []; waiting.length = total = 0; ol.replaceChildren(); count.textContent = "0"; },
    flush() {
      if (!waiting.length || mouse && ol.matches(":hover") || ol.querySelector(":focus-visible")) return;         // don't move a row away from under somebody's hand
      for (const p of waiting.splice(0)) {
        const same = rows.slice(0, 6).find(r => r.last.user === p.user && r.last.fraud === p.fraud && p.time - r.last.time < HOUR);
        const r = same ?? { n: 0, sum: 0, homes: new Set(), button: make("button", "", "row new") };
        r.n++; r.sum += p.amount; r.homes.add(p.home); r.last = p;
        if (!same) {
          r.button.type = "button"; r.button.onclick = () => inside.open(r.last, true);
          const li = make("li"); li.append(r.button); ol.prepend(li); rows.unshift(r);
        }
        fill(r);
      }
      while (rows.length > most) { rows.pop(); ol.lastChild.remove(); }
    },
  };
}
const lists = {
  missed: makeList("missed", 200, (p, where) => [where], () => ""),
  stopped: makeList("stopped", 30, (p, where) => p.fraud ? [where] : ["An honest customer, by mistake", "oops"], p => DECISION[p.decision]),
};

// ---- Health check and money, over time ----
const chart = (() => {
  const box = $("time"), svg = box.querySelector("svg"), tip = box.querySelector(".tip"), NS = "http://www.w3.org/2000/svg";
  const C = Object.fromEntries(["healthy", "missed", "stage-line", "stage-soft"].map(n => [n, colour(n)]));
  const put = (tag, at, text) => { const e = document.createElementNS(NS, tag); for (const k in at) e.setAttribute(k, at[k]); if (text != null) e.textContent = text; svg.append(e); return e; };
  let top = 2000, pointer = null, scale;
  const lostAt = t => run.steps.findLast(s => s[0] <= t)[1], bugAt = t => run.spells.some(s => s.from <= t && t <= (s.to ?? Infinity));

  function draw(seconds = .1) {
    const W = box.clientWidth, H = box.clientHeight, wide = W > 700, L = wide ? parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--left")) * 16 + 8 : 16;
    const R = W - (wide ? 28 : 16), strip = wide ? 16 : 32, y0 = H - 26, y1 = strip + 26, end = Math.max(service.start + 24 * HOUR, run.now);
    const goal = [2000, 5000, 10000, 20000, 50000, 100000].find(n => n >= run.lost * 1.05) ?? 200000;
    top += (goal - top) * Math.min(1, seconds * 6);
    const x = t => L + (t - service.start) / (end - service.start) * (R - L), y = v => y0 - v / top * (y0 - y1), now = x(run.now);
    scale = { L, R, end };
    svg.replaceChildren();
    for (const s of run.spells) {
      const a = x(s.from), w = Math.max(1, x(s.to ?? run.now) - a);
      put("rect", { x: a, y: strip - 8, width: w, height: y0 - strip + 8, fill: C.missed, opacity: .2 });
      if (w > 54) put("text", { x: a + 8, y: y1 - 4, class: "bug" }, "Bug on");
    }
    for (const v of [goal / 2, goal]) if (y(v) > y1 - 3) {
      put("line", { x1: L, x2: R, y1: y(v), y2: y(v), stroke: C["stage-line"] });
      put("text", { x: wide ? L - 12 : R, y: y(v) + (wide ? 5 : -5), "text-anchor": "end" }, usd(v, 0) + (wide ? "" : " lost"));
    }
    put("line", { x1: L, x2: R, y1: y0, y2: y0, stroke: C["stage-soft"], opacity: .6 });
    const hours = (end - service.start) / HOUR, every = hours * (wide ? 1 : 2.4) > 60 ? 24 : hours * (wide ? 1 : 2) > 30 ? 12 : 6;
    for (let t = Math.ceil(service.start / HOUR / every) * every * HOUR; t < end; t += every * HOUR)
      if (x(t) > L + 20 && x(t) < R - 24) put("text", { x: x(t), y: H - 8, "text-anchor": "middle", class: t % 86400 ? "" : "strong" }, t % 86400 ? hour(t) : wide ? day(t) : day(t).slice(0, 3));
    const step = (R - L) / hours, gap = step > 6 ? 2 : step > 3 ? 1 : 0;            // one mark for every hour: the health check was fine every time
    let d = "";
    for (let h = 0; service.start + h * HOUR <= run.now; h++) { const a = L + h * step, w = Math.min(step, now - a) - gap; if (w > 0) d += `M${a.toFixed(1)} ${strip - 5}h${w.toFixed(1)}v10h${(-w).toFixed(1)}z`; }
    put("path", { d, fill: C.healthy });
    put("text", { x: wide ? 24 : L, y: wide ? strip + 5 : strip - 13, class: "strong" }, "Health check");
    if (now + 70 < R || !wide) put("text", { x: wide ? now + 8 : L + 96, y: wide ? strip + 5 : strip - 13 }, "healthy");
    if (wide) put("text", { x: 24, y: y1 + 5, class: "strong" }, "Lost to fraud");
    let line = `M${L} ${y0}`;
    for (const [t, v] of run.steps.slice(1)) line += `H${x(t).toFixed(1)}V${y(v).toFixed(1)}`;
    line += `H${now.toFixed(1)}`;
    put("path", { d: line + `V${y0}H${L}z`, fill: C.missed, opacity: .14 });
    put("path", { d: line, fill: "none", stroke: C.missed, "stroke-width": 2.5, "stroke-linejoin": "round" });
    put("circle", { cx: now, cy: y(run.lost), r: 5, fill: C.missed, stroke: "#fff", "stroke-width": 1.5 });
    if (pointer !== null) {
      const t = Math.min(run.now, Math.max(service.start, service.start + (pointer - L) / (R - L) * (end - service.start))), at = x(t);
      put("line", { x1: at, x2: at, y1: strip - 8, y2: y0, stroke: "#fff", opacity: .7 });
      tip.replaceChildren(make("b", `${usd(lostAt(t), 0)} lost`), make("span", `${day(t)} ${hour(t)}, ${bugAt(t) ? "bug on" : "no bug"}, healthy`));
      tip.hidden = false; tip.style.left = Math.max(4, Math.min(W - tip.offsetWidth - 4, at + (at > W / 2 ? -tip.offsetWidth - 12 : 12))) + "px";
    } else tip.hidden = true;
  }
  box.addEventListener("pointermove", e => { const px = e.clientX - box.getBoundingClientRect().left; pointer = scale && px > scale.L - 6 ? px : null; draw(0); });
  box.addEventListener("pointerleave", () => { pointer = null; draw(0); });
  new ResizeObserver(() => run && draw(0)).observe(box);
  return { draw };
})();

// ---- Look inside one payment, or make one up ----
const inside = (() => {
  const box = $("inside"), rows = $("inside-rows"), about = $("inside-about"), noon = service.start + 6 * HOUR, usual = { time: noon, hour1: 1, hour24: 1, since: 2 * 86400, risk: 0 };
  const STARTS = [
    ["Groceries", "Somebody buys groceries at home.", { ...usual, shop: "grocery", card: "visa", device: "mobile", home: "SG", used: "SG", to: "SG", amount: 42.1, usual: 45 }],
    ["Stolen card", "A stolen card buys electronics and has them sent abroad.", { ...usual, shop: "electronics", card: "visa", device: "desktop", home: "DE", used: "DE", to: "CA", amount: 1500, usual: 52, since: 12 * 86400 }],
    ["Card testing", "Somebody tries stolen cards with tiny payments: 30 in the last hour.", { ...usual, shop: "digital_goods", card: "amex", device: "desktop", home: "AU", used: "BR", to: "JP", amount: 1.2, usual: 1.1, hour1: 30, hour24: 30, since: 4 }],
  ];
  const FIELDS = [["card", "Card"], ["shop", "Shop"], ["device", "Device"], ["home", "Card from"], ["used", "Used in"], ["to", "Sent to"], ["amount", "Amount"], ["usual", "Usual spend"]];
  let p, made, cells = {};
  const name = (k, v) => ["home", "used", "to"].includes(k) ? MAP.names[v] : say(v);

  function show() {
    const sides = [made, null].map(c => { const s = service.score(p, c); return { s, d: service.decide(s) }; });
    sides.forEach(({ s, d }, i) => {
      cells.says[i].textContent = DECISION[d]; cells.says[i].className = d === "person" ? "person" : p.fraud == null ? "" : (d === "allowed") === p.fraud ? "wrong" : "right";
      cells.score[i].textContent = s.toFixed(2);
    });
    for (const [k] of FIELDS) {
      const word = typeof p[k] === "string", given = [made, null].map(c => word ? service.number(k, p[k], c) : p[k].toLocaleString("en-US", { maximumFractionDigits: 2 }));
      given.forEach((v, i) => { cells[k][i].textContent = v; });
      cells[k][0].className = given[0] === given[1] ? "" : "wrong";
    }
  }
  function build() {
    const row = (key, head, cls = "") => { const tr = make("tr", "", cls), th = make("th"); th.scope = "row"; th.append(head); cells[key] = [make("td"), make("td")]; tr.append(th, ...cells[key]); rows.append(tr); };
    row("says", "The service says", "verdict"); row("score", "Fraud score, 0 to 1");
    const g = make("tr", "", "group"), th = make("th", "What the model was given"); th.colSpan = 3; th.scope = "rowgroup"; g.append(th); rows.append(g);
    for (const [k, text] of FIELDS) {
      const label = make("label", text), field = make(service.lists[k] ? "select" : "input");
      field.id = "in-" + k;
      if (service.lists[k]) for (const v of [...service.lists[k]].sort((a, b) => name(k, a).localeCompare(name(k, b)))) { const o = make("option", name(k, v)); o.value = v; field.append(o); }
      else Object.assign(field, { type: "number", min: 0, max: 100000, step: "any", inputMode: "decimal" });
      field.oninput = () => {
        const v = service.lists[k] ? field.value : Math.min(100000, Math.max(0, Number(field.value) || 0));
        p = { ...p, [k]: v, fraud: null, ratio: ["amount", "usual"].includes(k) ? null : p.ratio };
        about.textContent = "Your own payment. Change anything, and both answers change with it."; show();
      };
      label.append(field); row(k, label);
    }
    for (const [text, line, start] of STARTS) { const b = make("button", text); b.type = "button"; b.onclick = () => { load({ ...start }, line); }; box.querySelector(".starts").append(b); }
    $("restart").onclick = () => { let next; do next = anyStart(); while (next === made); made = next; show(); };
    box.querySelector(".close").onclick = () => box.close();
    box.addEventListener("click", e => { if (e.target === box && e.clientX < box.getBoundingClientRect().left) box.close(); });
  }
  function load(payment, line) { p = payment; about.textContent = line; for (const [k] of FIELDS) $("in-" + k).value = typeof p[k] === "number" ? Number(p[k].toFixed(2)) : p[k]; show(); }
  build();
  return {
    get isOpen() { return box.open; },
    open(payment) {
      made = payment?.codes ?? codes ?? anyStart();
      if (payment) load(payment, `${day(payment.time)} ${hour(payment.time)}. ${payment.fraud ? "It was fraud, and it" : "It was an honest customer, and it"} ${{ allowed: "got through", person: "went to review", blocked: "was blocked" }[payment.decision]}.`);
      else load({ ...STARTS[1][2] }, STARTS[1][1]);
      box.showModal(); box.scrollTop = 0;
    },
  };
})();

// ---- Buttons, numbers and the clock ----
function setBug(on) {
  bug = on; codes = on ? anyStart() : null;
  if (on) run.spells.push({ from: run.now }); else if (run.spells.length) run.spells.at(-1).to ??= run.now;
  $("bug").textContent = on ? "Fix the bug" : "Bring the bug back";
  $("state").textContent = on ? "The bug is back. The service makes up its own numbers for card, shop, device and country." : "The service reads every payment the way it was trained to.";
  $("state").className = on ? "bug" : "";
}
function numbers() {
  $("lost").textContent = usd(run.lost, 0); $("checked").textContent = run.checked.toLocaleString("en-US"); $("honest").textContent = run.honest.toLocaleString("en-US");
  $("stopped-n").textContent = `${run.stopped} of ${run.frauds}`; $("clock").textContent = `${day(run.now)} ${hour(run.now)}`;
}
function table() {
  $("days").querySelector("tbody").replaceChildren(...[...run.days].map(([name, d]) => {
    const tr = make("tr"), th = make("th", name); th.scope = "row";
    tr.append(th, ...[d.checked, d.frauds, d.stopped, d.missed].map(n => make("td", n.toLocaleString("en-US"))), make("td", usd(d.lost, 0)), make("td", d.honest)); return tr;
  }));
}
function step(seconds) {
  advance(seconds);
  lists.missed.flush(); lists.stopped.flush(); numbers(); map.draw(); chart.draw(seconds);
  if ($("days").open) table();
}
$("bug").onclick = () => setBug(!bug);
$("pause").onclick = () => { paused = !paused; $("pause").textContent = paused ? "Play" : "Pause"; };
$("try").onclick = () => inside.open();
$("days").addEventListener("toggle", table);

begin(); setBug(false); step(0);
document.fonts?.ready.then(() => step(0));
if (location.hash !== "#still") {                                      // "#still" stops the clock, so a recorder can move it with step()
  let last = performance.now();
  requestAnimationFrame(function frame(t) { const s = Math.min(.1, (t - last) / 1000); last = t; if (!paused && !inside.isOpen) step(Math.max(0, s)); requestAnimationFrame(frame); });
}
