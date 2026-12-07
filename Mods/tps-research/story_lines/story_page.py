import json

S = r"C:\Users\Isaac\AppData\Local\Temp\claude\c--Users-Isaac-Documents-2026-project\0faaa755-65bf-4496-bcbe-ee237f7d1ae7\scratchpad"
data = json.load(open(S + r"\story_map.json", encoding="utf-8"))
blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
n_lines = len(data["lines"])
n_main = sum(1 for s in data["spots"] if s["area"] == "M")
n_side = sum(1 for s in data["spots"] if s["area"] == "S")
n_ctx = len(data["context"])
n_live = sum(1 for s in data["spots"] if s["fit"] == "Done")

html = r"""<title>Jack's Story Lines</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@500;600;700&family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:ital,wght@0,400;0,600;1,400&display=swap">
<style>
  /* A working script for the mod: each BL2 cue line set like a screenplay beat, Jack's TPS reply under it. Same identity as the patch notes. */
  :root {
    --ground: #f3f4f6;
    --surface: #ffffff;
    --ink: #1b2230;
    --muted: #5a6474;
    --rule: #dde1e7;
    --accent: #9a6700;
    --accent-fill: #f2b21b;
    --accent-ink: #1b2230;
    --live: #16794a;
    --live-fill: #e3f4ea;
    --strong-fill: #fbf1d6;
    --good-fill: #eef0f4;
    --tps: #9a3b2f;
    --tps-fill: #f8e7e3;
    --display: "Chakra Petch", "Segoe UI", system-ui, sans-serif;
    --body: "IBM Plex Sans", "Segoe UI", system-ui, sans-serif;
    --mono: "IBM Plex Mono", ui-monospace, "Cascadia Mono", Consolas, monospace;
  }
  @media (prefers-color-scheme: dark) {
    :root:not([data-theme="light"]) {
      color-scheme: dark;
      --ground: #11151c; --surface: #181d26; --ink: #e5e8ed; --muted: #9aa3b0; --rule: #2a313d;
      --accent: #f2b21b; --accent-fill: #f2b21b; --accent-ink: #11151c;
      --live: #5fd39a; --live-fill: #12301f; --strong-fill: #2b2412; --good-fill: #222833; --tps: #f08b7c; --tps-fill: #35201c;
    }
  }
  :root[data-theme="dark"] {
    color-scheme: dark;
    --ground: #11151c; --surface: #181d26; --ink: #e5e8ed; --muted: #9aa3b0; --rule: #2a313d;
    --accent: #f2b21b; --accent-fill: #f2b21b; --accent-ink: #11151c;
    --live: #5fd39a; --live-fill: #12301f; --strong-fill: #2b2412; --good-fill: #222833; --tps: #f08b7c; --tps-fill: #35201c;
  }
  body { background: var(--ground); color: var(--ink); font-family: var(--body); font-size: 15px; line-height: 1.55; padding-inline: 16px; padding-block: 36px 64px; }
  .page { max-width: 58rem; margin: 0 auto; display: grid; gap: 28px; }
  header { display: grid; gap: 12px; }
  .eyebrow { font-family: var(--mono); font-size: 12px; letter-spacing: 0.08em; text-transform: uppercase; color: var(--muted); }
  h1 { font-family: var(--display); font-weight: 700; font-size: clamp(1.9rem, 5vw, 2.6rem); line-height: 1.1; margin: 0; text-wrap: balance; }
  .lede { margin: 0; max-width: 65ch; color: var(--ink); }
  .stats { display: flex; flex-wrap: wrap; gap: 6px 18px; font-family: var(--mono); font-size: 13px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .stats b { color: var(--ink); font-weight: 500; }
  nav.tabs { display: flex; flex-wrap: wrap; gap: 6px; border-bottom: 1px solid var(--rule); padding-bottom: 10px; }
  nav.tabs button { font: 600 14px/1 var(--body); color: var(--muted); background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 9px 12px; cursor: pointer; }
  nav.tabs button[aria-selected="true"] { color: var(--accent-ink); background: var(--accent-fill); }
  nav.tabs button:focus-visible, .chips button:focus-visible, input:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .tools { display: flex; flex-wrap: wrap; gap: 10px 14px; align-items: center; }
  input[type="search"] { font: 14px var(--body); color: var(--ink); background: var(--surface); border: 1px solid var(--rule); border-radius: 4px; padding: 8px 10px; width: min(22rem, 100%); }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .chips button { font: 500 13px/1 var(--body); color: var(--ink); background: var(--surface); border: 1px solid var(--rule); border-radius: 999px; padding: 7px 11px; cursor: pointer; }
  .chips button[aria-pressed="true"] { border-color: var(--accent); color: var(--accent); }
  .count { font-family: var(--mono); font-size: 12.5px; color: var(--muted); }
  ol.beats { list-style: none; margin: 0; padding: 0; display: grid; }
  .beat { display: grid; grid-template-columns: 4.2rem minmax(0, 1fr); gap: 4px 14px; padding: 16px 0; border-top: 1px solid var(--rule); }
  .beat:first-child { border-top: 0; }
  .id { font-family: var(--mono); font-size: 12.5px; color: var(--muted); padding-top: 3px; font-variant-numeric: tabular-nums; }
  .where { font-family: var(--display); font-weight: 600; font-size: 15.5px; line-height: 1.3; display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: baseline; }
  .exchange { display: grid; gap: 8px; margin-top: 8px; }
  .line { display: grid; grid-template-columns: 9.5rem minmax(0, 1fr); gap: 2px 12px; }
  .who { font-family: var(--mono); font-size: 12px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted); padding-top: 3px; }
  .line.jack .who { color: var(--accent); }
  .say { margin: 0; max-width: 62ch; }
  .line.jack .say { font-weight: 600; }
  .key { font-family: var(--mono); font-size: 11.5px; color: var(--muted); overflow-wrap: anywhere; }
  .note { font-size: 13.5px; color: var(--muted); margin: 6px 0 0; max-width: 65ch; }
  .fit { font: 500 11.5px/1 var(--mono); letter-spacing: 0.04em; text-transform: uppercase; padding: 4px 7px; border-radius: 3px; white-space: nowrap; }
  .fit.Done { color: var(--live); background: var(--live-fill); }
  .fit.Strong { color: var(--accent); background: var(--strong-fill); }
  .fit.Good, .fit.Maybe { color: var(--muted); background: var(--good-fill); }
  .scroll { overflow-x: auto; }
  table { border-collapse: collapse; width: 100%; min-width: 42rem; }
  th, td { text-align: left; vertical-align: top; padding: 9px 10px; border-top: 1px solid var(--rule); }
  th { font: 600 12px var(--mono); letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted); border-top: 0; }
  td.txt { max-width: 34rem; }
  .st { font: 500 11.5px/1 var(--mono); text-transform: uppercase; letter-spacing: 0.04em; padding: 4px 7px; border-radius: 3px; white-space: nowrap; }
  .st.placed { color: var(--accent); background: var(--strong-fill); }
  .st.reusable { color: var(--muted); background: var(--good-fill); }
  .st.tps { color: var(--tps); background: var(--tps-fill); }
  .wire { background: var(--surface); border: 1px solid var(--rule); border-radius: 4px; padding: 16px 18px; display: grid; gap: 8px; }
  .wire h2 { font-family: var(--display); font-size: 13px; letter-spacing: 0.14em; text-transform: uppercase; color: var(--accent); margin: 0; }
  .wire p { margin: 0; max-width: 70ch; }
  code { font-family: var(--mono); font-size: 0.9em; }
  .empty { color: var(--muted); padding: 18px 0; }
  @media (max-width: 34rem) {
    .beat { grid-template-columns: minmax(0, 1fr); }
    .line { grid-template-columns: minmax(0, 1fr); }
  }
</style>

<div class="page">
  <header>
    <div class="eyebrow">Doppelganger mod &middot; Timothy's Pre-Sequel lines as BL2 replies</div>
    <h1>Jack's Story Lines</h1>
    <p class="lede">Every story, side-quest and contextual line Jack recorded for the Pre-Sequel, and each spot in Borderlands 2 where one works as his reply. A spot answers one BL2 line: the cue plays, ends, and Jack's line follows.</p>
    <div class="stats"><span><b>__LINES__</b> recorded lines</span><span><b>__MAIN__</b> story spots</span><span><b>__SIDE__</b> side-quest spots</span><span><b>__CTX__</b> moments without a cue line</span><span><b>__LIVE__</b> live in the mod</span></div>
  </header>

  <nav class="tabs" role="tablist" aria-label="Sections">
    <button role="tab" id="tab-story" data-tab="story" aria-selected="true">Story (__MAIN__)</button>
    <button role="tab" id="tab-side" data-tab="side" aria-selected="false">Side quests (__SIDE__)</button>
    <button role="tab" id="tab-other" data-tab="other" aria-selected="false">Other moments (__CTX__)</button>
    <button role="tab" id="tab-lines" data-tab="lines" aria-selected="false">All lines (__LINES__)</button>
  </nav>

  <div class="tools">
    <input type="search" id="q" placeholder="Search lines, places, speakers" aria-label="Search">
    <div class="chips" id="fitchips" aria-label="Fit">
      <button type="button" data-fit="all" aria-pressed="true">Any fit</button>
      <button type="button" data-fit="Strong" aria-pressed="false">Strong</button>
      <button type="button" data-fit="Good" aria-pressed="false">Good</button>
      <button type="button" data-fit="Maybe" aria-pressed="false">Maybe</button>
      <button type="button" data-fit="Done" aria-pressed="false">Live</button>
    </div>
    <div class="chips" id="stchips" aria-label="Status" hidden>
      <button type="button" data-st="all" aria-pressed="true">All</button>
      <button type="button" data-st="placed" aria-pressed="false">Placed</button>
      <button type="button" data-st="reusable" aria-pressed="false">Reusable</button>
      <button type="button" data-st="tps" aria-pressed="false">TPS only</button>
    </div>
    <span class="count" id="count" role="status" aria-live="polite"></span>
  </div>

  <section id="view"></section>

  <div class="wire">
    <h2>How a spot is wired</h2>
    <p>The cue is the BL2 line's sound event (<code>Ak_Play_VO_Ep2_Pt1_01_echo_Angel</code>), caught when its talk starts and when it finishes. The reply is Jack's TPS event; all 318 of them are already in his English voice bank, so adding a spot is one entry in <code>storylines.py</code> plus that episode's subtitle file. Reusable lines are general reactions that fit anywhere a cue calls for one; TPS-only lines name people and places Borderlands 2 does not have.</p>
  </div>
</div>

<script type="application/json" id="data">__DATA__</script>
<script>
(function () {
  var D = JSON.parse(document.getElementById("data").textContent);
  var NAMES = {tinytina: "Tiny Tina", sirhammerlock: "Hammerlock", hammerlock: "Hammerlock", patriciatannis: "Tannis", tannis: "Tannis",
    jacksdouble: "Jack's double", hunterhellquist: "Hunter Hellquist", misterblake: "Mister Blake", incineratorclayton: "Incinerator Clayton",
    lancescapelli: "Lance Scapelli", willthebandit: "Will the Bandit", taggartthehuntsman: "Taggart", hyperionfemale: "Hyperion",
    crankthegoliath: "Crank", shootyface: "Face McShooty", loader1340: "Loader 1340", drzed: "Dr. Zed", zed: "Dr. Zed", mickzaford: "Mick Zaford"};
  function speaker(key) {
    var parts = key.toLowerCase().split("_");
    var kind = parts[parts.length - 2], who = parts[parts.length - 1];
    var name = NAMES[who] || who.charAt(0).toUpperCase() + who.slice(1);
    return name + (kind.indexOf("echo") === 0 ? " (ECHO)" : "");
  }
  function clean(t) { return t.replace(/''/g, '"').replace(/\\n/g, " ").replace(/\s+/g, " ").trim(); }
  function esc(t) { return t.replace(/[&<>"]/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]; }); }
  function fitLabel(f) { return f === "Done" ? "Live" : f; }
  var state = {tab: "story", q: "", fit: "all", st: "all"};
  try { var saved = JSON.parse(localStorage.getItem("storylines-state") || "{}"); for (var k in saved) state[k] = saved[k]; } catch (e) {}
  var h = (location.hash || "").replace("#", "");
  if (["story", "side", "other", "lines"].indexOf(h) >= 0) state.tab = h;
  var view = document.getElementById("view"), count = document.getElementById("count");
  function matches(text) { return !state.q || text.toLowerCase().indexOf(state.q) >= 0; }
  function renderSpots(area) {
    var rows = D.spots.filter(function (s) {
      return s.area === area && (state.fit === "all" || s.fit === state.fit) &&
        matches([s.where, s.cue_text, s.jack_text, s.cue, s.jack, s.note, speaker(s.cue)].join(" "));
    });
    count.textContent = rows.length + " of " + D.spots.filter(function (s) { return s.area === area; }).length;
    if (!rows.length) { view.innerHTML = '<p class="empty">Nothing matches. Clear the search or pick another fit.</p>'; return; }
    view.innerHTML = '<ol class="beats">' + rows.map(function (s) {
      return '<li class="beat"><span class="id">' + s.id + '</span><div>' +
        '<div class="where">' + esc(s.where) + ' <span class="fit ' + s.fit + '">' + fitLabel(s.fit) + '</span></div>' +
        '<div class="exchange">' +
          '<div class="line"><span class="who">' + esc(speaker(s.cue)) + '</span><div><p class="say">' + esc(clean(s.cue_text)) + '</p><span class="key">' + esc(s.cue_event) + '</span></div></div>' +
          '<div class="line jack"><span class="who">Jack</span><div><p class="say">' + esc(clean(s.jack_text)) + '</p><span class="key">' + esc(s.jack) + ' &middot; ' + esc(s.jack_file.replace("Ake_Quince_", "")) + '</span></div></div>' +
        '</div>' + (s.note ? '<p class="note">' + esc(s.note) + '</p>' : '') + '</div></li>';
    }).join("") + '</ol>';
  }
  function renderOther() {
    var rows = D.context.filter(function (c) { return matches(c.where + " " + c.jack_text); });
    count.textContent = rows.length + " of " + D.context.length;
    view.innerHTML = '<p class="note">These have no BL2 line to answer; the mod would need another trigger (an area entered, a mission turned in, a fall).</p><ol class="beats">' +
      rows.map(function (c, i) {
        return '<li class="beat"><span class="id">C' + (D.context.indexOf(c) + 1) + '</span><div><div class="where">' + esc(c.where) + '</div>' +
          '<div class="exchange"><div class="line jack"><span class="who">Jack</span><div><p class="say">' + esc(clean(c.jack_text)) +
          '</p><span class="key">' + esc(c.jack) + '</span></div></div></div></div></li>';
      }).join("") + '</ol>';
  }
  function renderLines() {
    var rows = D.lines.filter(function (l) {
      return (state.st === "all" || l.status === state.st) && matches([l.text, l.key, l.file, l.spots.join(" ")].join(" "));
    });
    count.textContent = rows.length + " of " + D.lines.length;
    var label = {placed: "Placed", reusable: "Reusable", tps: "TPS only"};
    view.innerHTML = rows.length ? '<div class="scroll"><table><thead><tr><th>Line</th><th>Status</th><th>From</th><th>Key</th></tr></thead><tbody>' +
      rows.map(function (l) {
        return '<tr><td class="txt">' + esc(clean(l.text)) + '</td><td><span class="st ' + l.status + '">' + label[l.status] + '</span>' +
          (l.spots.length ? ' <span class="key">' + l.spots.join(", ") + '</span>' : '') + '</td><td>' + esc(l.file) +
          '</td><td class="key">' + esc(l.key.replace("Dlc_Quince_", "")) + '</td></tr>';
      }).join("") + '</tbody></table></div>' : '<p class="empty">Nothing matches. Clear the search or pick another status.</p>';
  }
  function render() {
    document.querySelectorAll("nav.tabs button").forEach(function (b) { b.setAttribute("aria-selected", String(b.dataset.tab === state.tab)); });
    document.getElementById("fitchips").hidden = state.tab === "lines" || state.tab === "other";
    document.getElementById("stchips").hidden = state.tab !== "lines";
    document.querySelectorAll("#fitchips button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.fit === state.fit)); });
    document.querySelectorAll("#stchips button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.st === state.st)); });
    if (state.tab === "story") renderSpots("M");
    else if (state.tab === "side") renderSpots("S");
    else if (state.tab === "other") renderOther();
    else renderLines();
    try { localStorage.setItem("storylines-state", JSON.stringify({tab: state.tab, fit: state.fit, st: state.st})); } catch (e) {}
  }
  document.querySelectorAll("nav.tabs button").forEach(function (b) { b.addEventListener("click", function () { state.tab = b.dataset.tab; render(); }); });
  document.querySelectorAll("#fitchips button").forEach(function (b) { b.addEventListener("click", function () { state.fit = b.dataset.fit; render(); }); });
  document.querySelectorAll("#stchips button").forEach(function (b) { b.addEventListener("click", function () { state.st = b.dataset.st; render(); }); });
  var q = document.getElementById("q");
  q.value = "";
  q.addEventListener("input", function () { state.q = q.value.trim().toLowerCase(); render(); });
  render();
})();
</script>
"""
html = (html.replace("__DATA__", blob).replace("__LINES__", str(n_lines)).replace("__MAIN__", str(n_main))
        .replace("__SIDE__", str(n_side)).replace("__CTX__", str(n_ctx)).replace("__LIVE__", str(n_live)))
open(S + r"\jacks-story-lines.html", "w", encoding="utf-8").write(html)
print("written", len(html))
