# Référencement

Personne ne peut garantir la première page de Google : les recherches « convertir PDF en Word » sont
parmi les plus disputées, face à des sites installés depuis des années. Le site est construit pour
donner à votre nom de domaine toutes ses chances ; le reste dépend du temps, du contenu et des liens.

## Ce qui est déjà en place

- Une page par recherche visée, avec un titre, une description et un texte propres à chacune :
  `/convertir/pdf-en-word`, `/convertir/pdf-scanne-en-word`, `/convertir/word-en-pdf`,
  `/convertir/jpg-en-pdf`… (18 pages, listées sur `/formats`).
- Pages légères : un fichier de style, un script, une police de 14 Ko, aucune bibliothèque externe.
- Affichage adapté au téléphone, sans défilement horizontal.
- Adresse canonique sur chaque page, plan du site (`/sitemap.xml`), `/robots.txt`, données structurées
  (application web gratuite, fil d'Ariane), image de partage.
- Hauteur réservée aux publicités, pour que la page ne bouge pas pendant le chargement.
- Pages de compte et d'erreur exclues des moteurs de recherche.

## À faire après la mise en ligne

1. Déclarez le site dans Google Search Console et Bing Webmaster Tools (codes à placer dans
   `GOOGLE_SITE_VERIFICATION` et `BING_SITE_VERIFICATION`), puis envoyez l'adresse du plan du site.
2. Complétez les mentions légales : tant qu'elles sont incomplètes, ces pages ne sont pas référencées.
3. Visez d'abord les recherches précises, moins disputées : « PDF scanné en Word », « formulaire scanné
   en Word », « attestation PDF en Word ». Chaque nouvelle page se crée en ajoutant un bloc dans
   `app/content.py`.
4. Obtenez des liens : annuaires d'outils, forums d'entraide, sites d'associations ou de collectivités
   qui orientent leurs usagers vers un convertisseur.
5. Surveillez dans la Search Console les recherches qui amènent des visiteurs, et enrichissez les pages
   correspondantes (questions fréquentes, exemples).

## Le nom

Le site s'appelle « AtelierPDF » (réglage `SITE_NAME`). Google ne classe pas un site sur son
nom : ce sont les titres des pages, leur contenu et les liens qui comptent, et chaque page porte déjà les
mots recherchés (« Convertir un PDF en Word | AtelierPDF »). Un nom court et unique a un autre avantage :
quand un visiteur le retape dans Google, c'est votre site qui sort, pas un concurrent.

## Les étoiles dans Google

À partir de cinq notes de visiteurs, la page d'accueil transmet à Google la note moyenne et le nombre de
notes. Google décide seul d'afficher ou non des étoiles sous le résultat. Seules de vraies notes sont
transmises : ne les gonflez pas, Google sanctionne les faux avis.
