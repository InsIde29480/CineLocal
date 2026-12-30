// ═══════════════════════════════════════════════════════════════════
// DOWNLOADS — modale « Ajouter » : formulaire (type, nom, lien torrent,
// disque, emplacement) et suivi des téléchargements.
// Dépend de : utils.js (escHtml, fmtSize, fmtDuration) ; catalogue.js
// (loadMovies).
// ═══════════════════════════════════════════════════════════════════

var _dlTimer = null;
var _dlKind = 'movie';
var _dlSubmitting = false;
var _dlDestinations = [];
var _dlStatuses = {};        // id -> dernier état connu (pour détecter la fin)

function openDownloadsModal() {
  document.getElementById('downloads-modal').classList.add('open');
  document.body.style.overflow = 'hidden';
  _dlSetStatus('', '');
  loadDestinations();
  fetchDownloads();
  if (!_dlTimer) _dlTimer = setInterval(fetchDownloads, 1500);
}

function closeDownloadsModal() {
  clearInterval(_dlTimer);
  _dlTimer = null;
  document.getElementById('downloads-modal').classList.remove('open');
  document.body.style.overflow = '';
}

// ─── FORMULAIRE ────────────────────────────────────────────────────
function setDownloadKind(kind) {
  _dlKind = kind;
  document.getElementById('dlKindMovie').classList.toggle('active', kind === 'movie');
  document.getElementById('dlKindSeries').classList.toggle('active', kind === 'series');
  document.getElementById('dlEpisodeRow').style.display = kind === 'series' ? 'flex' : 'none';
  document.getElementById('dlNameLabel').textContent = kind === 'series'
    ? 'Nom de la série' : 'Nom du film — avec l’année pour trouver la bonne affiche';
  document.getElementById('dlName').placeholder = kind === 'series' ? 'Ma série' : 'Mon film (2010)';
  updateDownloadPreview();
}

function loadDestinations() {
  fetch('/api/downloads/destinations')
    .then(function (r) { return r.json(); })
    .then(function (list) {
      _dlDestinations = list;
      var select = document.getElementById('dlRoot');
      var previous = select.value || localStorage.getItem('cinelocal-dl-root');
      select.innerHTML = list.map(function (d) {
        return '<option value="' + escHtml(d.path) + '">'
          + fmtSize(Math.round(d.free / 1048576)) + ' libres — ' + escHtml(d.path) + '</option>';
      }).join('') || '<option value="">Aucun dossier de films accessible</option>';
      if (list.some(function (d) { return d.path === previous; })) select.value = previous;
      onDownloadRootChange();
    })
    .catch(function () { _dlSetStatus('err', '✗ Serveur injoignable.'); });
}

function onDownloadRootChange() {
  var root = document.getElementById('dlRoot').value;
  var dest = _dlDestinations.find(function (d) { return d.path === root; });
  document.getElementById('dlFolders').innerHTML = (dest ? dest.folders : []).map(function (f) {
    return '<option value="' + escHtml(f) + '"></option>';
  }).join('');
  updateDownloadPreview();
}

function updateDownloadPreview() {
  var name = document.getElementById('dlName').value.replace(/[<>:"\/\\|?*]/g, ' ').replace(/\s+/g, ' ').trim();
  var folder = document.getElementById('dlFolder').value.trim().replace(/^[\/\\]+|[\/\\]+$/g, '');
  var parts = [document.getElementById('dlRoot').value];
  if (folder) parts.push(folder);
  parts.push((name || '…') + (_dlKind === 'series' ? ' S01E01' : '') + '.mkv');
  document.getElementById('dlPreview').textContent = '→ ' + parts.join('/');
}

function _dlSetStatus(cls, text) {
  var el = document.getElementById('dlStatus');
  el.className = 'set-status ' + cls;
  el.textContent = text;
}

function submitDownload() {
  var btn = document.getElementById('dlSubmit');
  var value = function (id) { return document.getElementById(id).value.trim(); };
  btn.disabled = _dlSubmitting = true;
  _dlSetStatus('', 'Vérification du lien…');
  fetch('/api/downloads', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      kind: _dlKind, name: value('dlName'), link: value('dlLink'),
      root: document.getElementById('dlRoot').value, folder: value('dlFolder'),
      mode: value('dlMode'),
      season: _dlKind === 'series' ? value('dlSeason') : null,
      episode: _dlKind === 'series' ? value('dlEpisode') : null,
    }),
  })
    .then(function (r) { return r.json(); })
    .then(function (res) {
      btn.disabled = _dlSubmitting = false;
      if (res.error) { _dlSetStatus('err', '✗ ' + res.error); return; }
      localStorage.setItem('cinelocal-dl-root', document.getElementById('dlRoot').value);
      _dlSetStatus('ok', '✓ Téléchargement ajouté.');
      ['dlName', 'dlLink', 'dlEpisode'].forEach(function (id) { document.getElementById(id).value = ''; });
      updateDownloadPreview();
      fetchDownloads();
    })
    .catch(function () {
      btn.disabled = _dlSubmitting = false;
      _dlSetStatus('err', '✗ Serveur injoignable.');
    });
}

// ─── SUIVI ─────────────────────────────────────────────────────────
function fetchDownloads() {
  fetch('/api/downloads')
    .then(function (r) { return r.json(); })
    .then(renderDownloads)
    .catch(function () { _dlSetStatus('err', '✗ Serveur injoignable.'); });
}

function renderDownloads(data) {
  var problem = document.getElementById('dlProblem');
  problem.textContent = data.problem ? '⚠ ' + data.problem : '';
  problem.style.display = data.problem ? 'block' : 'none';
  document.getElementById('dlSubmit').disabled = _dlSubmitting || !!data.problem;

  // Un téléchargement vient de se terminer : le catalogue a changé.
  var finished = data.jobs.some(function (j) {
    return j.status === 'done' && _dlStatuses[j.id] && _dlStatuses[j.id] !== 'done';
  });
  _dlStatuses = {};
  data.jobs.forEach(function (j) { _dlStatuses[j.id] = j.status; });
  if (finished) loadMovies();

  document.getElementById('dlList').innerHTML = data.jobs.length
    ? data.jobs.map(function (j) { return _dlRow(j, !!data.problem); }).join('')
    : '<div class="subs-empty-msg">Aucun téléchargement.</div>';
}

function _dlDetail(j, blocked) {
  if (j.status === 'done')  return '✓ Dans la bibliothèque — ' + j.folder;
  if (j.status === 'error') return j.error;
  if (j.status === 'processing') return 'En attente de conversion…';
  var pct = Math.floor((j.progress || 0) * 100) + '%';
  var eta = j.eta ? ' · reste ' + (j.eta < 60 ? '< 1min' : fmtDuration(j.eta)) : '';
  if (j.status === 'converting') return 'Conversion ' + pct + eta + (j.files_total > 1 ? ' · ' + (j.current || '') : '');
  if (blocked)     return 'En pause';
  if (j.queued)    return 'En file d’attente';
  if (j.status === 'metadata') return 'Recherche du torrent… · ' + (j.peers || 0) + ' pair(s)';
  if (j.checking)  return 'Vérification des données déjà reçues…';
  return 'Téléchargement ' + pct
    + (j.size ? ' de ' + fmtSize(Math.round(j.size / 1048576)) : '')
    + ' · ' + ((j.rate || 0) / 1e6).toFixed(1) + ' Mo/s · ' + (j.peers || 0) + ' pair(s)' + eta;
}

function _dlRow(j, blocked) {
  var active = j.status !== 'done' && j.status !== 'error';
  var count = j.files_total > 1 ? ' <span class="dl-count">' + j.files_done + '/' + j.files_total + ' épisodes</span>' : '';
  return '<div class="dl-row ' + j.status + '">'
    + '<div class="dl-head">'
    +   '<span class="dl-name">' + (j.kind === 'series' ? '📺 ' : '🎬 ') + escHtml(j.name) + count + '</span>'
    +   (j.status === 'error' ? '<button class="dl-btn" title="Réessayer" onclick="retryDownload(\'' + j.id + '\')">↻</button>' : '')
    +   '<button class="dl-btn" title="' + (j.status === 'done' ? 'Retirer de la liste' : 'Annuler et supprimer') + '"'
    +   ' onclick="removeDownload(\'' + j.id + '\')">✕</button>'
    + '</div>'
    + (active ? '<div class="subs-progress-bar"><div class="subs-progress-fill" style="width:' + ((j.progress || 0) * 100) + '%"></div></div>' : '')
    + '<div class="dl-detail">' + escHtml(_dlDetail(j, blocked)) + '</div>'
    + (j.note ? '<div class="dl-detail">ℹ ' + escHtml(j.note) + '</div>' : '')
    + '</div>';
}

function retryDownload(id) {
  fetch('/api/downloads/' + id + '/retry', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
  }).then(fetchDownloads);
}

function removeDownload(id) {
  if (_dlStatuses[id] !== 'done' && !confirm('Annuler ce téléchargement et supprimer les données déjà reçues ?')) return;
  fetch('/api/downloads/' + id, { method: 'DELETE' }).then(fetchDownloads);
}
