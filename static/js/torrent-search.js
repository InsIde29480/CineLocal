// ═══════════════════════════════════════════════════════════════════
// TORRENT-SEARCH — recherche avec les greffons de qBittorrent : lancement,
// filtres, tri, et choix d'un résultat qui remplit le formulaire.
// Dépend de : utils.js (escHtml, fmtSize) ; downloads.js (_dlKind,
// _dlEngine, updateDownloadPreview).
// ═══════════════════════════════════════════════════════════════════

var _tsId = null;            // recherche affichée
var _tsTimer = null;
var _tsData = { running: false, engines: [], results: [] };
var _tsShown = [];           // résultats visibles, dans l'ordre affiché
var _TS_MAX_ROWS = 100;

function _tsSetStatus(cls, text) {
  var el = document.getElementById('tsStatus');
  el.className = 'set-status ' + cls;
  el.textContent = text;
}

function loadSearchPlugins() {
  fetch('/api/search/plugins')
    .then(function (r) { return r.json(); })
    .then(function (data) {
      if (data.error) { _tsSetStatus('err', '✗ ' + data.error); return; }
      if (!data.plugins.length) {
        _tsSetStatus('', 'Pour activer la recherche, copie les greffons de qBittorrent dans ' + data.folder + ' (voir le README).');
      }
      var broken = data.plugins.filter(function (p) { return p.error; });
      if (broken.length) {
        _tsSetStatus('err', '✗ Greffon(s) illisible(s) : '
          + broken.map(function (p) { return p.name + ' (' + p.error + ')'; }).join(', '));
      }
      document.getElementById('tsButton').disabled = broken.length === data.plugins.length;
    })
    .catch(function () { _tsSetStatus('err', '✗ Serveur injoignable.'); });
}

// ─── RECHERCHE ─────────────────────────────────────────────────────
function startTorrentSearch(event) {
  event.preventDefault();
  stopTorrentSearch();
  _tsSetStatus('', 'Recherche…');
  fetch('/api/search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ words: document.getElementById('tsWords').value, kind: _dlKind }),
  })
    .then(function (r) { return r.json(); })
    .then(function (res) {
      if (res.error) { _tsSetStatus('err', '✗ ' + res.error); return; }
      _tsId = res.id;
      _tsData = { running: true, engines: [], results: [] };
      document.getElementById('tsFilter').value = '';
      document.getElementById('tsQuality').value = '';
      document.getElementById('tsEngine').innerHTML = '';
      document.getElementById('tsPanel').style.display = 'block';
      renderTorrentResults();
      _tsPoll(res.id);
    })
    .catch(function () { _tsSetStatus('err', '✗ Serveur injoignable.'); });
}

function stopTorrentSearch() {
  clearTimeout(_tsTimer);
  if (_tsId && _tsData.running) fetch('/api/search/' + _tsId, { method: 'DELETE' });
  if (_tsData.running) _tsSetStatus('', '');
  _tsData.running = false;
  _tsId = null;
}

function _tsPoll(id) {
  fetch('/api/search/' + id)
    .then(function (r) { return r.json(); })
    .then(function (data) {
      if (id !== _tsId) return;                  // une autre recherche a pris la place
      if (data.error) { _tsId = null; _tsSetStatus('err', '✗ ' + data.error); return; }
      _tsData = data;
      var waiting = data.engines.filter(function (e) { return e.status === 'running'; });
      var failed = data.engines.filter(function (e) { return e.error; });
      _tsSetStatus(!data.running && failed.length ? 'err' : '',
        (waiting.length ? 'Recherche en cours : ' + waiting.map(function (e) { return e.name; }).join(', ') : '')
        + (waiting.length && failed.length ? ' · ' : '')
        + (failed.length ? '✗ ' + failed.map(function (e) { return e.name + ' : ' + e.error; }).join(' · ') : ''));
      renderTorrentResults();
      if (data.running) _tsTimer = setTimeout(function () { _tsPoll(id); }, 1000);
    })
    .catch(function () { if (id === _tsId) _tsSetStatus('err', '✗ Serveur injoignable.'); });
}

// ─── FILTRES ET LISTE ──────────────────────────────────────────────
function _tsPlain(text) {
  return text.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
}

function _tsFiltered() {
  var words = _tsPlain(document.getElementById('tsFilter').value).split(/\s+/).filter(Boolean);
  var quality = document.getElementById('tsQuality').value;
  var engine = document.getElementById('tsEngine').value;
  var by = {
    seeds: function (a, b) { return b.seeds - a.seeds || b.size - a.size; },
    big:   function (a, b) { return b.size - a.size; },
    small: function (a, b) { return (a.size < 0) - (b.size < 0) || a.size - b.size; },
    date:  function (a, b) { return b.date - a.date; },
  }[document.getElementById('tsSort').value];
  return _tsData.results.filter(function (r) {
    var name = _tsPlain(r.name);
    return (!quality || r.height === Number(quality))
      && (!engine || r.engine === engine)
      && words.every(function (w) {
        return w[0] === '-' ? w.length === 1 || name.indexOf(w.slice(1)) < 0 : name.indexOf(w) >= 0;
      });
  }).sort(by);
}

function renderTorrentResults() {
  var select = document.getElementById('tsEngine');
  var current = select.value;
  select.innerHTML = '<option value="">Greffon</option>' + _tsData.engines.map(function (e) {
    return '<option value="' + escHtml(e.id) + '">' + escHtml(e.name) + ' (' + e.count + ')</option>';
  }).join('');
  select.value = current || '';

  var names = {};
  _tsData.engines.forEach(function (e) { names[e.id] = e.name; });
  var found = _tsFiltered();
  _tsShown = found.slice(0, _TS_MAX_ROWS);
  document.getElementById('tsCount').textContent = found.length + ' résultat(s)'
    + (found.length !== _tsData.results.length ? ' sur ' + _tsData.results.length : '')
    + (found.length > _TS_MAX_ROWS ? ' — les ' + _TS_MAX_ROWS + ' premiers sont affichés' : '');
  document.getElementById('tsList').innerHTML = _tsShown.map(function (r, i) {
    var level = r.seeds >= 20 ? 'good' : r.seeds >= 5 ? 'fair' : 'poor';
    var details = [r.height ? (r.height === 2160 ? '4K' : r.height + 'p') : '',
      r.size > 0 ? fmtSize(Math.round(r.size / 1048576)) : 'taille inconnue',
      names[r.engine] || r.engine,
      r.date > 0 ? new Date(r.date * 1000).toLocaleDateString('fr-FR') : ''].filter(Boolean).join(' · ');
    return '<div class="ts-row">'
      + '<button class="ts-pick" onclick="pickTorrent(' + i + ')">'
      +   '<span class="ts-seeds ' + level + '" title="Sources : personnes qui ont le fichier complet">▲ ' + (r.seeds < 0 ? '?' : r.seeds) + '</span>'
      +   '<span class="ts-text"><span class="ts-name">' + escHtml(r.name) + '</span>'
      +   '<span class="ts-info">' + escHtml(details) + '</span></span>'
      + '</button>'
      + (r.page ? '<a class="ts-page" href="' + escHtml(r.page) + '" target="_blank" rel="noopener noreferrer" title="Page du torrent">↗</a>' : '')
      + '</div>';
  }).join('') || '<div class="subs-empty-msg">' + (_tsData.running ? 'Recherche…' : 'Aucun résultat.') + '</div>';
}

function pickTorrent(index) {
  var r = _tsShown[index];
  document.getElementById('dlLink').value = r.link;
  document.getElementById('dlName').value = r.guess;
  document.getElementById('dlMode').value = r.height === 2160 ? 'both' : '1080p';
  _dlEngine = r.engine;
  updateDownloadPreview();
  _dlSetStatus('', '');
  document.getElementById('dlLink').parentNode.scrollIntoView({ behavior: 'smooth', block: 'start' });
}
