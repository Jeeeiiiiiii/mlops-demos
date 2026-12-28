// The fraud service's scoring, in the browser: the same trees and the same inputs as serving/predict.py in the project.
// tests/test_live_fraud.py runs both on every payment and compares the scores.
const Fraud = (() => {
  const bytes = text => Uint8Array.from(atob(text), c => c.charCodeAt(0));
  const floats = text => new Float32Array(bytes(text).buffer), whole = text => new Uint32Array(bytes(text).buffer);
  const WORDS = ["shop", "card", "device", "used", "home", "to"];

  function load(data) {
    const c = data.columns, col = {};
    for (const k of [...WORDS, "hour1", "hour24", "kind"]) col[k] = bytes(c[k]);
    for (const k of ["since", "usual", "ratio", "risk"]) col[k] = floats(c[k]);
    for (const k of ["time", "cents", "user"]) col[k] = whole(c[k]);
    const { sizes } = data.trees, feature = bytes(data.trees.feature), value = floats(data.trees.value), left = bytes(data.trees.left);
    const lists = { shop: data.classes.merchant_category, card: data.classes.card_type, device: data.classes.device_type,
      used: data.classes.ip_country, home: data.classes.ip_country, to: data.classes.ip_country };
    const x = new Float32Array(22);

    const payment = i => {
      const p = { time: col.time[i], amount: col.cents[i] / 100, user: col.user[i], kind: data.kinds[col.kind[i]] };
      for (const k of WORDS) p[k] = lists[k][col[k][i]];
      for (const k of ["hour1", "hour24", "since", "usual", "ratio", "risk"]) p[k] = col[k][i];
      return p;
    };

    // The number the model is given for a word. Fixed: its place in training's list. With the bug: whatever hash() gave at this start.
    const number = (k, word, codes) => codes ? codes[word] : lists[k].indexOf(word);

    function inputs(p, codes) {
      const at = new Date(p.time * 1000), unknown = codes ? codes.unknown : 0;
      const ratio = p.ratio ?? (p.usual ? Number((p.amount / p.usual).toFixed(4)) : 1);
      return x.set([...WORDS.map(k => number(k, p[k], codes)), unknown, unknown, unknown, p.amount, at.getUTCHours(), (at.getUTCDay() + 6) % 7,
        p.home === p.to ? 1 : 0, p.used === p.home ? 1 : 0, p.used === p.to ? 1 : 0, Math.log1p(p.amount), p.hour1, p.hour24, p.since, p.usual, ratio, p.risk]), x;
    }

    function score(p, codes = null) {
      const v = inputs(p, codes);
      let sum = 0;
      for (let t = 0, root = 0; t < sizes.length; root += sizes[t++]) {
        let n = root;
        while (feature[n] !== 255) n = root + left[n] + (v[feature[n]] < value[n] ? 0 : 1);
        sum = Math.fround(sum + value[n]);
      }
      return 1 / (1 + Math.exp(-sum));
    }

    const decide = s => s >= data.block ? "blocked" : s >= data.review ? "person" : "allowed";
    return { count: data.count, start: data.start, starts: data.starts, lists, result: data.result, usualForNew: data.usualForNew, payment, number, score, decide };
  }
  return { load };
})();
if (typeof module !== "undefined") module.exports = Fraud;
