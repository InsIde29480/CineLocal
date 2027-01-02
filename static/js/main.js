// ═══════════════════════════════════════════════════════════════════
// MAIN — écouteurs globaux et initialisation.
// Chargé en DERNIER : toutes les fonctions des autres fichiers doivent
// être disponibles.
// ═══════════════════════════════════════════════════════════════════

document.getElementById('search').addEventListener('input', applyFilters);

// Clic sur le fond assombri d'une modale = fermeture
document.getElementById('player-modal').addEventListener('click', function (e) {
  if (e.target === document.getElementById('player-modal')) closePlayer();
});
document.getElementById('series-modal').addEventListener('click', function (e) {
  if (e.target === document.getElementById('series-modal')) closeSeriesModal();
});
document.getElementById('cast-options-modal').addEventListener('click', function (e) {
  if (e.target === document.getElementById('cast-options-modal')) closeCastOptions();
});
document.getElementById('subs-modal').addEventListener('click', function (e) {
  if (e.target === document.getElementById('subs-modal')) closeSubsModal();
});
document.getElementById('settings-modal').addEventListener('click', function (e) {
  if (e.target === document.getElementById('settings-modal')) closeSettingsModal();
});
document.getElementById('subsync-modal').addEventListener('click', function (e) {
  if (e.target === document.getElementById('subsync-modal')) closeSubSyncModal();
});
document.getElementById('downloads-modal').addEventListener('click', function (e) {
  if (e.target === document.getElementById('downloads-modal')) closeDownloadsModal();
});
document.getElementById('manage-modal').addEventListener('click', function (e) {
  if (e.target === document.getElementById('manage-modal')) closeManage();
});

// Fichier vidéo déposé sur la zone d'envoi
['dragover', 'drop'].forEach(function (type) {
  document.getElementById('upDrop').addEventListener(type, function (e) {
    e.preventDefault();
    if (type === 'drop') pickUploadFiles(e.dataTransfer.files);
  });
});

document.addEventListener('keydown', function (e) {
  if (e.key === 'Escape' && document.getElementById('manage-modal').classList.contains('open')) { closeManage(); return; }
  if (e.key === 'Escape') { closePlayer(); closeSeriesModal(); closeCastOptions(); closeMovieModal(); closeSubsModal(); closeSettingsModal(); closeSubSyncModal(); closeDownloadsModal(); }
});

// Démarrage : applique le mode mémorisé puis charge le catalogue.
setMode(currentMode);
loadMovies();
