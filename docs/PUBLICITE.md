# Publicité

## Les emplacements

Chaque page publique comporte jusqu'à six emplacements, tous précédés du mot « Publicité » et d'une
hauteur réservée (la page ne saute pas quand l'annonce arrive) :

| Nom | Où |
|---|---|
| `haut` | sous l'en-tête |
| `outil` | sous la feuille de conversion |
| `contenu1`, `contenu2` | entre les sections |
| `lateral` | colonne de droite, sur ordinateur |
| `bas` | avant le pied de page |

Pour les voir sans régie : `ADS_PREVIEW=1`.

Il n'y a volontairement **aucune annonce collée aux boutons « Convertir » et « Télécharger »**, ni sur les
pages de compte, d'erreur et les pages légales. Google interdit de disposer les annonces de façon qu'on
les confonde avec des liens de téléchargement, et clôt des comptes pour ce motif
(https://support.google.com/adsense/answer/1346295?hl=fr).

## Google AdSense

« Google AdWords » s'appelle aujourd'hui Google Ads et sert à *acheter* de la publicité. Pour en
*afficher* sur votre site et être payé, le programme est Google AdSense.

1. Créez un compte AdSense et ajoutez votre site.
2. Dans l'espace de gestion du site (`/gestion`, page « Publicité et mesure »), choisissez « Google
   AdSense » et saisissez votre identifiant d'éditeur (`ca-pub-…`). Le site ajoute alors le code AdSense
   et la balise de validation à ses pages, et publie le fichier `/ads.txt`. (Les mêmes réglages existent
   dans `.env` ; ce qui est saisi dans la gestion l'emporte.)
3. Attendez la validation du site par Google.
4. Créez un bloc d'annonces « display » par emplacement et recopiez chaque identifiant dans la même
   page de la gestion. Un emplacement sans identifiant reste vide.
   Les annonces automatiques (ancrage en bas d'écran, pleine page entre deux pages) s'activent dans AdSense.
5. **Consentement** : dans AdSense, onglet « Confidentialité et messages », créez le message de
   consentement pour les règlements européens, avec un bouton de refus dès le premier écran. Depuis le
   16 janvier 2024, Google exige une plateforme de consentement certifiée par lui pour les visiteurs de
   l'Espace économique européen et du Royaume-Uni ; sans elle, seules des annonces limitées sont diffusées
   (https://support.google.com/adsense/answer/13554116). Celle de Google en est une. Le lien « Gérer mes cookies » en bas du site rouvre cette fenêtre.

Avec AdSense, le bandeau de consentement du site ne s'affiche pas : c'est la fenêtre de Google qui
recueille le choix (`ADS_CONSENT=external`, choisi automatiquement).

## Google Analytics

Dans la même page de la gestion, saisissez votre identifiant de mesure (`G-…`). Google Analytics n'est
chargé qu'après l'accord du visiteur. Sans Google Analytics, la page « Statistiques » de la gestion compte
déjà les visites, sans cookie.

## Une autre régie

1. `ADS_PROVIDER=custom`.
2. Dans le dossier `ads` du volume de données (`/srv/data/ads`), créez :
   - `head.html` : le code général fourni par la régie ;
   - `haut.html`, `outil.html`, `contenu1.html`, `contenu2.html`, `lateral.html`, `bas.html` : le code de
     chaque emplacement (un fichier absent = emplacement vide) ;
   - `ads.txt` : les lignes demandées par la régie.
3. Consentement : par défaut (`ADS_CONSENT=builtin`), le site affiche son propre bandeau, avec « Tout
   refuser » et « Tout accepter » côte à côte, et n'envoie **aucun code publicitaire** avant un accord.
   Le choix est retenu six mois. Si la régie fournit sa propre fenêtre de consentement, mettez
   `ADS_CONSENT=external`.

## Régies à étudier

Les conditions changent souvent : vérifiez-les sur le site de chaque régie avant de vous inscrire.

| Régie | Condition d'entrée relevée en novembre 2026 | Remarque |
|---|---|---|
| Google AdSense | pas de seuil de trafic officiel | le point de départ habituel |
| The Moneytizer | validation du site selon sa charte de qualité, fichier ads.txt | régie française ; ses annonces exigent une fenêtre de consentement |
| Journey by Mediavine | 1 000 sessions par mois | public surtout anglophone |
| Mediavine | 5 000 $ de revenus publicitaires par an | |
| Ezoic | environ 250 000 visiteurs par mois depuis février 2026 | n'accepte plus les petits sites |
| Raptive | 25 000 pages vues par mois selon certains comparatifs, bien plus selon d'autres | à vérifier |
| Adsterra, Media.net, Infolinks | inscription en ligne | formats parfois envahissants (fenêtres surgissantes) : à éviter sur un site d'outils |

Autres revenus possibles : une formule payante sans publicité, l'affiliation (logiciels de bureautique,
signature électronique), un parrainage vendu directement à un annonceur.
