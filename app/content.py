"""Texts of the public pages: conversion pages (one per search people actually type),
questions and answers, and the groups shown on the formats page.

Every sentence here describes what the software really does. If you change a behaviour
(limits, deletion delays, engines), change the matching sentence too."""
from __future__ import annotations

from typing import Dict, List, Optional

from .formats import FORMATS, TARGETS, targets_for

# The owner's own words, shown on the home page, the reviews page and the confidentiality page.
MOTTO = "Vos données ne nous intéressent pas, c'est votre clientèle qui nous intéresse, votre visite et la notation que vous donnez, le commentaire que vous laissez sur notre site."

# slug -> page. `src` is only used for texts and links: any accepted file can be dropped on any page.
LANDINGS: List[Dict] = [
    {
        "slug": "pdf-en-word",
        "src": "pdf",
        "target": "docx",
        "h1": "Convertir un PDF en Word",
        "title": "Convertir un PDF en Word (.docx) gratuitement, sans inscription",
        "meta": "Transformez un PDF en document Word modifiable : texte, tableaux, images et pointillés sont reconstruits. Gratuit, sans inscription, fichier supprimé après conversion.",
        "lead": "Déposez votre PDF : vous récupérez un fichier Word (.docx) que vous pouvez modifier, avec le texte, les tableaux, les images et la mise en page reconstruits.",
        "points": [
            "Le texte d'un PDF créé depuis un ordinateur est repris à l'identique : aucune reconnaissance approximative.",
            "Titres, gras, italique, tableaux, images, lignes à pointillés et numéros de page sont recréés dans Word.",
            "Les pages sur plusieurs colonnes ou très graphiques peuvent demander une retouche après conversion.",
        ],
        "faq": [
            ("Mon PDF est un scan : est-ce que ça marche ?", "Oui. Quand une page est une image, le texte est lu par reconnaissance de caractères (OCR) puis la page est reconstruite dans Word. Choisissez la langue du document pour un meilleur résultat."),
            ("Le fichier Word s'ouvre-t-il sur téléphone ?", "Oui. Le fichier .docx s'ouvre dans Word, LibreOffice, Pages et dans l'aperçu des téléphones : il est construit avec des éléments simples (vrais pointillés, tableaux) pour que la mise en page tienne partout."),
        ],
    },
    {
        "slug": "pdf-scanne-en-word",
        "from": "PDF scanné",
        "src": "pdf",
        "target": "docx",
        "h1": "Convertir un PDF scanné en Word",
        "title": "PDF scanné en Word modifiable (OCR) : gratuit et sans inscription",
        "meta": "Un formulaire ou un courrier scanné ? Le texte est reconnu (OCR) et la page est reconstruite dans Word : cadres, tableaux, pointillés, logos. Sans inscription.",
        "lead": "Un courrier, un formulaire ou une attestation scannés redeviennent un document Word : le texte est reconnu, les cadres, tableaux, pointillés et logos sont remis à leur place.",
        "points": [
            "La page est redressée et nettoyée avant la lecture du texte.",
            "Les lignes à remplir (pointillés, traits), les cases et les tableaux restent des éléments modifiables, pas une image.",
            "Les logos et tampons sont conservés en image. L'écriture manuscrite n'est pas reconnue.",
        ],
        "faq": [
            ("Quelle qualité de scan faut-il ?", "Un scan net à 300 points par pouce donne les meilleurs résultats. Une photo prise bien à plat, sans ombre, fonctionne aussi. Les très petits caractères peuvent comporter des erreurs : relisez-les."),
            ("Quelles langues sont reconnues ?", "Le français par défaut, ainsi que les autres langues proposées dans la liste « Langue du document »."),
        ],
    },
    {
        "slug": "word-en-pdf",
        "src": "docx",
        "target": "pdf",
        "h1": "Convertir un document Word en PDF",
        "title": "Convertir Word en PDF gratuitement (.doc, .docx), sans inscription",
        "meta": "Transformez un fichier Word (.docx ou .doc) en PDF prêt à envoyer ou à imprimer. Gratuit, sans inscription, fichier supprimé après conversion.",
        "lead": "Déposez un fichier .docx ou .doc : vous récupérez un PDF fidèle, prêt à être envoyé ou imprimé.",
        "points": [
            "Les fichiers .docx, .doc, .odt et .rtf sont acceptés.",
            "La mise en page, les images, les en-têtes et les pieds de page sont conservés.",
            "Si une police du document n'est pas installée sur le serveur, une police de mêmes dimensions la remplace.",
        ],
        "faq": [
            ("Le PDF garde-t-il les liens et le sommaire ?", "Les liens cliquables du document sont conservés dans le PDF."),
            ("Puis-je convertir plusieurs fichiers ?", "Oui : déposez-les ensemble, chacun est converti séparément."),
        ],
    },
    {
        "slug": "jpg-en-pdf",
        "src": "jpg",
        "target": "pdf",
        "h1": "Convertir une image JPG en PDF",
        "title": "Convertir JPG en PDF gratuitement : photo ou scan vers PDF",
        "meta": "Transformez une photo ou une image (JPG, PNG, WebP, TIFF) en PDF au format A4. Gratuit, sans inscription, image supprimée après conversion.",
        "lead": "Une photo de document, une capture ou un scan deviennent un PDF au format A4, facile à envoyer.",
        "points": [
            "JPG, PNG, WebP, GIF, BMP et TIFF sont acceptés.",
            "L'image est placée sur une page A4, en portrait ou en paysage selon son sens.",
            "Un TIFF de plusieurs pages donne un PDF de plusieurs pages.",
        ],
        "faq": [
            ("La photo est-elle pivotée correctement ?", "Oui : le sens d'origine de la photo est respecté. Les informations cachées de la photo (lieu, appareil) ne sont pas recopiées dans le PDF."),
            ("Puis-je obtenir un PDF avec du texte sélectionnable ?", "Oui : convertissez ensuite ce PDF en « PDF sélectionnable », ou convertissez directement l'image en Word."),
        ],
    },
    {
        "slug": "pdf-en-jpg",
        "src": "pdf",
        "target": "jpg",
        "h1": "Convertir un PDF en images JPG",
        "title": "Convertir PDF en JPG gratuitement : une image par page",
        "meta": "Transformez chaque page d'un PDF en image JPG nette. Plusieurs pages ? Vous recevez un fichier .zip. Gratuit, sans inscription.",
        "lead": "Chaque page de votre PDF devient une image JPG nette, pratique pour un message, un site ou une présentation.",
        "points": [
            "Une page donne une image ; plusieurs pages donnent un fichier .zip qui les contient toutes.",
            "Les images sont produites à 150 points par pouce.",
            "Le format PNG est aussi proposé, sans perte de qualité.",
        ],
        "faq": [
            ("Comment ouvrir le fichier .zip sur téléphone ?", "Sur iPhone comme sur Android, touchez le fichier dans l'application Fichiers : il se décompresse en un dossier d'images."),
        ],
    },
    {
        "slug": "pdf-en-excel",
        "src": "pdf",
        "target": "xlsx",
        "h1": "Convertir un PDF en Excel",
        "title": "Convertir PDF en Excel (.xlsx) gratuitement : récupérer un tableau",
        "meta": "Récupérez les tableaux d'un PDF dans un classeur Excel : une feuille par page, nombres reconnus. Gratuit, sans inscription.",
        "lead": "Les tableaux de votre PDF sont replacés dans un classeur Excel, cellule par cellule, pour être triés et calculés.",
        "points": [
            "Chaque page du PDF donne une feuille du classeur.",
            "Les nombres écrits à la française (1 234,56) deviennent de vrais nombres.",
            "Les tableaux dessinés avec des traits sont les mieux reconnus ; le texte hors tableau est placé dans la première colonne.",
        ],
        "faq": [
            ("Et si mon PDF est un scan ?", "Le texte est d'abord lu par reconnaissance de caractères. Vérifiez les chiffres : sur un scan, une erreur de lecture reste possible."),
        ],
    },
    {
        "slug": "excel-en-pdf",
        "src": "xlsx",
        "target": "pdf",
        "h1": "Convertir un classeur Excel en PDF",
        "title": "Convertir Excel en PDF gratuitement (.xlsx, .xls), sans inscription",
        "meta": "Transformez un classeur Excel (.xlsx, .xls), OpenDocument ou CSV en PDF prêt à partager. Gratuit, sans inscription.",
        "lead": "Votre classeur devient un PDF que tout le monde peut ouvrir, sans modifier vos données.",
        "points": [
            "Les fichiers .xlsx, .xls, .ods et .csv sont acceptés.",
            "La zone d'impression et la mise en page définies dans le classeur sont respectées.",
            "Les formules ne sont pas recalculées avec des données extérieures : le PDF montre les valeurs enregistrées.",
        ],
        "faq": [
            ("Mon tableau est coupé sur plusieurs pages : que faire ?", "Dans Excel, choisissez « Ajuster à une page en largeur » dans la mise en page, enregistrez, puis convertissez de nouveau."),
        ],
    },
    {
        "slug": "pdf-en-powerpoint",
        "src": "pdf",
        "target": "pptx",
        "h1": "Convertir un PDF en PowerPoint",
        "title": "Convertir PDF en PowerPoint (.pptx) gratuitement",
        "meta": "Transformez un PDF en présentation PowerPoint : chaque page devient une diapositive. Gratuit, sans inscription.",
        "lead": "Chaque page de votre PDF devient une diapositive PowerPoint, à projeter ou à compléter.",
        "points": [
            "Chaque page est placée en image sur une diapositive, à ses proportions exactes.",
            "L'apparence est donc identique au PDF ; le texte des pages n'est pas modifiable dans PowerPoint.",
            "Vous pouvez ajouter vos propres zones de texte, notes et animations par-dessus.",
        ],
        "faq": [
            ("Je veux modifier le texte : comment faire ?", "Convertissez plutôt le PDF en Word : le texte y est modifiable."),
        ],
    },
    {
        "slug": "powerpoint-en-pdf",
        "src": "pptx",
        "target": "pdf",
        "h1": "Convertir une présentation PowerPoint en PDF",
        "title": "Convertir PowerPoint en PDF gratuitement (.pptx, .ppt)",
        "meta": "Transformez une présentation PowerPoint (.pptx, .ppt) ou OpenDocument en PDF : une page par diapositive. Gratuit, sans inscription.",
        "lead": "Votre présentation devient un PDF, une page par diapositive, lisible sur n'importe quel appareil.",
        "points": [
            "Les fichiers .pptx, .ppt et .odp sont acceptés.",
            "Les animations et les vidéos n'existent pas dans un PDF : chaque diapositive est figée dans son état final.",
        ],
        "faq": [
            ("Les notes du présentateur sont-elles incluses ?", "Non : seules les diapositives sont exportées."),
        ],
    },
    {
        "slug": "image-en-texte",
        "from": "Image",
        "src": "jpg",
        "target": "txt",
        "h1": "Extraire le texte d'une image",
        "title": "Image en texte (OCR) : extraire le texte d'une photo gratuitement",
        "meta": "Récupérez le texte d'une photo, d'une capture d'écran ou d'un scan grâce à la reconnaissance de caractères (OCR). Gratuit, sans inscription.",
        "lead": "Le texte d'une photo, d'une capture d'écran ou d'un scan est lu et vous est rendu dans un fichier texte, prêt à copier.",
        "points": [
            "Choisissez la langue du document pour améliorer la lecture.",
            "Une image nette, bien cadrée et sans ombre donne les meilleurs résultats.",
            "L'écriture manuscrite n'est pas reconnue.",
        ],
        "faq": [
            ("Puis-je garder la mise en page ?", "Oui : choisissez Word comme format de sortie. La page est alors reconstruite avec ses titres, tableaux et images."),
        ],
    },
    {
        "slug": "photo-en-word",
        "from": "Photo",
        "src": "jpg",
        "target": "docx",
        "h1": "Convertir une photo de document en Word",
        "title": "Photo en Word : convertir une image en document modifiable (OCR)",
        "meta": "Photographiez un document et récupérez un fichier Word modifiable : texte reconnu, tableaux et mise en page reconstruits. Gratuit, sans inscription.",
        "lead": "Photographiez un courrier ou un formulaire : vous récupérez un document Word modifiable, avec sa mise en page.",
        "points": [
            "Posez le document à plat, cadrez-le entièrement et évitez les ombres.",
            "Le texte est reconnu, les tableaux, cadres et lignes à remplir sont recréés.",
            "Les logos et signatures sont conservés en image.",
        ],
        "faq": [
            ("Les photos d'iPhone sont-elles acceptées ?", "Oui. Depuis la photothèque, l'iPhone envoie en général la photo au format JPG. Si un fichier .heic est refusé, exportez-le en JPG ou faites-en une capture d'écran."),
        ],
    },
    {
        "slug": "pdf-en-texte",
        "src": "pdf",
        "target": "txt",
        "h1": "Extraire le texte d'un PDF",
        "title": "Convertir PDF en texte (.txt) gratuitement, même scanné",
        "meta": "Récupérez tout le texte d'un PDF dans un fichier .txt. Les pages scannées sont lues par reconnaissance de caractères. Gratuit, sans inscription.",
        "lead": "Tout le texte de votre PDF est rassemblé dans un fichier .txt simple, facile à copier ou à réutiliser.",
        "points": [
            "Les pages sont séparées dans l'ordre du document.",
            "Les pages scannées sont lues par reconnaissance de caractères (OCR).",
        ],
        "faq": [
            ("Le texte sort dans le désordre : pourquoi ?", "Sur les pages à plusieurs colonnes, l'ordre de lecture peut différer. Essayez la conversion en Word, qui replace les blocs à leur position."),
        ],
    },
    {
        "slug": "pdf-texte-selectionnable",
        "src": "pdf",
        "target": "pdfocr",
        "h1": "Rendre un PDF scanné sélectionnable",
        "title": "OCR PDF : rendre un PDF scanné sélectionnable et consultable",
        "meta": "Ajoutez une couche de texte invisible à un PDF scanné : vous pouvez sélectionner, copier et rechercher dans le document. Gratuit, sans inscription.",
        "lead": "Votre PDF scanné garde exactement la même apparence, mais son texte devient sélectionnable : vous pouvez copier un passage et faire une recherche.",
        "points": [
            "Les images des pages ne sont pas recompressées : la qualité du scan est intacte.",
            "Le texte reconnu est posé, invisible, par-dessus chaque page.",
            "Les pages qui contiennent déjà du texte ne sont pas modifiées.",
        ],
        "faq": [
            ("Quelle différence avec la conversion en Word ?", "Ici le PDF reste un PDF, identique à l'œil. La conversion en Word, elle, reconstruit un document que vous pouvez modifier."),
        ],
    },
    {
        "slug": "odt-en-word",
        "src": "odt",
        "target": "docx",
        "h1": "Convertir un fichier ODT en Word",
        "title": "Convertir ODT en Word (.docx) gratuitement, sans inscription",
        "meta": "Transformez un document OpenDocument (.odt, LibreOffice, OpenOffice) en fichier Word .docx. Gratuit, sans inscription.",
        "lead": "Un document LibreOffice ou OpenOffice (.odt) devient un fichier Word (.docx) que vos correspondants peuvent ouvrir.",
        "points": [
            "Les styles, tableaux, images, en-têtes et pieds de page sont conservés.",
            "La conversion inverse (Word vers ODT) est proposée aussi.",
        ],
        "faq": [
            ("Et pour obtenir un PDF ?", "Choisissez simplement PDF dans la liste des formats de sortie."),
        ],
    },
    {
        "slug": "png-en-jpg",
        "src": "png",
        "target": "jpg",
        "h1": "Convertir une image PNG en JPG",
        "title": "Convertir PNG en JPG gratuitement, sans inscription",
        "meta": "Transformez une image PNG en JPG plus légère. Les zones transparentes deviennent blanches. Gratuit, sans inscription.",
        "lead": "Votre image PNG devient un JPG plus léger, accepté partout.",
        "points": [
            "Les zones transparentes sont remplacées par du blanc, car le JPG ne connaît pas la transparence.",
            "Les conversions JPG vers PNG, WebP vers JPG et TIFF vers JPG sont proposées de la même façon.",
        ],
        "faq": [
            ("La qualité baisse-t-elle ?", "Le JPG compresse légèrement l'image. Le réglage utilisé garde une qualité élevée, sans différence visible à l'écran."),
        ],
    },
    {
        "slug": "webp-en-jpg",
        "src": "webp",
        "target": "jpg",
        "h1": "Convertir une image WebP en JPG",
        "title": "Convertir WebP en JPG ou PNG gratuitement",
        "meta": "Une image WebP qui ne s'ouvre pas ? Transformez-la en JPG ou en PNG. Gratuit, sans inscription, image supprimée après conversion.",
        "lead": "Une image WebP enregistrée depuis un site devient un JPG ou un PNG que tous vos logiciels savent ouvrir.",
        "points": [
            "Choisissez JPG pour un fichier léger, PNG pour garder la transparence.",
        ],
        "faq": [
            ("Pourquoi mon image est-elle en WebP ?", "C'est un format courant sur le web, plus léger que le JPG. Certains logiciels anciens ne savent pas l'ouvrir."),
        ],
    },
    {
        "slug": "csv-en-excel",
        "src": "csv",
        "target": "xlsx",
        "h1": "Convertir un fichier CSV en Excel",
        "title": "Convertir CSV en Excel (.xlsx) gratuitement, accents conservés",
        "meta": "Ouvrez proprement un fichier CSV dans Excel : séparateur détecté, accents conservés, numéros gardés intacts. Gratuit, sans inscription.",
        "lead": "Votre fichier CSV devient un classeur Excel propre, sans colonnes décalées ni accents abîmés.",
        "points": [
            "Le séparateur (virgule, point-virgule, tabulation) est détecté automatiquement.",
            "Les accents sont conservés, que le fichier vienne d'Excel pour Windows ou soit en UTF-8.",
            "Les identifiants qui commencent par zéro (codes postaux, numéros) restent du texte et gardent leur zéro.",
        ],
        "faq": [
            ("Et dans l'autre sens ?", "Un classeur Excel peut être converti en CSV : le séparateur est le point-virgule, celui qu'Excel attend en français."),
        ],
    },
    {
        "slug": "word-en-epub",
        "src": "docx",
        "target": "epub",
        "h1": "Convertir un document Word en EPUB",
        "title": "Convertir Word en EPUB gratuitement : créer un livre numérique",
        "meta": "Transformez un document Word en livre numérique EPUB lisible sur liseuse, tablette et téléphone. Gratuit, sans inscription.",
        "lead": "Votre texte Word devient un livre numérique EPUB, lisible sur liseuse, tablette et téléphone.",
        "points": [
            "Les titres du document deviennent les chapitres et la table des matières du livre.",
            "Les images contenues dans le document sont intégrées au livre.",
        ],
        "faq": [
            ("Comment obtenir de beaux chapitres ?", "Dans Word, appliquez le style « Titre 1 » à chaque titre de chapitre avant de convertir."),
        ],
    },
]

LANDING_BY_SLUG = {p["slug"]: p for p in LANDINGS}


def landing_for(src: str, target: str) -> Optional[Dict]:
    for p in LANDINGS:
        if p["src"] == src and p["target"] == target:
            return p
    return None


def faq_general(cfg) -> List[tuple]:
    """Questions shown on the home page and the help page (figures come from the settings)."""
    keep = cfg.ANON_KEEP_MINUTES
    grace = cfg.LEAVE_GRACE_SECONDS
    out = [
        (
            "Est-ce vraiment gratuit ?",
            "Oui. Le site est financé par la publicité : vous n'avez rien à payer et aucun compte à créer."
            if cfg.ADS_PROVIDER != "none"
            else "Oui. Vous n'avez rien à payer et aucun compte à créer.",
        ),
        (
            "Mes documents sont-ils conservés ?",
            f"Non. Votre fichier d'origine est supprimé dès que la conversion se termine. Le fichier converti est supprimé quand vous cliquez sur « Supprimer », environ {grace} secondes après que vous avez quitté le site, et dans tous les cas au plus tard {keep} minutes après la conversion."
            + (f" Le site note seulement une ligne de journal (date, nom du fichier, type d'appareil), effacée après {cfg.JOURNAL_KEEP_DAYS} jours : la page Confidentialité le détaille." if cfg.JOURNAL_ENABLED else ""),
        ),
        ("Faut-il s'inscrire ?", "Non. Tout fonctionne sans compte."),
        (
            "Quels fichiers puis-je convertir ?",
            "Les PDF (y compris scannés), les documents Word, OpenDocument, RTF, texte, HTML, Markdown et EPUB, les classeurs Excel et CSV, les présentations PowerPoint, et les images JPG, PNG, WebP, GIF, BMP et TIFF.",
        ),
        ("Quelle est la taille maximale ?", f"{cfg.MAX_FILE_MB} Mo par fichier, et {cfg.MAX_PAGES} pages pour un PDF."),
        ("Est-ce que ça marche sur téléphone ?", "Oui. Le site s'adapte à l'écran : vous pouvez choisir un fichier ou une photo depuis votre téléphone et récupérer le résultat au même endroit."),
        (
            "Un document scanné sera-t-il parfaitement repris ?",
            "Le texte est lu par reconnaissance de caractères : le résultat est généralement fidèle, mais les très petits caractères, les tampons et l'écriture manuscrite peuvent être mal lus. Relisez toujours un document important.",
        ),
    ]
    if cfg.ACCOUNTS_ENABLED:
        days = cfg.ACCOUNT_KEEP_DAYS
        how_long = f"pendant {days} jours" if days else "jusqu'à ce que vous les supprimiez"
        out.append(
            (
                "À quoi sert le compte ?",
                f"Il est facultatif. Il garde la liste de vos conversions et, si vous le souhaitez, vos fichiers convertis {how_long}, dans la limite de {_size_label(cfg.ACCOUNT_QUOTA_MB)}. Vous pouvez tout supprimer à tout moment, compte compris.",
            )
        )
    return out


def _size_label(mb: int) -> str:
    if mb >= 1024 and mb % 1024 == 0:
        return f"{mb // 1024} Go"
    return f"{mb} Mo"


size_label = _size_label

FAMILY_LABEL = {
    "pdf": "PDF",
    "text": "Documents texte",
    "sheet": "Tableurs",
    "slides": "Présentations",
    "image": "Images",
}


def format_groups() -> List[Dict]:
    """For the formats page: every accepted source and what it can become."""
    groups = []
    for family, label in FAMILY_LABEL.items():
        sources = [f for f in FORMATS.values() if f.family == family and f.exts]
        rows = []
        for f in sources:
            targets = []
            for t in targets_for(f.key):
                page = landing_for(f.key, t)
                targets.append({"key": t, "label": FORMATS[t].label, "slug": page["slug"] if page else None})
            rows.append({"key": f.key, "label": f.label, "long": f.long, "exts": ", ".join(f.exts), "targets": targets})
        groups.append({"family": family, "label": label, "rows": rows})
    return groups


def tool_config(cfg, preset: Optional[str] = None, kept_note: bool = False) -> Dict:
    """What the page's script needs to know (embedded as JSON in the page)."""
    ext_map = {e: f.key for f in FORMATS.values() for e in f.exts}
    return {
        "ext": ext_map,
        "labels": {k: f.label for k, f in FORMATS.items()},
        "targets": {k: targets_for(k) for k, f in FORMATS.items() if f.exts},
        "ocr": [k for k, f in FORMATS.items() if f.family in ("pdf", "image")],
        "maxBytes": cfg.max_file_bytes,
        "maxMb": cfg.MAX_FILE_MB,
        "preset": preset,
        "keepMinutes": cfg.ANON_KEEP_MINUTES,
        "graceSeconds": cfg.LEAVE_GRACE_SECONDS,
        "maxActive": cfg.VISITOR_MAX_ACTIVE,
    }


POPULAR = ["pdf-en-word", "pdf-scanne-en-word", "word-en-pdf", "jpg-en-pdf", "pdf-en-jpg", "pdf-en-excel", "excel-en-pdf", "image-en-texte"]
