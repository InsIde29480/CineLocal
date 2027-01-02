// ═══════════════════════════════════════════════════════════════════
// MANAGE — fenêtre « Gérer » d'un film, d'un épisode ou d'une saison :
// suppression de vidéos, ajout et suppression de sous-titres .srt.
// Dépend de : utils.js ; details.js (fiches) ; catalogue.js (loadMovies).
// ═══════════════════════════════════════════════════════════════════

// { title, id } pour un film/épisode, { title, series, season } pour une saison
var _mgTarget = null;
var _mgVersions = [];

function manageMovie() {
  _openManage({ title: currentFiche.title, id: currentFiche.id });
}

function manageEpisode(id) {
  var ep = currentSeries.episodes.find(function (e) { return e.id === id; });
  _openManage({ title: currentSeries.title + ' ' + _epCode(ep), id: id });
}

function manageSeason() {
  _openManage({ title: currentSeries.title + ' — saison ' + currentSeason, series: currentSeries, season: currentSeason });
}

function _openManage(target) {
  _mgTarget = target;
  document.getElementById('mgTitle').textContent = target.title;
  document.getElementById('mgSubsHint').textContent = target.series
    ? 'Choisis tous les fichiers de la saison : chacun est associé à son épisode grâce au numéro dans son nom (S01E02 ou 1x02).'
    : 'Fichiers .srt ou .vtt. Le sous-titre est partagé entre les versions du film.';
  _mgStatus('', '');
  document.getElementById('mgFiles').innerHTML = '';
  document.getElementById('manage-modal').classList.add('open');
  _mgLoad();
}

function closeManage() {
  document.getElementById('manage-modal').classList.remove('open');
}

function _mgStatus(cls, text) {
  var el = document.getElementById('mgStatus');
  el.className = 'set-status ' + cls;
  el.textContent = text;
}

function _epCode(ep) {
  var two = function (n) { return String(n).padStart(2, '0'); };
  return 'S' + two(ep.season) + 'E' + two(ep.episode);
}

function _epIds(episodes) {
  return [].concat.apply([], episodes.map(_episodeIds));
}

// ─── AFFICHAGE ─────────────────────────────────────────────────────
function _mgLoad() {
  if (_mgTarget.series) { _mgRenderSeason(); return; }
  var target = _mgTarget;
  fetch('/api/files/' + target.id)
    .then(function (r) { return r.json(); })
    .then(function (data) {
      if (target !== _mgTarget) return;
      if (data.error) { _mgStatus('err', '✗ ' + data.error); return; }
      _mgVersions = data.versions;
      document.getElementById('mgFiles').innerHTML = _mgVersions.map(_mgVersion).join('');
    })
    .catch(function () { _mgStatus('err', '✗ Serveur injoignable.'); });
}

function _mgVersion(v, n) {
  var subs = v.external.map(function (s, i) {
    return '<div class="mg-sub"><span>💬 ' + escHtml(s.label) + ' <small>' + escHtml(s.name) + '</small></span>'
      + '<button class="dl-btn" title="Supprimer ce sous-titre" onclick="deleteSubtitle(' + n + ',' + i + ')">✕</button></div>';
  }).join('');
  if (v.embedded.length) {
    subs += '<div class="mg-sub"><span>💬 ' + escHtml(v.embedded.join(', '))
      + ' <small>dans la vidéo, non supprimable</small></span></div>';
  }
  return '<div class="dl-row">'
    + '<div class="dl-head"><span class="dl-name">🎞️ ' + escHtml(v.label) + ' <span class="dl-count">' + fmtSize(v.size_mb) + '</span></span>'
    + '<button class="mg-del" onclick="deleteVersion(' + n + ')">🗑 Supprimer</button></div>'
    + '<div class="dl-detail">' + escHtml(v.folder + '/' + v.filename) + '</div>'
    + subs + '</div>';
}

function _mgRenderSeason() {
  var all = _mgTarget.series.episodes;
  var season = all.filter(function (e) { return e.season === _mgTarget.season; });
  var row = function (label, list, action) {
    var mb = list.reduce(function (sum, e) {
      return sum + (e.qualities || [e]).reduce(function (s, q) { return s + q.size_mb; }, 0);
    }, 0);
    return '<div class="dl-row"><div class="dl-head"><span class="dl-name">' + label
      + ' <span class="dl-count">' + list.length + ' épisode(s) · ' + fmtSize(mb) + '</span></span>'
      + '<button class="mg-del" onclick="' + action + '">🗑 Supprimer</button></div></div>';
  };
  document.getElementById('mgFiles').innerHTML =
    row('Saison ' + _mgTarget.season, season, 'deleteEpisodes(false)')
    + (season.length < all.length ? row('Toute la série', all, 'deleteEpisodes(true)') : '');
}

// ─── SUPPRESSION ───────────────────────────────────────────────────
function deleteVersion(n) {
  var v = _mgVersions[n];
  var rest = _mgVersions.length > 1 ? '\n\nL’autre version est conservée.' : '';
  _mgDelete([v.id], 'Supprimer définitivement ce fichier ?\n\n' + v.filename + ' (' + fmtSize(v.size_mb) + ')' + rest);
}

function deleteEpisodes(whole) {
  var list = _mgTarget.series.episodes.filter(function (e) { return whole || e.season === _mgTarget.season; });
  _mgDelete(_epIds(list), 'Supprimer définitivement ' + list.length + ' épisode(s) de « ' + _mgTarget.series.title + ' »'
    + (whole ? ', toutes saisons comprises' : ', saison ' + _mgTarget.season) + ' ?');
}

function _mgDelete(ids, question) {
  if (!confirm(question)) return;
  _mgStatus('', 'Suppression…');
  fetch('/api/files/delete', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids: ids }),
  })
    .then(function (r) { return r.json(); })
    .then(function (res) {
      var errors = res.error ? [res.error] : res.errors;
      // Les ids et le regroupement ont changé : on repart du catalogue.
      if (res.deleted) { closeMovieModal(); closeSeriesModal(); loadMovies(); }
      if (errors.length) { _mgStatus('err', '✗ ' + errors.join(' ; ')); if (!res.deleted) _mgLoad(); }
      else closeManage();
    })
    .catch(function () { _mgStatus('err', '✗ Serveur injoignable.'); });
}

function deleteSubtitle(n, i) {
  var v = _mgVersions[n], name = v.external[i].name;
  if (!confirm('Supprimer définitivement ce sous-titre ?\n\n' + name)) return;
  fetch('/api/files/' + v.id + '/subtitles?name=' + encodeURIComponent(name), { method: 'DELETE' })
    .then(function (r) { return r.json(); })
    .then(function (res) {
      _mgStatus(res.error ? 'err' : 'ok', res.error ? '✗ ' + res.error : '✓ Sous-titre supprimé.');
      _mgSubsChanged();
    })
    .catch(function () { _mgStatus('err', '✗ Serveur injoignable.'); });
}

// ─── AJOUT DE SOUS-TITRES ──────────────────────────────────────────
function _subEpisode(name) {
  var m = name.match(/S(\d{1,2})[\s._-]*E(\d{1,3})/i) || name.match(/(?:^|\D)(\d{1,2})x(\d{2,3})(?!\d)/i);
  return m && _mgTarget.series.episodes.find(function (e) { return e.season === +m[1] && e.episode === +m[2]; });
}

function addSubtitles(list) {
  var files = Array.from(list);
  document.getElementById('mgSubInput').value = '';
  var chosen = document.getElementById('mgLang').value;
  var added = 0, errors = [];
  var target = _mgTarget, versions = _mgVersions;

  (function next() {
    var file = files.shift();
    if (!file) {
      _mgStatus(errors.length ? 'err' : 'ok', (added ? '✓ ' + added + ' sous-titre(s) ajouté(s). ' : '')
        + (errors.length ? '✗ ' + errors.join(' ; ') : ''));
      _mgSubsChanged();
      return;
    }
    var ep = target.series ? _subEpisode(file.name) : null;
    if (target.series && !ep) { errors.push(file.name + ' : épisode non reconnu'); next(); return; }
    _mgStatus('', 'Ajout de ' + file.name + '…');
    var tag = file.name.match(/[._-](fr|fre|fra|vf|en|eng)\.(?:srt|vtt)$/i);
    var lang = chosen !== 'auto' ? chosen : !tag || /^(f|v)/i.test(tag[1]) ? 'fr' : 'en';
    fetch('/api/files/' + (ep ? ep.id : versions[0].id) + '/subtitles?lang=' + lang
      + '&name=' + encodeURIComponent(file.name), { method: 'PUT', body: file })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (res.error) errors.push(file.name + ' : ' + res.error); else added++;
        next();
      })
      .catch(function () { errors.push(file.name + ' : envoi impossible'); next(); });
  })();
}

function _mgSubsChanged() {
  _mgLoad();
  if (document.getElementById('movie-modal').classList.contains('open')) loadFicheSubs(_ficheSelectedQ().id);
}
