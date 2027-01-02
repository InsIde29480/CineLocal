// ═══════════════════════════════════════════════════════════════════
// UPLOAD — envoi de vidéos depuis l'appareil, par morceaux. Après une
// coupure, l'envoi reprend là où il s'était arrêté.
// Dépend de : utils.js (fmtSize, fmtDuration) ; downloads.js (formulaire,
// fetchDownloads).
// ═══════════════════════════════════════════════════════════════════

var UP_CHUNK = 8 * 1024 * 1024;
var UP_RETRIES = [1, 2, 4, 8, 15, 30, 60];    // secondes d'attente après une coupure
var _upFiles = [];       // fichiers choisis dans le formulaire
var _ups = {};           // id du job -> { running, rate, error } pour cette page
var _upResumeId = null;  // job pour lequel on redemande le fichier

// ─── FORMULAIRE ────────────────────────────────────────────────────
function pickUploadFiles(list) {
  _upFiles = Array.from(list || []);
  var total = _upFiles.reduce(function (sum, f) { return sum + f.size; }, 0);
  document.getElementById('upChosen').textContent = !_upFiles.length
    ? 'Choisir un fichier, ou le déposer ici'
    : (_upFiles.length === 1 ? _upFiles[0].name : _upFiles.length + ' fichiers')
      + ' — ' + fmtSize(Math.round(total / 1048576));
  document.getElementById('upInput').value = '';   // permet de rechoisir le même fichier
  if (!_upFiles.length) return;
  fetch('/api/downloads/guess?kind=' + _dlKind + '&name=' + encodeURIComponent(_upFiles[0].name))
    .then(function (r) { return r.json(); })
    .then(function (g) {
      document.getElementById('dlName').value = g.name;
      document.getElementById('dlMode').value = g.height >= 2160 ? 'both' : '1080p';
      updateDownloadPreview();
    })
    .catch(function () {});
}

function startUpload(job) {
  _upRun(job.id, job.files.map(function (f) {
    return { index: f.index, size: f.size, received: f.received, file: _upFiles[f.index] };
  }));
  pickUploadFiles([]);
}

// ─── REPRISE ───────────────────────────────────────────────────────
function resumeUpload(id) {
  _upResumeId = id;
  document.getElementById('upResume').click();
}

function onResumeFiles(list) {
  var files = Array.from(list);
  var id = _upResumeId;
  document.getElementById('upResume').value = '';
  fetch('/api/downloads')
    .then(function (r) { return r.json(); })
    .then(function (data) {
      var job = data.jobs.find(function (j) { return j.id === id; });
      if (!job || !job.files) return;
      var todo = job.files.filter(function (f) { return f.received < f.size; }).map(function (f) {
        var file = files.find(function (x) { return x.name === f.name && x.size === f.size; });
        return { index: f.index, size: f.size, received: f.received, file: file, name: f.name };
      });
      var missing = todo.filter(function (f) { return !f.file; });
      if (missing.length) {
        alert('Choisis exactement le même fichier qu’au départ :\n'
          + missing.map(function (f) { return f.name; }).join('\n'));
        return;
      }
      _upRun(id, todo);
      fetchDownloads();
    });
}

// ─── ENVOI ─────────────────────────────────────────────────────────
function _upRun(id, files) {
  if (_ups[id] && _ups[id].running) return;
  var up = _ups[id] = { running: true, rate: 0, error: '' };
  var samples = [];                          // [heure, octets] des 10 dernières secondes
  var failures = 0;

  function stop(error) {
    up.running = false;
    up.error = error || '';
    fetchDownloads();
  }

  function next() {
    var f = files.find(function (x) { return x.received < x.size; });
    if (!f) return stop();
    var offset = f.received;
    fetch('/api/downloads/' + id + '/files/' + f.index + '?offset=' + offset, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: f.file.slice(offset, Math.min(offset + UP_CHUNK, f.size)),
    })
      .then(function (r) {
        if (r.status >= 500) throw new Error('serveur');
        return r.json();
      })
      .then(function (res) {
        if (res.error) return stop(res.error);
        failures = 0;
        f.received = res.received;
        var now = Date.now();
        samples.push([now, Math.max(0, res.received - offset)]);
        while (now - samples[0][0] > 10000) samples.shift();
        var bytes = samples.slice(1).reduce(function (sum, s) { return sum + s[1]; }, 0);
        up.rate = samples.length > 1 ? bytes / ((now - samples[0][0]) / 1000 || 1) : 0;
        next();
      })
      .catch(function () {
        // Coupure réseau ou serveur qui redémarre : on insiste un moment.
        if (failures >= UP_RETRIES.length) return stop('serveur injoignable');
        up.rate = 0;
        samples = [];
        setTimeout(next, UP_RETRIES[failures++] * 1000);
      });
  }
  next();
}

function uploadDetail(j) {
  var up = _ups[j.id] || {};
  var pct = Math.floor((j.progress || 0) * 100) + '% de ' + fmtSize(Math.round(j.size / 1048576));
  if (up.running) {
    var left = j.size * (1 - j.progress);
    return 'Envoi ' + pct + (up.rate
      ? ' · ' + (up.rate / 1e6).toFixed(1) + ' Mo/s · reste ' + (left / up.rate < 60 ? '< 1min' : fmtDuration(left / up.rate))
      : ' · connexion…') + ' · garde cette page ouverte';
  }
  if (up.error)  return 'Envoi arrêté à ' + pct + ' : ' + up.error;
  if (j.active)  return 'Envoi en cours depuis une autre page · ' + pct;
  return 'Envoi interrompu à ' + pct + ' · ▶ pour reprendre avec le même fichier';
}

window.addEventListener('beforeunload', function (e) {
  if (Object.keys(_ups).some(function (id) { return _ups[id].running; })) e.preventDefault();
});
