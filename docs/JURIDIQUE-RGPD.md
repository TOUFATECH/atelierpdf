# Pages légales et données personnelles

Ce document n'est pas un avis juridique. Les pages fournies décrivent fidèlement ce que fait le
logiciel ; faites-les relire par un professionnel avant l'ouverture du site, surtout si vous l'exploitez
en société.

## À compléter avant l'ouverture

Tant qu'une information manque, les pages affichent un repère jaune « À compléter » et demandent aux
moteurs de recherche de ne pas les référencer. Renseignez dans `.env` :

- `LEGAL_PUBLISHER`, `LEGAL_ADDRESS`, `LEGAL_PHONE`, `CONTACT_EMAIL` : l'éditeur du site ;
- `LEGAL_STATUS`, `LEGAL_REGISTRATION`, `LEGAL_VAT` : si le site est édité par une entreprise ;
- `LEGAL_DIRECTOR` : le directeur de la publication ;
- `LEGAL_HOST_NAME`, `LEGAL_HOST_ADDRESS`, `LEGAL_HOST_PHONE` : l'hébergeur, tels qu'ils figurent sur sa
  facture, et `LEGAL_HOST_COUNTRY` : le pays du centre de données.

Mentions obligatoires d'un site professionnel (identité de l'éditeur, nom, adresse et téléphone de
l'hébergeur) : https://entreprendre.service-public.gouv.fr/vosdroits/F37351

## Ce que le site enregistre

| Donnée | Où | Combien de temps |
|---|---|---|
| Fichier envoyé | dossier des conversions (mémoire vive avec Docker) | jusqu'à la fin de la conversion |
| Fichier converti, sans compte | même dossier | suppression au clic, 90 s après le départ, 30 min au plus |
| Nom, format, taille du fichier, heure | base de données | effacés avec le fichier |
| Identifiant de visite (aléatoire) | cookie `cd_session` | fermeture du navigateur |
| Adresse IP | mémoire du programme, jamais sur disque | environ une heure |
| Compte : e-mail, mot de passe chiffré | base de données | jusqu'à suppression, ou 730 jours sans visite |
| Compte : historique | base de données | 365 jours pour les lignes sans fichier |
| Compte : fichiers convertis conservés | volume `data` | 30 jours, 1 Go au plus |
| Journal de l'éditeur : date, nom, type et taille du fichier, résultat, adresse IP, appareil, compte | base de données | 90 jours |
| Visites : pages vues et visiteurs par heure, type d'appareil | base de données | 5 ans (chiffres anonymes) |
| Empreinte brouillée du visiteur du jour (pour le compter une seule fois) | base de données | jusqu'à la fin de la journée |
| Avis : note, commentaire, type de conversion, date | base de données | 1 095 jours |
| Compteurs anonymes (conversions par heure, par jour et par format) | base de données | 5 ans |

Toutes ces durées se règlent dans `.env`, et les pages « Confidentialité », « Cookies » et « Aide »
affichent les valeurs réglées.

## Points d'attention

- **Votre phrase et votre journal** : le site affiche « Vos données ne nous intéressent pas… » et, en
  même temps, note l'adresse IP et le nom de chaque fichier dans un journal. La page « Confidentialité »
  décrit le journal en détail, mais les deux se contredisent en partie. Pour rester cohérent, vous pouvez
  ne pas noter l'adresse IP (`JOURNAL_IP=0`), raccourcir la durée (`JOURNAL_KEEP_DAYS`) ou couper le
  journal (`JOURNAL_ENABLED=0`) : les pages s'adaptent toutes seules. Un nom de fichier peut contenir un
  nom de personne ; avec l'adresse IP, c'est une donnée personnelle : gardez l'accès à la gestion pour
  vous seul.
- **Avis des visiteurs** : un site qui recueille et publie des avis doit expliquer comment ils sont
  contrôlés, classés, datés et conservés, et s'ils sont rémunérés (article L. 111-7-2 du code de la
  consommation, décret n° 2017-1436 : https://www.legifrance.gouv.fr/jorf/id/JORFARTI000035720943). La
  page `/avis` donne ces informations à partir de vos réglages. Ne refusez jamais un commentaire parce
  qu'il est négatif.

- **Tenez vos promesses** : les pages disent que les fichiers ne sont pas conservés. N'ajoutez pas de
  copie ailleurs (journal, sauvegarde du dossier des conversions, envoi à un service tiers).
- **Sauvegardes** : si le serveur est sauvegardé (instantanés de l'hébergeur compris), les données des
  comptes y figurent. Indiquez la durée de conservation des sauvegardes dans `LEGAL_BACKUP_DAYS` : la
  page « Confidentialité » le mentionnera. Avec Docker, les fichiers des visiteurs sans compte sont en
  mémoire vive et n'entrent pas dans les sauvegardes.
- **Journal des visites** : aucun n'est tenu par défaut. Si vous en activez un dans Caddy, indiquez sa
  durée dans `LEGAL_LOGS_DAYS`.
- **Cookies publicitaires** : aucun n'est déposé sans accord. La CNIL demande qu'un bouton « tout
  refuser » figure en face de « tout accepter » et recommande de conserver le choix six mois
  (https://cnil.fr/fr/cnil-direct/question/cookies-si-jai-refuse-ses-cookies-un-site-web-peut-il-me-redemander-de-les).
  Le bandeau du site suit ces deux points ; avec AdSense, réglez de même la fenêtre de Google.
- **Registre** : inscrivez le traitement « conversion de documents » et « comptes utilisateurs » dans
  votre registre des traitements, avec les durées ci-dessus.
- **Demandes des personnes** : répondez sous un mois aux demandes reçues à l'adresse de contact. Les
  titulaires d'un compte peuvent déjà télécharger leurs données et tout supprimer eux-mêmes.
- **Régie publicitaire** : si vous utilisez une autre régie qu'AdSense, nommez-la dans la page
  « Confidentialité » (repère « À compléter » dans la section « Qui peut y accéder »).
