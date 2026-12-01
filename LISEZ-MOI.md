# AtelierPDF — site de conversion de documents

Site de conversion de documents : PDF, Word, Excel, PowerPoint, images et documents scannés.
Sans inscription, fichiers supprimés après la conversion, comptes facultatifs avec historique,
emplacements publicitaires, pages prêtes pour le référencement.

Le nom affiché se change en une ligne (`SITE_NAME` dans le fichier `.env`).

## Ce que fait le site

- **Conversions** : 22 types de fichiers acceptés, 127 conversions possibles (liste sur la page « Formats »).
- **PDF et scans vers Word** : le texte d'un PDF d'ordinateur est repris à l'identique ; une page scannée
  est redressée, lue (OCR) puis reconstruite : titres, gras, tableaux, cadres, pointillés, logos.
- **Sans inscription** : aucun cookie avant qu'un visiteur lance une conversion.
- **Suppression automatique** (les pages du site décrivent exactement ce comportement) :
  - le fichier d'origine est supprimé dès la fin de la conversion, réussie ou non ;
  - le fichier converti est supprimé au clic sur « Supprimer », 90 secondes après le départ du visiteur,
    et au plus tard 30 minutes après la conversion.
- **Comptes facultatifs** : historique des conversions, fichiers convertis conservés (30 jours, 1 Go par
  compte), export des données, suppression du compte en un clic.
- **Avis des visiteurs** : après une conversion, une note de 1 à 5 étoiles et un commentaire facultatif,
  anonymes ; les commentaires sont publiés après votre relecture (page `/avis`).
- **Espace de gestion** (`/gestion`, protégé par mot de passe) : journal des fichiers envoyés (nom,
  conversion, résultat, adresse IP, appareil, compte), suppression d'un fichier, statistiques par heure,
  jour, semaine, mois et année avec agenda et classements, visiteurs en ligne, liste des comptes,
  commentaires à relire, réglages AdSense et Google Analytics.
- **Publicité** : six emplacements par page, bandeau de consentement, fichier `ads.txt`
  (voir `docs/PUBLICITE.md`).
- **Référencement** : 18 pages de conversion (« PDF en Word », « JPG en PDF »…), plan du site, données
  structurées (voir `docs/REFERENCEMENT.md`).
- **Pages légales** : confidentialité, cookies, mentions légales, conditions d'utilisation
  (voir `docs/JURIDIQUE-RGPD.md` : des informations sont à compléter).

## Mettre le site en ligne (serveur avec Docker)

Prévu pour un serveur privé (VPS) sous Linux. Il faut un nom de domaine dirigé vers le serveur.

1. **Domaine** : chez votre registraire, créez deux enregistrements `A` (`@` et `www`) vers l'adresse IP du serveur.
2. **Docker** : connectez-vous au serveur et installez Docker (`curl -fsSL https://get.docker.com | sh`).
3. **Fichiers** : copiez ce dossier sur le serveur, par exemple dans `/opt/convertirdoc`.
4. **Réglages** : `cp .env.example .env`, puis complétez `.env` (au minimum `SITE_DOMAIN`, `SITE_URL`,
   `CONTACT_EMAIL`, `ADMIN_PASSWORD` et les lignes `LEGAL_…`).
5. **Démarrage** : `docker compose up -d --build` (la première construction prend plusieurs minutes).
6. **Vérification** : ouvrez `https://votre-domaine/sante` : la réponse doit être `{"ok": true, …}`.
   Puis convertissez un fichier depuis la page d'accueil.

Le certificat HTTPS est obtenu automatiquement par Caddy au premier démarrage.

Mise à jour : remplacez les fichiers, puis `docker compose up -d --build`.
Sauvegarde : seul le volume `data` est à sauvegarder (comptes, historique, fichiers conservés).

> **Non vérifié ici.** Le site, les conversions et les suppressions ont été testés (voir « Tests »), mais
> l'image Docker n'a pas pu être construite dans l'environnement de développement (pas d'accès au réseau).
> La syntaxe de `docker-compose.yml` a été validée ; la première construction sur le serveur reste à vérifier.

### Comment c'est organisé

| Service | Rôle | Accès |
|---|---|---|
| `caddy` | reçoit les visiteurs, HTTPS | Internet |
| `web` | pages, comptes, réception et remise des fichiers | base de données, dossier des conversions |
| `convert` | ouvre et convertit les documents | dossier des conversions uniquement : ni Internet, ni base, ni mots de passe |

Les documents des visiteurs ne sont ouverts que par `convert`. Un document piégé ne peut donc ni appeler
une adresse extérieure, ni lire les comptes. Le dossier des conversions est en mémoire vive : rien n'est
écrit sur le disque, rien ne part dans les sauvegardes.

## Essayer sur un ordinateur (sans Docker)

Il faut Python 3.11 ou plus récent, LibreOffice, pandoc et Tesseract (avec le français) installés.

```
pip install -r requirements.txt
python wsgi.py          # puis ouvrez http://127.0.0.1:8000
```

Dans ce mode, les conversions tournent dans le même programme que le site (réglage `EMBEDDED_WORKER=1`),
sans l'isolation décrite plus haut : à réserver aux essais.

## Réglages

Tous les réglages sont dans `.env` (modèle commenté : `.env.example`). Les plus utiles :

| Réglage | Par défaut | Effet |
|---|---|---|
| `MAX_FILE_MB` | 100 | taille maximale d'un fichier |
| `ANON_KEEP_MINUTES` | 30 | durée de vie maximale d'un fichier converti sans compte |
| `LEAVE_GRACE_SECONDS` | 90 | délai de suppression après le départ du visiteur |
| `ACCOUNT_QUOTA_MB` | 1024 | espace par compte (1 Go) |
| `ACCOUNT_KEEP_DAYS` | 30 | conservation des fichiers d'un compte |
| `VISITOR_DAILY_MB` | 1024 | volume maximal par personne et par 24 heures |
| `ACCOUNTS_ENABLED` | 1 | mettre 0 pour un site sans comptes |
| `ADMIN_PASSWORD` | vide | mot de passe de l'espace de gestion ; vide = espace fermé |
| `JOURNAL_ENABLED`, `JOURNAL_IP` | 1, 1 | journal des fichiers envoyés, avec ou sans adresse IP |
| `JOURNAL_KEEP_DAYS` | 90 | durée de vie d'une ligne du journal |
| `REVIEWS_ENABLED` | 1 | notes et commentaires des visiteurs |
| `ADS_PROVIDER` | none | `adsense` ou `custom` pour activer la publicité (se règle aussi dans la gestion) |

Les textes du site (page d'accueil, confidentialité, aide) reprennent ces valeurs : si vous changez un
délai, les pages l'annoncent sans autre modification.

## Limites connues

- **Reconnaissance de texte (OCR)** : fiable sur un scan net ; les très petits caractères, les tampons et
  l'écriture manuscrite sont mal lus. Les pages sur plusieurs colonnes peuvent demander une retouche.
- **Photos HEIC** : non acceptées. Depuis la photothèque, l'iPhone envoie normalement un JPG.
- **PDF vers PowerPoint** : chaque page devient une image sur une diapositive (texte non modifiable).
- **Polices** : une police absente du serveur est remplacée par une police de mêmes dimensions
  (Arial, Times New Roman, Calibri, Cambria) ; pour les autres, la mise en page peut bouger.
  Les écritures chinoise, japonaise et coréenne demandent d'ajouter le paquet `fonts-noto-cjk` au `Dockerfile`.
- **Mot de passe oublié** : fonctionne seulement si un serveur d'envoi d'e-mails est indiqué (`SMTP_…`).
- **Un seul serveur** : les limites par visiteur sont comptées en mémoire ; le site n'est pas prévu pour
  être réparti sur plusieurs machines.

## Tests

```
pip install -r requirements-dev.txt
python -m pytest tests -q                       # 43 vérifications automatiques
python tests/e2e_browser.py <dossier d'exemples> <dossier de captures>   # parcours complet dans Chrome
```

Les tests vérifient sur le disque que les fichiers sont réellement supprimés (fin de conversion, clic sur
« Supprimer », départ du visiteur, délai dépassé, suppression de compte), qu'un autre navigateur ne peut
pas atteindre un fichier, et que des documents piégés ne peuvent faire lire au serveur ni ses propres
fichiers ni une adresse interne.

## Et Next.js ?

Le site n'est pas écrit avec Next.js. Les conversions reposent sur des outils qui n'existent qu'en Python
et en programmes système (LibreOffice, Tesseract, OpenCV) : cette partie resterait en Python dans tous les
cas. Next.js pourrait remplacer les pages (accueil, comptes, gestion) en s'appuyant sur les mêmes adresses
`/api/…`. Ce travail n'a pas été fait : Next.js n'a pas pu être installé ni essayé dans l'environnement où
le site a été construit, et livrer des pages non essayées aurait remplacé un site vérifié par un site qui
ne l'est pas.

## Organisation du code

```
app/converters/     moteurs de conversion (pdfdocx/ : PDF et scans vers Word)
app/daemon.py       service de conversion      app/worker.py   une conversion, dans son processus
app/jobs.py         cycle de vie d'un fichier et suppressions automatiques
app/journal.py      journal de l'éditeur et compteurs      app/visits.py   visites, sans cookie
app/reviews.py      notes et commentaires                   app/settings.py réglages modifiables dans la gestion
app/routes/         pages, interface de conversion, comptes
app/content.py      textes des pages de conversion et des questions fréquentes
app/templates/      pages          app/static/   style, script, police, images
```

Police des titres : Bitter (licence SIL Open Font, texte dans `app/static/fonts/Bitter-OFL.txt`).
