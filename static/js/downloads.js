// ═══════════════════════════════════════════════════════════════════
// DOWNLOADS — modale « Ajouter » : formulaire (type, nom, torrent ou
// fichier de l'appareil, disque, emplacement) et suivi des ajouts.
// Dépend de : utils.js (escHtml, fmtSize, fmtDuration) ; catalogue.js
// (loadMovies) ; torrent-search.js (la recherche, au-dessus du formulaire) ;
// upload.js (envoi de fichiers).
// ═══════════════════════════════════════════════════════════════════

var _dlTimer = null;
var _dlKind = 'movie';
var _dlSource = 'torrent';    // ou 'upload' : fichier envoyé depuis l'appareil
var _dlSubmitting = false;
var _dlDestinations = [];
var _dlPlaced = null;        // fichiers déjà rangés (pour rafraîchir le catalogue)
var _dlStatuses = {};        // id -> dernier état connu
var _dlEngine = '';          // greffon d'où vient le lien, '' s'il est collé à la main

function openDownloadsModal() {
  document.getElementById('downloads-modal').classList.add('open');
  document.body.style.overflow = 'hidden';
  _dlSetStatus('', '');
  loadDestinations();
  loadSearchPlugins();
  fetchDownloads();
  if (!_dlTimer) _dlTimer = setInterval(fetchDownloads, 1500);
}

function closeDownloadsModal() {
  clearInterval(_dlTimer);
  _dlTimer = null;
  stopTorrentSearch();
  document.getElementById('downloads-modal').classList.remove('open');
  document.body.style.overflow = '';
}

// ─── FORMULAIRE ────────────────────────────────────────────────────
function setDownloadSource(source) {
  _dlSource = source;
  var upload = source === 'upload';
  document.getElementById('dlFromTorrent').classList.toggle('active', !upload);
  document.getElementById('dlFromUpload').classList.toggle('active', upload);
  document.getElementById('dlTorrent').style.display = upload ? 'none' : '';
  document.getElementById('dlUpload').style.display = upload ? '' : 'none';
  document.getElementById('dlSubmitLabel').textContent = upload ? '📤 Envoyer' : '⬇ Télécharger';
  fetchDownloads();
}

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
      ['', '4k'].forEach(function (version) {
        var select = document.getElementById('dlRoot' + version);
        var previous = select.value || localStorage.getItem('cinelocal-dl-root' + version);
        select.innerHTML = list.map(function (d) {
          return '<option value="' + escHtml(d.path) + '">'
            + fmtSize(Math.round(d.free / 1048576)) + ' libres — ' + escHtml(d.path) + '</option>';
        }).join('') || '<option value="">Aucun dossier de films accessible</option>';
        if (list.some(function (d) { return d.path === previous; })) select.value = previous;
      });
      onDownloadRootChange();
    })
    .catch(function () { _dlSetStatus('err', '✗ Serveur injoignable.'); });
}

function onDownloadRootChange() {
  ['', '4k'].forEach(function (version) {
    var root = document.getElementById('dlRoot' + version).value;
    var dest = _dlDestinations.find(function (d) { return d.path === root; });
    document.getElementById('dlFolders' + version).innerHTML = (dest ? dest.folders : []).map(function (f) {
      return '<option value="' + escHtml(f) + '"></option>';
    }).join('');
  });
  updateDownloadPreview();
}

function updateDownloadPreview() {
  var mode = document.getElementById('dlMode').value;
  var both = mode === 'both';
  document.getElementById('dlDest4k').style.display = both ? 'block' : 'none';
  document.querySelectorAll('.dl-hd').forEach(function (el) { el.style.display = both ? '' : 'none'; });

  var name = document.getElementById('dlName').value.replace(/[<>:"\/\\|?*]/g, ' ').replace(/\s+/g, ' ').trim() || '…';
  if (_dlKind === 'series') name += ' S01E01';
  var path = function (version, file) {
    var folder = document.getElementById('dlFolder' + version).value.trim().replace(/^[\/\\]+|[\/\\]+$/g, '');
    return '→ ' + [document.getElementById('dlRoot' + version).value, folder, file + '.mkv'].filter(Boolean).join('/');
  };
  var lines = [path('', mode === '4k' ? name + ' 4K' : name)];
  if (both) lines.unshift(path('4k', name + ' 4K'));
  document.getElementById('dlPreview').textContent = lines.join('\n');
}

function _dlSetStatus(cls, text) {
  var el = document.getElementById('dlStatus');
  el.className = 'set-status ' + cls;
  el.textContent = text;
}

function submitDownload() {
  var btn = document.getElementById('dlSubmit');
  var value = function (id) { return document.getElementById(id).value.trim(); };
  var upload = _dlSource === 'upload';
  btn.disabled = _dlSubmitting = true;
  _dlSetStatus('', upload ? 'Préparation…' : 'Vérification du lien…');
  fetch('/api/downloads', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      kind: _dlKind, name: value('dlName'), link: value('dlLink'), engine: _dlEngine,
      files: upload ? _upFiles.map(function (f) { return { name: f.name, size: f.size }; }) : undefined,
      root: document.getElementById('dlRoot').value, folder: value('dlFolder'),
      root_4k: document.getElementById('dlRoot4k').value, folder_4k: value('dlFolder4k'),
      mode: value('dlMode'),
      season: _dlKind === 'series' ? value('dlSeason') : null,
      episode: _dlKind === 'series' ? value('dlEpisode') : null,
    }),
  })
    .then(function (r) { return r.json(); })
    .then(function (res) {
      btn.disabled = _dlSubmitting = false;
      if (res.error) { _dlSetStatus('err', '✗ ' + res.error); return; }
      ['', '4k'].forEach(function (version) {
        localStorage.setItem('cinelocal-dl-root' + version, document.getElementById('dlRoot' + version).value);
      });
      _dlEngine = '';
      if (upload) startUpload(res);
      _dlSetStatus('ok', upload ? '✓ Envoi commencé : garde cette page ouverte.' : '✓ Téléchargement ajouté.');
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
  var blocked = data.problem && _dlSource === 'torrent';      // un envoi n'utilise pas le VPN
  problem.textContent = data.problem ? '⚠ ' + data.problem : '';
  problem.style.display = blocked ? 'block' : 'none';
  document.getElementById('dlSubmit').disabled = _dlSubmitting || !!blocked;

  // Un fichier vient d'être rangé : le catalogue a changé.
  var placed = JSON.stringify(data.jobs.map(function (j) { return [j.id, j.status === 'done', j.placed]; })
    .filter(function (p) { return p[1] || p[2]; }));
  if (_dlPlaced !== null && placed !== _dlPlaced) loadMovies();
  _dlPlaced = placed;
  _dlStatuses = {};
  data.jobs.forEach(function (j) { _dlStatuses[j.id] = j.status; });

  document.getElementById('dlList').innerHTML = data.jobs.length
    ? data.jobs.map(function (j) { return _dlRow(j, !!data.problem); }).join('')
    : '<div class="subs-empty-msg">Aucun ajout.</div>';
}

function _dlDetail(j, blocked) {
  if (j.status === 'done')  return '✓ Dans la bibliothèque — ' + j.folders.join(' + ');
  if (j.status === 'error') return j.error;
  if (j.status === 'uploading') return uploadDetail(j);
  if (j.status === 'processing') return 'En attente de conversion…';
  var pct = Math.floor((j.progress || 0) * 100) + '%';
  var eta = j.eta ? ' · reste ' + (j.eta < 60 ? '< 1min' : fmtDuration(j.eta)) : '';
  if (j.status === 'converting') return 'Conversion ' + pct + eta + (j.files_total > 1 ? ' · ' + (j.current || '') : '')
    + (j.files_total === 1 && j.placed ? ' · version 4K déjà disponible' : '');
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
  var paused = j.status === 'uploading' && !j.active && !(_ups[j.id] && _ups[j.id].running);
  return '<div class="dl-row ' + j.status + '">'
    + '<div class="dl-head">'
    +   '<span class="dl-name">' + (j.kind === 'series' ? '📺 ' : '🎬 ') + escHtml(j.name) + count + '</span>'
    +   (j.status === 'error' ? '<button class="dl-btn" title="Réessayer" onclick="retryDownload(\'' + j.id + '\')">↻</button>' : '')
    +   (paused ? '<button class="dl-btn" title="Reprendre l’envoi" onclick="resumeUpload(\'' + j.id + '\')">▶</button>' : '')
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
  if (_dlStatuses[id] !== 'done' && !confirm('Annuler cet ajout et supprimer les données déjà reçues ?')) return;
  fetch('/api/downloads/' + id, { method: 'DELETE' }).then(fetchDownloads);
}
