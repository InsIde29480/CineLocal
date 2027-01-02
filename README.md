# CineLocal — Interface de films locale

Serveur personnel de films et séries en local, façon Netflix, avec posters
automatiques, détection des séries, sélection des pistes audio / sous-titres,
et Deux modes de lecture : navigateur, Chromecast.

---

## Fonctionnalités

- **Interface web** type Netflix (catalogue, recherche, fiche série/épisodes)
- **Affiches et synopsis** récupérés automatiquement via TMDB
- **Détection automatique** des films, séries, saisons et épisodes
- **Deux modes de lecture** au choix :
  -  **PC** — lecture dans le navigateur (lecteur HTML5)
  -  **Chromecast** — diffusion sur la TV via un Chromecast
- **Sélection de la piste audio** et des **sous-titres** avant lecture
- **Choix de la version** (4K / 1080p / HD) à la lecture — pour les **films**
  comme pour les **épisodes de séries** (fichiers regroupés par qualité)
- **Extraction automatique** des sous-titres internes (SRT/ASS) en VTT, et
  détection des sous-titres externes (`.srt` / `.vtt`) à côté du fichier
- **Extraction en masse** de tous les sous-titres avec **fenêtre de progression**
  (fichier en cours, total, échecs détaillés, films sans sous-titre)
- **Téléchargement automatique** des sous-titres **français** manquants via
  **OpenSubtitles** (appariement par empreinte du fichier ou identifiant TMDB)
- **Téléchargement individuel** de chaque sous-titre depuis la fiche film
  (converti en `.srt`, nommé `<vidéo>.<langue>.srt`) ; s'il manque le français,
  bouton **Chercher sur OpenSubtitles** pour ce film seul
- **Sous-titres partagés** entre les versions d'un même film/épisode (HD ↔ 4K)
- **Resynchronisation des sous-titres** décalés directement depuis l'interface
  (décalage ± en secondes, films et épisodes)
- **Analyse automatique périodique** : détecte les nouveaux films, extrait les
  sous-titres et télécharge le français manquant, à intervalle réglable
- **Ajout de films et séries depuis le site** : torrent (à travers le VPN) ou
  fichier envoyé depuis ton appareil ; choisis le nom, le disque et le dossier,
  le serveur convertit si besoin, renomme et range
- **Gestion des fichiers** : suppression de films, d'épisodes ou de saisons,
  ajout et suppression de sous-titres `.srt`, sans WinSCP
- **Onglet Paramètres** : toute la configuration (clés API, dossiers, langues,
  analyse auto) se règle **depuis le site**, sans éditer les fichiers
- **Plusieurs dossiers de films** (multi-disques) scannés ensemble
- **Durée des films**, **badge 4K** et **tri alphabétique** du catalogue
- **Mise en cache** des posters et des pistes pour un affichage rapide

---

## Modes de lecture en détail

| Mode | Qui décode la vidéo | Idéal pour |
|------|---------------------|------------|
|  **PC** (navigateur) | L'ordinateur client | Tout format, le PC fait le travail |
|  **Chromecast** | Le Chromecast (le serveur transcode si besoin) | H.264 1080p |

Le mode se choisit dans la barre de navigation et est mémorisé.

---

## Prérequis

```bash
# Python 3.10+
python3 --version

# ffmpeg + ffprobe (extraction pistes, transcodage Cast)
sudo apt install ffmpeg            # Debian / Ubuntu / Raspberry Pi OS
```

Dépendances Python — deux possibilités :

```bash
# Option A (recommandée sur Raspberry Pi OS) : paquets Debian
sudo apt install python3-flask python3-requests python3-waitress

# Option B : environnement virtuel
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

> Sur Raspberry Pi OS / Debian 12+, un `pip install` direct échoue avec
> `error: externally-managed-environment` (PEP 668) : le Python système est
> géré par apt. Utilise l'une des deux options ci-dessus — n'utilise pas
> `--break-system-packages`.
>
> Le bouton **＋ Ajouter** demande en plus **libtorrent 2.1.2 ou plus récent** ;
> la version d'apt est trop ancienne : voir
> [Installer le moteur torrent](#installer-le-moteur-torrent-à-faire-une-fois).
>
> Avec l'option B, lance le serveur avec `.venv/bin/python server.py` (et
> pointe `ExecStart` du service systemd vers ce même python).

---

## Installation

### 1. Récupérer le projet

```bash
git clone https://github.com/InsIde29480/cinelocal.git
cd cinelocal
```

### 2. Configurer

Toute la configuration se fait **depuis l'onglet Paramètres du site** une
fois le serveur lancé (voir [Configuration](#configuration)). En particulier,
renseigne **ta propre clé TMDB** (gratuite sur
<https://www.themoviedb.org/settings/api>) — soit dans les Paramètres du site,
soit via la variable d'environnement `TMDB_API_KEY`. Les valeurs par défaut
(chemins, port…) sont dans `cinelocal/config.py`.

### 3. Lancer

```bash
python server.py
```

Interface disponible sur → **http://localhost:8765**
Depuis un autre appareil du réseau → **http://&lt;ip-du-serveur&gt;:8765**

---

## Structure du projet

```
cinelocal/
├── server.py                # Point d'entrée : logs + création de l'app + waitress
├── requirements.txt         # Dépendances Python (flask, requests, waitress)
├── cinelocal/               # Package Python (logique du serveur)
│   ├── config.py            #   valeurs par défaut (chemins, codecs, timeouts)
│   ├── settings.py          #   paramètres persistés (onglet ⚙ Paramètres)
│   ├── state.py             #   état partagé (chemins configurés)
│   ├── parsing.py           #   analyse des noms de fichiers + ids stables
│   ├── library.py           #   scan de la bibliothèque (films/séries/qualités)
│   ├── scanner.py           #   extraction en masse + analyse auto périodique
│   ├── downloads.py         #   ajouts : torrent ou envoi → conversion → rangement
│   ├── manage.py            #   suppression de vidéos, ajout/retrait de sous-titres
│   ├── search.py            #   recherche de torrents (greffons qBittorrent)
│   ├── media/               #   ffprobe.py, subtitles.py, streaming.py, convert.py
│   ├── providers/           #   tmdb.py, opensubtitles.py, torrent.py
│   └── routes/              #   routes HTTP (blueprints Flask)
├── static/                  # Interface web
│   ├── index.html           #   structure de la page
│   ├── css/                 #   styles par fonctionnalité (base, nav, catalogue,
│   │                        #   player, modals, responsive)
│   └── js/                  #   logique front par fonctionnalité (utils, catalogue,
│                            #   cast, options, player, details, subtitles, settings,
│                            #   downloads, torrent-search, upload, manage, main)
├── tools/                   # Outils de conversion (hors serveur)
│   ├── convert_gui.ps1      #   IHM de conversion (Windows) — GPU/CPU, qualité, résolution
│   ├── convert.ps1          #   conversion en ligne de commande (Windows)
│   ├── convert.sh           #   conversion en ligne de commande (Linux)
│   ├── check.ps1            #   vérification du format (Windows)
│   ├── check.sh             #   vérification du format (Linux)
│   └── diag_torrent.py      #   diagnostic VPN / torrent (Linux)
└── deploy/
    ├── cinelocal.service    # Unité systemd (lancement au démarrage)
    └── vpn-route.sh         # Routage du VPN réservé aux torrents (OpenVPN)
```

> Fichiers générés au premier lancement (à côté du dossier de films ou dans le
> répertoire configuré) : `.tracks_cache/` (sous-titres VTT + métadonnées),
> `.tmdb_cache.json` (posters/synopsis), `.cinelocal_settings.json` (paramètres
> réglés depuis l'interface), `.cinelocal_downloads.json` (liste des
> téléchargements) et, dans chaque dossier de films, `.cinelocal_downloads/`
> (fichiers en cours, supprimés une fois le film rangé).

---

## Convention de nommage des fichiers

Les sous-titres externes sont détectés s'ils portent le **même nom** que la vidéo :
`Film.srt`, `Film.fr.srt`, `Film.en.srt`, etc.

---

## Configuration

La plupart des réglages se font **directement depuis l'onglet ⚙ Paramètres du
site** (voir [Paramètres](#paramètres-interface-web)) et sont enregistrés dans
`.cinelocal_settings.json` — aucun fichier à éditer. Les valeurs de
`cinelocal/config.py` servent alors de **valeurs par défaut**.

| Réglage (Paramètres / `config.py`) | Défaut          | Description                          |
|------------------------------------|-----------------|--------------------------------------|
| Dossiers des films                 | *(à définir)*   | Un ou **plusieurs** dossiers, même structure `Films/…` |
| Dossier des sous-titres (cache)    | `.tracks_cache` | Où sont stockés les VTT + métadonnées |
| Clé API TMDB                       | *(à remplir)*   | Posters / synopsis (ou variable d'environnement `TMDB_API_KEY`) |
| OpenSubtitles (clé, identifiant, mot de passe, langues) | *(vide)* | Téléchargement des sous-titres manquants |
| Analyse automatique (activée + intervalle) | `oui`, `60 min` | Détection/extraction/téléchargement périodiques |
| `PORT`                             | `8765`          | Port du serveur (`config.py`)        |
| `HOST`                             | `0.0.0.0`       | `0.0.0.0` = accessible sur le réseau |
| `SUBS_ACCEPT_ALL_LANGS`            | `True`          | Extrait toutes les langues de sous-titres (`config.py`) |

> Par défaut, **toutes** les langues de sous-titres texte sont extraites (on
> choisit ensuite dans l'interface). Mettre `SUBS_ACCEPT_ALL_LANGS = False` dans
> `cinelocal/config.py` pour se limiter à la liste `SUBS_LANG_OK` (fr / en).
>
> Les identifiants sont stockés localement dans `.cinelocal_settings.json` ; le
> mot de passe OpenSubtitles n'est jamais renvoyé au navigateur.

---

## Paramètres (interface web)

Le bouton **Paramètres** (barre de navigation) ouvre une fenêtre pour tout
configurer sans toucher aux fichiers :

- **Chemins** — un ou plusieurs **dossiers de films** (un par ligne, plusieurs
  disques possibles) et le **dossier de cache** des sous-titres. Un changement
  relance automatiquement l'analyse de la bibliothèque.
- **TMDB** — clé API pour les affiches et synopsis.
- **OpenSubtitles** — clé API, identifiant, mot de passe et ordre des langues
  (`fr, en`) pour le téléchargement des sous-titres.
- **Analyse automatique** — activer/désactiver et régler l'intervalle (min. 5 min).
- **Téléchargements** — interface réseau du VPN et encodeur de conversion (voir
  [Ajouter un film ou une série](#ajouter-un-film-ou-une-série)).
- **Outils** — accès à la **resynchronisation des sous-titres** (voir ci-dessous).

Tout est enregistré côté serveur et rechargé au démarrage.

---

## Ajouter un film ou une série

Le bouton **＋ Ajouter** remplace le circuit « PC → conversion → WinSCP » :

1. choisis **Film** ou **Série**, puis la source :
   - **Torrent** : **recherche** (voir plus bas) ou colle un **lien** (`magnet:`
     ou adresse d'un `.torrent`) ;
   - **Depuis cet appareil** : choisis le fichier, ou dépose-le dans la zone
     (plusieurs épisodes à la fois pour une série). Le VPN n'est pas utilisé ;
2. donne le **nom final** — pour un film, avec l'année : `Mon film (2010)` ;
3. choisis la **version à garder** : 1080p, 4K, ou les deux ;
4. choisis le **disque** (un des dossiers de films des Paramètres) et
   l'**emplacement** (dossier existant, ou nouveau : `Séries/Ma série`). Avec
   « 4K + 1080p », chaque version a son disque et son emplacement.

Le serveur télécharge, convertit si nécessaire, renomme puis range le fichier ;
il apparaît alors dans le catalogue. La page peut être fermée entre-temps, et un
redémarrage du service reprend le travail en cours.

- **Séries** : les épisodes sont nommés `Nom S01E02.mkv` d'après les numéros lus
  dans le torrent (saison entière acceptée). Ceux déjà présents sont ignorés.
- **Films** : seule la plus grosse vidéo du torrent est gardée.
- **4K + 1080p** : la 4K est le fichier d'origine, sans conversion, nommé
  `Mon film (2010) 4K` ; elle est disponible tout de suite. La 1080p est créée
  ensuite (de nombreuses heures sur un Raspberry Pi) sous le nom
  `Mon film (2010)`. Le catalogue montre un seul film avec les deux qualités. Si
  le torrent n'est pas en 4K, seule la 1080p est gardée.
- **Conversion** : mêmes règles que `convert_gui.ps1` (H.264, AAC stéréo). Un
  fichier déjà conforme n'est pas ré-encodé, et la vidéo est copiée telle quelle
  si seul l'audio pose problème. Le HDR est converti en SDR.
- **Plusieurs à la fois** : tous les téléchargements avancent en même temps, sans
  limite ; les conversions se font une par une.
- Un fichier existant n'est **jamais écrasé**. Après une conversion réussie, le
  fichier téléchargé d'origine est supprimé ; le torrent n'est plus partagé.

- **Envoi depuis un appareil** : garde la page ouverte jusqu'à la fin de l'envoi.
  Après une coupure, rouvre **＋ Ajouter**, clique sur ▶ et rechoisis le même
  fichier : l'envoi reprend où il en était.

### Recherche intégrée (greffons de qBittorrent)

CineLocal ne fournit aucun moteur de recherche : il utilise les **greffons de ton
qBittorrent**, y compris Jackett. Sur le PC, ouvre ce dossier :

```
%LOCALAPPDATA%\qBittorrent\nova3\engines
```

et copie ses fichiers `.py` (et `jackett.json`) sur le serveur, dans un dossier
`greffons` à côté de `server.py`. La recherche s'active sans redémarrage. Si un
site ne répond plus, remplace son greffon par une version à jour.

- Les résultats sont triés par **sources** (▲) : le nombre de personnes qui ont le
  fichier complet. Plus il y en a, plus le téléchargement a de chances d'être
  rapide ; à 0, il a peu de chances d'aboutir.
- **Filtres** : qualité, greffon, tri et mots. `multi -cam` garde les noms qui
  contiennent « multi » et retire ceux qui contiennent « cam ».
- **Jackett** : l'adresse et la clé API sont dans `jackett.json`. `127.0.0.1` y
  désigne le serveur ; si Jackett tourne sur ton PC, mets l'adresse du PC (et
  autorise l'accès externe dans Jackett).
- La recherche passe par l'interface du VPN, comme les téléchargements. Seules les
  adresses du réseau local (Jackett) sont jointes directement.

> Un greffon est un programme qui s'exécute sur ton serveur : n'installe que ceux
> dont tu connais la provenance. Ne télécharge que ce que tu as le droit de
> télécharger.

### Gérer les fichiers et les sous-titres

Le bouton **🗂 Gérer** est sur la fiche de chaque film, à côté de chaque épisode
et sous la liste des épisodes (pour toute la saison). Il permet de :

- **supprimer** une version (4K ou 1080p), un épisode, une saison ou une série.
  C'est **définitif**, il n'y a pas de corbeille. Les sous-titres externes sont
  supprimés avec la vidéo, sauf s'il reste une autre version : elle en hérite ;
- **ajouter des sous-titres** `.srt` ou `.vtt`, quel que soit leur nom : ils sont
  renommés d'après la vidéo et jamais écrasés. Pour une saison, choisis tous les
  fichiers d'un coup : ils sont associés par numéro d'épisode ;
- **supprimer un sous-titre** externe. L'analyse automatique n'en cherchera plus
  pour ce film ; le bouton 🔎 de la fiche reste disponible.

> Le site n'a pas de mot de passe : toute personne qui y accède peut aussi
> supprimer des fichiers. Ne l'expose pas sur Internet.

### Installer le moteur torrent (à faire une fois)

Avec un service systemd installé comme indiqué plus bas, crée un environnement
Python qui reprend les paquets apt et y ajoute libtorrent :

```bash
sudo apt install python3-venv
```

```bash
D=$(systemctl show -p WorkingDirectory --value cinelocal); cd "${D:?service cinelocal introuvable}" && python3 -m venv --system-site-packages .venv && .venv/bin/pip install "libtorrent>=2.1.2"
```

Puis fais utiliser cet environnement par le service (toujours dans ce dossier) :

```bash
ls server.py && sudo mkdir -p /etc/systemd/system/cinelocal.service.d && printf '[Service]\nExecStart=\nExecStart=%s/.venv/bin/python %s/server.py\n' "$PWD" "$PWD" | sudo tee /etc/systemd/system/cinelocal.service.d/venv.conf && sudo systemctl daemon-reload && sudo systemctl restart cinelocal
```

### VPN sur le serveur (à faire une fois)

Le téléchargement se fait **sur le serveur** : c'est donc lui qui doit être
connecté au VPN, et non ton PC. Avec un VPN qui fournit une configuration OpenVPN
(chez CyberGhost, elle se génère depuis l'espace client, en ajoutant une
configuration manuelle OpenVPN) :

```bash
sudo apt install openvpn
```

Copie les fichiers fournis (`.ovpn`, certificats, clé) dans
`/etc/openvpn/client/`, renomme le `.ovpn` en `vpn.conf`. Dans ce fichier, supprime
les éventuelles lignes `redirect-gateway` et `auth-user-pass`, puis ajoute :

```
# Identifiant (ligne 1) et mot de passe (ligne 2) de la configuration VPN
auth-user-pass /etc/openvpn/client/vpn.auth
# Seuls les torrents passent par le VPN ; le site garde la connexion normale
pull-filter ignore "redirect-gateway"
# Les réponses automatiques de Linux passent aussi par le VPN
script-security 2
up /etc/openvpn/client/vpn-route.sh
```

```bash
sudo install -m 755 deploy/vpn-route.sh /etc/openvpn/client/vpn-route.sh
```

> Ne saute pas `vpn-route.sh` : sans lui, Linux répond par ta box aux pairs qui
> écrivent encore à un port torrent fermé, ce qui leur révèle ton adresse IP.

```bash
sudo chmod 600 /etc/openvpn/client/vpn.auth
```

```bash
sudo systemctl enable --now openvpn-client@vpn
```

Avec ce réglage, Linux doit accepter des réponses qui arrivent par une autre
interface que la route par défaut (sinon l'interface existe mais rien n'en
revient) :

```bash
echo -e "net.ipv4.conf.all.rp_filter=2\nnet.ipv4.conf.default.rp_filter=2" | sudo tee /etc/sysctl.d/99-cinelocal-vpn.conf && sudo sysctl --system
```

Puis, dans **Paramètres → Téléchargements**, choisis l'interface VPN (souvent
`tun0`) et enregistre.

**Si le VPN se coupe** : les connexions torrent sont attachées à cette interface
par le système (`SO_BINDTODEVICE`), elles ne peuvent pas se rabattre sur la
connexion normale. Les téléchargements se mettent en pause et reprennent au
retour du VPN. Tant qu'aucune interface n'est choisie, rien ne se télécharge.

> Limite : avec la ligne `pull-filter` ci-dessus, la **résolution DNS** du nom
> des trackers passe par le DNS habituel du serveur. Ton fournisseur d'accès peut
> donc voir ces noms, mais pas les échanges. Remplace-la par
> `redirect-gateway def1` pour faire passer tout le serveur par le VPN (le site n'est alors plus joignable depuis
> l'extérieur de chez toi).

### Vitesse de conversion

L'encodage se fait aussi sur le serveur, sans la carte graphique de ton PC. En
mode **CPU**, un film HEVC ou 4K peut demander de nombreuses heures sur une petite
machine. Si le serveur a un encodeur vidéo, choisis-le dans **Paramètres →
Téléchargements** ; l'utilisateur du service doit y avoir accès :

```bash
sudo usermod -aG video,render nas     # « nas » = User du service systemd
```

Le plus rapide reste de choisir un torrent déjà en **H.264 1080p** : il n'y a
alors au pire que l'audio à convertir. La qualité se règle dans
`cinelocal/config.py` (`CONVERT_QUALITY`, `CONVERT_CPU_PRESET`).

> **Accès** : CineLocal n'a pas de mot de passe. Toute personne qui peut ouvrir
> le site peut lancer des téléchargements ; ne l'expose pas tel quel sur Internet.

---

## Sous-titres (extraction, téléchargement, resynchronisation)

Le bouton **Sous-titres** ouvre la fenêtre de gestion :

- **Extraction en masse** : parcourt tous les films/épisodes et extrait leurs
  sous-titres en VTT (toutes les pistes d'un fichier sont extraites **en une
  seule passe**, indispensable pour les gros remux 4K). Une **barre de
  progression** montre le fichier en cours, le total, et deux listes
  dépliables : **films sans sous-titre** (avec la raison : image/PGS, aucune
  piste…) et **échecs** (avec le détail).
- **Reprise ciblée** : *Réessayer les échecs & sans S-T* (ne retraite que ce qui
  manque), ou *Tout ré-extraire*.
- **Téléchargement du français manquant** : *Télécharger le français manquant*
  interroge OpenSubtitles pour tout film/épisode sans piste FR (même s'il a déjà
  de l'anglais), enregistre un `.srt` à côté de la vidéo et le convertit.
- **Analyse automatique** (réglable dans les Paramètres) : refait ce cycle
  périodiquement pour les nouveaux fichiers.

> Le cache utilise un **identifiant MD5 stable** par fichier : il **survit à un
> redémarrage** du service (`systemctl restart`) — seuls les fichiers nouveaux ou
> modifiés sont ré-extraits. L'extraction n'est jamais interrompue par un plafond
> de temps total, seulement en cas d'**inactivité prolongée** (fichier bloqué).

### Resynchroniser un sous-titre décalé

**Paramètres → Outils → Resynchroniser des sous-titres décalés** : recherche
un film/épisode, choisis la langue, puis **avance ou retarde** les timecodes de X
secondes (décimales acceptées, ex. `1.05`). Le décalage s'applique au sous-titre
servi (et au `.srt` source pour les externes). Ré-applique pour affiner.

---

## Chromecast / Cast sur la TV

### Condition obligatoire

**Utiliser Google Chrome** (le Cast SDK ne fonctionne que dans Chrome).

Deux réglages à faire dans Chrome via `chrome://flags/` :

- **Experimental Web Platform features** : `ON`
- **Insecure origins treated as secure** : ajouter `http://<ip-serveur>:<port>`

### Formats supportés par le Chromecast (ex. Freebox Revolution)

- **Conteneurs** : `.mp4`, `.mkv`
- **Vidéo** : `H.264`
- **Audio** : `AAC 2 canaux` (stéréo)
- **Sous-titres** : fichier `.srt` externe (même nom que la vidéo) ou piste interne

> Le Chromecast classique ne lit **pas** le HEVC, le 4K ni le 10-bit, et gère mal
> le HE-AAC et le 5.1. Vérifiez la résolution maximale supportée par votre modèle.
> Pour ces fichiers, utilisez le script de conversion ci-dessous.

### Choix audio / sous-titres

Au moment de caster, un menu permet de choisir la **piste audio** et les
**sous-titres**. La piste audio est appliquée côté serveur ; les sous-titres sont
envoyés nativement au Chromecast.

---

## Conversion des films

Les outils de conversion vivent dans le dossier **`tools/`** (ffmpeg requis
dans le PATH). Ils préparent les films au format compatible Chromecast :
**H.264 + AAC-LC stéréo**, downscale **4K → 1080p**.

### Interface graphique — `tools/convert_gui.ps1` (recommandé)

Une **fenêtre** (aucune installation, WinForms intégré à Windows) pour tout piloter
sans éditer de script :

- choix du **dossier**, scan et liste des fichiers (codec, résolution, statut) ;
- **encodeur** : NVIDIA / Intel / AMD (GPU) ou CPU (libx264) ;
- **qualité** (CRF/CQ) et **résolution max** (1080p / 720p / aucune limite) ;
- **audio** : AAC stéréo (Chromecast) ou copie si déjà compatible ;
- sélection multiple, **barre de progression + ETA**, bouton **Annuler**.

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\convert_gui.ps1
```

> « Aucune limite » sur une source 4K produit un **H.264 4K** très lourd et
> souvent injouable sur le Raspberry Pi. Pour le Pi/Chromecast, garde **1080p**.

### En ligne de commande — `tools/convert.ps1` (Windows) / `tools/convert.sh` (Linux)

`convert.ps1` et `convert.sh` préparent au format Chromecast et
**downscale les 4K en 1080p**.

Sous Windows, autoriser l'exécution de scripts pour la session :

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Lancer la conversion :

```powershell
.\tools\convert.ps1     # Windows
```

```bash
./tools/convert.sh      # Linux
```

Le script scanne le dossier courant, liste les fichiers à convertir (mauvais codec,
audio non compatible, ou résolution > 1080p), et permet d'en sélectionner.

### Sécurité

- Le script **ne supprime jamais** vos fichiers vidéo.
- La sortie est toujours un **nouveau fichier** `<nom>_out.mkv`.
- Une conversion n'est validée que si ffmpeg réussit **et** que le fichier produit
  a une taille cohérente ; sinon le résultat partiel est jeté et l'original reste intact.
- Les anciens fichiers se suppriment **manuellement**, après vérification.

### Réglages (en tête du script)

| Variable      | Rôle |
|---------------|------|
| `$Encoder`    | `cpu`, `nvidia`, `intel` ou `amd` (accélération matérielle) |
| `$Crf`        | Qualité (≈18 = très haute, 20 = équilibré, 23 = compressé) |
| `$MaxWidth` / `$MaxHeight` | Seuils de downscale (défaut 1920×1080) |
| `$TonemapHDR` | Conversion HDR → SDR (nécessite un ffmpeg avec zimg/zscale) |

> Pour le tonemapping HDR, utilisez un build **« full »** de ffmpeg
> (<https://www.gyan.dev/ffmpeg/builds/>). Si la conversion d'un film HDR échoue
> avec une erreur `zscale`, passez `$TonemapHDR` à `$false`.

### Vérification du format

```powershell
.\tools\check.ps1      # Windows
```

```bash
chmod +x tools/check.sh
./tools/check.sh        # Linux
```

---

## Compatibilité matérielle (important)

Le décodage dépend de **qui** lit le fichier :

- **Mode PC** : c'est l'ordinateur client qui décode → tout format passe.
- **Mode Chromecast** : le Chromecast décode → H.264 1080p uniquement (le serveur
  transcode le reste, ce qui est lourd pour une petite machine).

**En résumé** : convertissez en 1080p H.264 tout ce qui doit passer par le
Chromecast (`tools/convert.ps1` ou `tools/convert.sh`).

---

## Lancement automatique au démarrage (Linux / systemd)

L'unité systemd est fournie dans **`deploy/cinelocal.service`**. Adapte
`User`, `Group`, `WorkingDirectory` et `ExecStart` au chemin d'installation,
puis :

```bash
sudo cp deploy/cinelocal.service /etc/systemd/system/cinelocal.service
sudo systemctl daemon-reload
sudo systemctl enable --now cinelocal     # démarre + active au boot
sudo systemctl restart cinelocal          # redémarrer
sudo journalctl -u cinelocal -f           # suivre les logs
```

---

## Dépannage

**Erreur 504 / timeout sur le réseau local avec un VPN actif**
Un VPN peut router le trafic local vers l'extérieur. Activez le *split tunneling*
et excluez les plages locales : `192.168.0.0/16`, `10.0.0.0/8`, `172.16.0.0/12`.
(Ou coupez simplement le VPN pour un accès local.)

**Le Cast ne démarre pas**
Vérifiez les deux *flags* Chrome (ci-dessus), que vous êtes bien sous Chrome, et
que l'ordinateur et le Chromecast sont sur le **même réseau WiFi**.

**Modifications de l'interface non prises en compte**
Forcez le rechargement sans cache : `Ctrl + Shift + R`.

**Sous-titres décalés**
Utilisez l'outil intégré : **Paramètres → Outils → Resynchroniser des
sous-titres décalés** (avance/retarde de X secondes). Pour un décalage qui
s'aggrave au fil du film, c'est un problème de **framerate** (souvent 23.976 fps
pour les Blu-ray) : Subtitle Edit permet le changement de framerate et l'OCR.

**Un téléchargement reste sur « Recherche du torrent… · 0 pair(s) »**
Lance le diagnostic sur le serveur, avec l'utilisateur du service. Il teste le
VPN, l'annuaire DHT et les trackers, puis donne la cause probable :
`.venv/bin/python tools/diag_torrent.py 'magnet:?xt=…'`

**« Le moteur torrent n'arrive pas à utiliser l'interface »**
Les versions de libtorrent antérieures à 2.1.2, dont celle de Raspberry Pi OS,
peuvent ne pas voir l'interface du VPN (surtout sur Raspberry Pi 5). Suis
[Installer le moteur torrent](#installer-le-moteur-torrent-à-faire-une-fois).

**Image saccadée / muette sur le Chromecast**
Le fichier est probablement HEVC, 4K, 10-bit ou en HE-AAC/5.1 → convertissez-le en
H.264 1080p AAC stéréo avec `tools/convert.ps1` (ou `tools/convert.sh`).

**Re-extraire les sous-titres (changement de langue, encodage, etc.)**
Depuis l'interface : **Sous-titres → Tout ré-extraire** (ou *Réessayer les
échecs & sans S-T*). Sinon, videz le cache `rm -rf .tracks_cache/` puis
redémarrez le serveur.

**Mojibake dans les sous-titres (accents `Ã©`, `�`)**
Les `.srt` non-UTF-8 (Windows-1252 / Latin-1) sont désormais détectés et
convertis automatiquement. Relancez **Sous-titres → Tout ré-extraire** pour
régénérer les anciens sous-titres avec le bon encodage.

---

## Licence

Projet personnel. Utilisez et adaptez librement.
