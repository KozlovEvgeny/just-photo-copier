"""Built-in localized user guide sections for Just Photo Copier."""

from __future__ import annotations

from dataclasses import dataclass

from .i18n import DEFAULT_LOCALE, get_locale, normalize_locale


@dataclass(frozen=True)
class HelpSection:
    """One section of the built-in user manual."""

    section_id: str
    title: str
    body: str


_HELP_CONTENT: dict[str, list[HelpSection]] = {
    "en": [
        HelpSection(
            "quick_start",
            "1. Quick Start",
            (
                "Just Photo Copier imports photos, RAW files, and videos from memory cards, "
                "cameras, smartphones, or local folders while automatically organizing them by date "
                "and EXIF metadata.\n\n"
                "Basic workflow:\n"
                "• Connect a memory card, camera, or phone (or click Choose folder to import on the left).\n"
                "• Review scanned thumbnails (new files are selected automatically when opening a source) and use the Select dropdown or click cards to adjust selection.\n"
                "• Check the Destination Folder shown on the left with explicit Photos: / Videos: paths (drag the panel divider to widen it—text wrapping adjusts and layout is remembered; click the Settings/Open icons to manage paths).\n"
                "• Click Import — files are copied atomically, checked for integrity, and recorded in history."
            ),
        ),
        HelpSection(
            "sources",
            "2. Sources & Connected Devices",
            (
                "Devices & Cameras (top-left list) automatically refreshes every few seconds or via the ↻ button:\n"
                "• Linux: detects mounted/unmounted SD cards & USB drives (click an unmounted drive to mount via udisksctl), "
                "mounted and unmounted GVFS MTP/PTP/AFC phones & cameras (click to mount via gio mount, synced with your file manager), and gphoto2 PTP/MTP cameras.\n"
                "• Windows: detects removable SD cards/readers, non-system DCIM drives, and MTP/PTP phones & cameras ([Camera]).\n"
                "• macOS: detects mounted cards and camera volumes in /Volumes (plus optional gphoto2).\n"
                "• USB access reminder: if a phone is connected while locked or in Charging-only mode, the app reminds you to enable USB “File transfer” (MTP) mode.\n"
                "• Folders: open any directory directly; the last 8 folders are saved in the left panel (right-click a folder to remove it from history or clear folder history). "
                "By default, local folders show only files directly inside the opened folder; enable Include subfolders (for local folders) in Settings → Import Rules to include nested subfolders.\n\n"
                "By default, cards & devices scan camera directories (DCIM, PRIVATE/AVCHD, M4ROOT, MP_ROOT) "
                "and skip OS/hidden directories (.Trash, $RECYCLE.BIN, System Volume Information, Android, etc.). "
                "You can change these options under Settings → Import Rules."
            ),
        ),
        HelpSection(
            "browsing_selection",
            "3. Browsing, Filters & Multi-Selection",
            (
                "• Pairing (RAW+JPG): matching RAW and JPEG files with the same stem appear as a single RAW+JPG card "
                "and are copied and renamed together.\n"
                "• Filters, Search & Sort: filter via quick chips (All, New, Photos & RAW, Videos, Failed, Missing), "
                "live search bar (type to filter, Enter for immediate search, Esc/× to clear), expandable Filters drawer "
                "(Type, Status, Format, Camera, Date range, Min size), and Sort dropdown. Large folders load cards lazily in the viewport.\n\n"
                "Selection shortcuts:\n"
                "• Single click: selects only the clicked card and sets the range anchor.\n"
                "• Spacebar: toggles the focused card without clearing selection (selected cards are highlighted by their border and fill; media type and status icons appear cleanly below the full-bleed thumbnail).\n"
                "• Ctrl + Click (Cmd + Click on macOS): adds or removes an individual card.\n"
                "• Shift + Click: selects a contiguous range from the anchor to the clicked card.\n"
                "• Ctrl + Shift + Click: adds a range to the current selection.\n"
                "• Ctrl + A (Cmd + A on macOS): selects all currently visible cards.\n"
                "• Ctrl + Shift + A (Cmd + Shift + A on macOS): clears selection of all currently visible cards.\n"
                "• Selection dropdown & actions: the Select dropdown (All, New, Missing, Failed files, Clear selection) toggles visible items "
                "(opening a new source resets filters and auto-selects all new files), Failed (N) selects failed copies, "
                "all interactive controls show hover tooltips after 840 ms inside screen bounds, and the unified bottom status bar "
                "displays the app name & version on the left, the Selected counter aligned to the panel divider, and right-aligned item details or selection hints on the right."
            ),
        ),
        HelpSection(
            "templates",
            "4. Destination Folders & Naming Templates",
            (
                "Configure where and how files are organized under Settings → Folders & Templates:\n"
                "• Destination folders: choose or paste/edit your main Photo/RAW folder and optionally enable a separate Video folder.\n"
                "• Presets & custom templates: choose built-in presets, edit Subfolder and Filename templates directly, or save multiple custom presets (+ to create, ✎ to rename Custom or a saved preset, 🗑 to delete).\n"
                "• EXIF Tag Picker ({…}): click {…} next to any template field (or open All EXIF tags) to insert tokens "
                "such as {YYYY}, {MM}, {DD}, {HH}, {mm}, {ss}, {orig}, {num}, {cam}, {camera}, {lens}, {iso}, "
                "{aperture}, {shutter}, {shutter_count}, and {label}.\n"
                "• Custom {label}: if an active template uses {label}, clicking Import asks for a label with autocomplete "
                "history; leaving it blank cleanly strips adjacent separator characters (_ or -).\n"
                "• Clipboard in text fields: Ctrl+C, Ctrl+V, Ctrl+X, Ctrl+A (Cmd on macOS) and right-click Cut/Copy/Paste "
                "work across any keyboard layout.\n"
                "• Note on WPD/MTP thumbnails: starting Import automatically pauses background thumbnail loading on phones "
                "so copying starts immediately without device busy conflicts, and resumes afterward."
            ),
        ),
        HelpSection(
            "import_duplicates",
            "5. Importing & Duplicate Protection",
            (
                "• Fast atomic & parallel copy: files write to a temporary .part file using 1 MiB I/O buffers, "
                "parallel workers (for local folders and memory cards), cached folder creation, batched SQLite recording, "
                "and throttled two-row status updates showing progress bar, copied/total count, speed, and ETA.\n"
                "• Duplicate database (SQLite): every imported file's size, quick hash, and full BLAKE2b hash are stored. "
                "On future scans, already-imported items show a green checked-checkbox icon below the thumbnail (plus an amber crossed-checkbox icon if the file is no longer present at its saved destination path) and are deselected automatically.\n"
                "• Mark downloaded & Unmark: use the two accent icon buttons next to Import (download + checked box to mark selected files downloaded in history without copying, "
                "or download + empty box to remove them from history back to New). Both actions are also available in the thumbnail right-click menu; "
                "choose Missing in the Select dropdown (or click the Missing filter chip) to quickly locate downloaded items that are missing on disk.\n"
                "• Re-importing already downloaded files: if any selected items are already marked as Downloaded, clicking Import notifies you and asks whether to download them again (or import only new files / cancel).\n"
                "• Filename collisions: if a different file with the same name already exists in the destination, "
                "choose Rename (_1, _2), Skip, or Overwrite in Settings → Import Rules.\n"
                "• Thumbnail cache: Settings → Data & Storage shows how many thumbnails and bytes are cached on disk "
                "and lets you clear them anytime; clearing the import history also offers to clear the thumbnail cache."
            ),
        ),
        HelpSection(
            "integrity_errors",
            "6. Integrity Check & Copy Error Recovery",
            (
                "• Post-copy verification: enabled by default under Settings → Import & Duplicates "
                "(Verify file integrity after copying). Local/card copies re-read the temporary .part file from the "
                "destination drive to confirm byte count and full BLAKE2b hash match before replacing the target file; "
                "MTP/gphoto2 transfers verify expected byte count when reported by the device.\n"
                "• You can uncheck this option in Settings if you prioritize raw transfer speed on slow drives or use "
                "an Android MTP setting that transcodes media on the fly.\n"
                "• Failed copy handling: if any copy or verification fails, corrupted .part files are deleted, the card "
                "keeps a red error icon below the thumbnail with tooltip and status bar details, and stays unmarked as Downloaded.\n"
                "• Retry workflow: click Failed (N) or the Failed filter chip in the toolbar to select all "
                "failed items and click Import again. When retry succeeds, the Error mark is removed automatically."
            ),
        ),
        HelpSection(
            "settings_shortcuts",
            "7. Appearance, Languages & Settings Backup",
            (
                "Under Settings → About you can customize and back up the app:\n"
                "• Light Blue / Light Gray / Light Orange / Dark Blue / Dark Gray / Dark Orange themes, language & HiDPI: choose from 6 theme preview cards (3×2 grid) and interface language under Settings → Appearance (English default, Français, Deutsch, Italiano, Español, Русский); on Windows and Linux HiDPI displays, fonts, cards, and thumbnails scale crisply to your screen DPI.\n"
                "• Built-in Help: always opens in the active interface language.\n"
                "• Export / Import / Reset settings: under Settings → Data & Storage, back up settings to JSON or restore "
                "defaults without wiping your imported files history database (window and folder-chooser size, position, maximized state, and sidebar divider position are also saved automatically).\n"
                "• Check for updates & Version history: under Settings → About, click Version history to browse release changelogs up to the installed version, "
                "or Check for updates (top-right of About) to check GitHub Releases manually, or keep Check for updates on startup enabled below it (enabled by default). When a newer release exists, "
                "a changelog window displays release history with Update Now (downloads and installs the release archive automatically "
                "while preserving settings, import history, thumbnail cache, and .venv, and blocks overwriting dirty Git checkouts) "
                "plus a button to open the GitHub Releases page. The OS installers (install.sh / install.ps1 / install.bat) confirm the current installation directory at startup, support single-file clean web installation when local program files are missing, adapt their prompts (along with the uninstallers) to your OS locale (Russian/English), and check for newer releases when online to download and install the latest version automatically.\n"
                "• Open destination folder: click Open destination folder under Destination Folder on the left to open the destination directory in your file manager."
            ),
        ),
    ],
    "fr": [
        HelpSection(
            "quick_start",
            "1. Démarrage rapide",
            (
                "Just Photo Copier importe photos, fichiers RAW et vidéos depuis des cartes mémoire, appareils photo, "
                "smartphones ou dossiers locaux en les classant automatiquement par date et métadonnées EXIF.\n\n"
                "Étapes de base :\n"
                "• Connectez une carte mémoire, un appareil photo ou un téléphone (ou cliquez sur Choisir le dossier à importer).\n"
                "• Parcourez les vignettes (les nouveaux fichiers sont sélectionnés automatiquement à l’ouverture d’une source) et utilisez le menu Sélection ou un clic sur les cartes.\n"
                "• Vérifiez le dossier cible affiché à gauche avec les préfixes Photos : / Vidéos : (déplacez le séparateur pour ajuster la largeur — le retour à la ligne s’adapte et la position est mémorisée).\n"
                "• Cliquez sur Importer : les fichiers sont copiés atomiquement, vérifiés et enregistrés dans l’historique."
            ),
        ),
        HelpSection(
            "sources",
            "2. Sources et appareils connectés",
            (
                "La section Périphériques et appareils photo se met à jour automatiquement ou via le bouton ↻ :\n"
                "• Linux : détecte cartes SD et disques USB (montage en un clic via udisksctl si non monté), "
                "téléphones/appareils MTP/PTP/AFC GVFS (montage en un clic via gio mount, synchronisé avec le gestionnaire de fichiers) et appareils PTP/MTP via gphoto2.\n"
                "• Windows : détecte cartes/lecteurs amovibles, lecteurs DCIM non système et téléphones/appareils MTP/WPD.\n"
                "• macOS : détecte les cartes et volumes sous /Volumes (ainsi que gphoto2 en option).\n"
                "• Accès USB : si un téléphone est verrouillé ou en mode charge uniquement, l’application vous rappelle d’activer « Transfert de fichiers » (MTP).\n"
                "• Dossiers : ouvrez n’importe quel dossier ; les 8 derniers restent accessibles sous Dossiers (clic droit pour retirer un dossier ou effacer l’historique). "
                "Par défaut, seuls les fichiers situés directement dans le dossier local sont affichés ; activez « Inclure les sous-dossiers (pour les dossiers locaux) » dans Paramètres → Règles d’importation si nécessaire.\n\n"
                "Par défaut, l’analyse sur cartes/appareils cible les dossiers caméra (DCIM, PRIVATE/AVCHD, M4ROOT, MP_ROOT) et ignore les "
                "dossiers système/cachés (.Trash, $RECYCLE.BIN, System Volume Information, Android, etc.)."
            ),
        ),
        HelpSection(
            "browsing_selection",
            "3. Aperçu, filtres et sélection multiple",
            (
                "• Paires RAW+JPG : les fichiers RAW et JPEG portant le même nom sont regroupés sur une carte unique.\n"
                "• Filtres, recherche et tri : puces rapides (Tous, Nouveaux, Photos & RAW, Vidéos, Échecs, Absents), "
                "barre de recherche instantanée (Entrée ou bouton ×), tiroir Filtres (Type, Statut, Format, Appareil, Dates, Taille min.) et tri. Les grands dossiers chargent uniquement les cartes visibles.\n\n"
                "Raccourcis de sélection :\n"
                "• Clic simple : sélectionne uniquement la carte cliquée et définit l’ancre de plage.\n"
                "• Espace : bascule l’élément actif sans effacer les autres (les cartes sélectionnées sont encadrées ; les icônes de type et d’état s’affichent sous la miniature sans marge).\n"
                "• Ctrl + Clic (Cmd + Clic sur macOS) : ajoute ou retire une carte.\n"
                "• Maj + Clic : sélectionne une plage continue depuis l’ancre.\n"
                "• Ctrl + Maj + Clic : ajoute une plage à la sélection existante.\n"
                "• Ctrl + A (Cmd + A sur macOS) : sélectionne tous les éléments visibles.\n"
                "• Ctrl + Maj + A (Cmd + Maj + A sur macOS) : désélectionne tous les éléments visibles.\n"
                "• Menu Sélection & barre d’état : le menu Sélection (Tous, Nouveaux, Absents, Fichiers en échec, Tout désélectionner) gère la sélection "
                "(l’ouverture d’une nouvelle source réinitialise les filtres et coche les nouveaux fichiers), Échecs (N) sélectionne les copies échouées, "
                "chaque contrôle dispose d’une infobulle adaptée aux bords de l’écran, et la barre d’état globale en bas affiche nom/version à gauche et détails/raccourcis à droite."
            ),
        ),
        HelpSection(
            "templates",
            "4. Dossiers de destination et modèles",
            (
                "Dans Paramètres → Dossiers et modèles :\n"
                "• Dossiers cibles : choisissez ou collez/saisissez le dossier Photos/RAW et éventuellement un dossier séparé pour les vidéos.\n"
                "• Préréglages et modèles : choisissez un préréglage intégré, éditez les modèles ou enregistrez plusieurs modèles personnalisés (+ créer, ✎ renommer « Personnalisé » ou un modèle enregistré, 🗑 supprimer).\n"
                "• Sélecteur EXIF ({…}) : cliquez sur {…} pour insérer des balises ({YYYY}, {MM}, {DD}, {orig}, {num}, "
                "{cam}, {camera}, {lens}, {iso}, {aperture}, {shutter}, {shutter_count}, {label}, etc.).\n"
                "• Libellé personnalisé {label} : demandé avant l’import si utilisé ; s’il est vide, le séparateur adjacent "
                "est supprimé proprement.\n"
                "• Presse-papiers : Ctrl+C, Ctrl+V, Ctrl+X, Ctrl+A et menu contextuel clic droit fonctionnent quelle que "
                "soit la disposition clavier.\n"
                "• Téléphones MTP/WPD : lancer l’import met en pause le chargement des vignettes pour éviter tout conflit."
            ),
        ),
        HelpSection(
            "import_duplicates",
            "5. Importation et protection contre les doublons",
            (
                "• Copie atomique rapide et parallèle : écriture via fichier temporaire .part avec tampons de 1 Mio, "
                "travailleurs parallèles (dossiers locaux et cartes mémoire), création de dossiers mise en cache, journalisation "
                "SQLite groupée, barre de progression sur deux lignes, compteur, vitesse et temps restant estimé.\n"
                "• Historique SQLite : la taille, l’empreinte rapide et le hachage BLAKE2b sont enregistrés pour éviter les "
                "doublons (icône verte cochée « Importé » sous la miniature, plus une icône barrée « Absent » si le fichier manque au chemin enregistré).\n"
                "• Marquer importés, Retirer la marque & Absents : Marquer importés enregistre la sélection dans l’historique selon les modèles actifs sans copier ; "
                "Retirer la marque supprime l’entrée de l’historique. Les deux actions sont aussi accessibles via le clic droit sur une vignette, et le choix « Absents » du menu Sélection permet de sélectionner les fichiers introuvables.\n"
                "• Réimportation de fichiers déjà importés : si la sélection contient des fichiers déjà marqués « Importé », un clic sur Importer vous avertit directement et demande s’il faut les importer à nouveau.\n"
                "• Collisions de noms : Renommer (_1, _2), Ignorer ou Écraser dans Paramètres → Importation et doublons.\n"
                "• Cache des vignettes : Paramètres → Importation et doublons affiche le nombre et la taille des vignettes "
                "en cache sur le disque avec un bouton pour le vider ; effacer l’historique propose aussi de vider ce cache."
            ),
        ),
        HelpSection(
            "integrity_errors",
            "6. Vérification d’intégrité et gestion des erreurs",
            (
                "• Vérification post-copie : activée par défaut dans Paramètres → Importation et doublons. Pour les "
                "fichiers locaux/cartes, le fichier temporaire .part est relu et comparé via BLAKE2b avant validation ; "
                "pour MTP/gphoto2, la taille reçue est vérifiée par rapport à la taille annoncée par l’appareil.\n"
                "• Vous pouvez décocher cette option si vous privilégiez la vitesse ou utilisez le transcodage MTP Android.\n"
                "• En cas d’erreur : le fichier temporaire .part est supprimé et la carte affiche une icône rouge « Erreur » sous la miniature.\n"
                "• Reprise : cliquez sur Échecs (N) (ou le filtre Erreurs de copie) puis relancez Importer ; le badge "
                "disparaît automatiquement dès que la copie réussit."
            ),
        ),
        HelpSection(
            "settings_shortcuts",
            "7. Thème, langues et sauvegarde des paramètres",
            (
                "Dans Paramètres → À propos :\n"
                "• Thèmes Bleu clair / Gris clair / Orange clair / Bleu foncé / Gris foncé / Orange foncé, langue et HiDPI : choisissez l’une des 6 cartes de thème (grille 3×2) et la langue dans Paramètres → Apparence ; l’interface s’adapte nettement à la mise à l’échelle DPI sous Windows et Linux.\n"
                "• Langue de l’interface : English (par défaut), Français, Deutsch, Italiano, Español, Русский. "
                "Cette aide s’affiche toujours dans la langue active de la session.\n"
                "• Exporter / Importer / Réinitialiser les paramètres : sauvegarde et restauration JSON sans effacer "
                "la base SQLite de l’historique des fichiers importés (la taille, la position, l’état agrandi des fenêtres, du sélecteur de dossiers et la largeur du panneau latéral sont mémorisés).\n"
                "• Mises à jour & historique : cliquez sur « Historique des versions » pour consulter les notes jusqu’à la version actuelle, "
                "ou sur « Vérifier les mises à jour » (à droite dans À propos) et laissez l’option « Vérifier les mises à jour au démarrage » activée juste en dessous (activée par défaut). Lorsqu’une nouvelle "
                "version est disponible, la fenêtre d’historique permet d’installer automatiquement la mise à jour via « Mettre à jour maintenant » "
                "(en préservant paramètres, historique, cache et .venv, avec protection contre l’écrasement d’un dépôt Git modifié) ou d’ouvrir GitHub. Les installateurs (install.sh / install.ps1 / install.bat) confirment d’abord le dossier d’installation actuel, prennent en charge l’installation web autonome depuis un seul script si les fichiers locaux manquent, et vérifient les nouvelles versions en ligne pour télécharger et installer la dernière version automatiquement."
            ),
        ),
    ],
    "de": [
        HelpSection(
            "quick_start",
            "1. Schnellstart",
            (
                "Just Photo Copier importiert Fotos, RAW-Dateien und Videos von Speicherkarten, Kameras, Smartphones "
                "oder lokalen Ordnern und sortiert sie automatisch nach Datum und EXIF-Daten.\n\n"
                "Grundablauf:\n"
                "• Speicherkarte, Kamera oder Smartphone anschließen (oder links Importordner wählen klicken).\n"
                "• Vorschaukarten prüfen (neue Dateien werden beim Öffnen einer Quelle automatisch markiert) und über das Auswahl-Menü oder per Klick anpassen.\n"
                "• Links den Zielordner mit den Präfixen Fotos: / Videos: prüfen (die Trennlinie lässt sich verschieben — Zeilenumbruch und Breite werden automatisch gespeichert).\n"
                "• Auf Importieren klicken: Dateien werden atomar kopiert, geprüft und im Verlauf gespeichert."
            ),
        ),
        HelpSection(
            "sources",
            "2. Quellen & verbundene Geräte",
            (
                "Die Geräteliste aktualisiert sich automatisch alle paar Sekunden oder über ↻:\n"
                "• Linux: erkennt SD-Karten/USB-Laufwerke (Einhängen per Klick über udisksctl), eingehängte und nicht eingehängte GVFS-MTP/PTP/AFC-Telefone & -Kameras (Einhängen per Klick über gio mount) sowie gphoto2.\n"
                "• Windows: erkennt Wechseldatenträger, Nicht-System-DCIM-Laufwerke sowie MTP/PTP-Telefone & -Kameras.\n"
                "• macOS: erkennt Speicherkarten und Kamera-Volumes unter /Volumes (plus optional gphoto2).\n"
                "• USB-Hinweis: Wenn ein verbundenes Telefon gesperrt ist oder nicht im Modus „Dateiübertragung“ (MTP) steht, erinnert die App an die Freigabe.\n"
                "• Ordner: beliebige lokale Ordner öffnen (die letzten 8 bleiben gespeichert; Rechtsklick zum Entfernen oder Leeren des Verlaufs). "
                "Standardmäßig werden bei lokalen Ordnern keine Unterordner einbezogen; dies lässt sich unter Einstellungen → Importregeln mit „Unterordner einbeziehen (für lokale Ordner)“ einschalten.\n\n"
                "Standardmäßig werden auf Karten/Geräten nur Kameraordner (DCIM, PRIVATE/AVCHD, M4ROOT, MP_ROOT) "
                "gescannt und System-/versteckte Ordner ignoriert."
            ),
        ),
        HelpSection(
            "browsing_selection",
            "3. Ansicht, Filter & Mehrfachauswahl",
            (
                "• RAW+JPG-Paare: zusammengehörige RAW- und JPEG-Dateien werden gemeinsam als eine Karte verwaltet.\n"
                "• Filter, Suche & Sortierung: Schnell-Chips (Alle, Neue, Fotos & RAW, Videos, Fehler, Fehlend), "
                "Live-Suchleiste (Eingabetaste oder × zum Leeren), aufklappbares Filter-Panel (Typ, Status, Format, Kamera, Zeitraum, Mindestgröße) und Sortierung. Große Ordner laden Karten nur für den sichtbaren Bereich.\n\n"
                "Auswahl-Tastenkürzel:\n"
                "• Einzelklick: wählt nur diese Datei und setzt den Bereichsanker.\n"
                "• Leertaste: schaltet das fokussierte Element um (ausgewählte Karten werden über Rahmen und Hintergrund hervorgehoben; Typ- und Statussymbole stehen direkt unter der randlosen Miniatur).\n"
                "• Strg + Klick (Cmd + Klick auf macOS): einzelne Dateien hinzufügen/entfernen.\n"
                "• Umschalt + Klick: wählt einen zusammenhängenden Bereich vom Anker bis zum Ziel.\n"
                "• Strg + Umschalt + Klick: fügt einen Bereich zur aktuellen Auswahl hinzu.\n"
                "• Strg + A (Cmd + A auf macOS): wählt alle sichtbaren Karten.\n"
                "• Strg + Umschalt + A (Cmd + Umschalt + A auf macOS): hebt die Auswahl aller sichtbaren Karten auf.\n"
                "• Auswahl-Menü & globale Statusleiste: Über das Auswahl-Menü wählen Sie Alle, Neue, Fehlend, Fehlerhafte Dateien oder Auswahl aufheben "
                "(beim Öffnen einer neuen Quelle werden Filter zurückgesetzt und neue Dateien automatisch ausgewählt), Fehlerhaft (N) markiert fehlgeschlagene Dateien, "
                "alle Steuerelemente bieten bildschirmbegrenzte Tooltips, und die untere Statusleiste zeigt links App-Name/Version sowie rechts Dateidetails bzw. Hinweise."
            ),
        ),
        HelpSection(
            "templates",
            "4. Zielordner & Dateinamensvorlagen",
            (
                "Unter Einstellungen → Ordner & Vorlagen:\n"
                "• Zielordner: Hauptordner für Fotos/RAW und optional separaten Ordner für Videos per Dialog wählen oder direkt einfügen/bearbeiten.\n"
                "• Vorlagen, eigene Presets & {…}-Auswahl: Voreinstellungen, eigene gespeicherte Vorlagen (+ neu, ✎ „Benutzerdefiniert“ oder eigene Vorlage umbenennen, 🗑 löschen) oder freie Vorlagen mit EXIF-Tags ({YYYY}, {MM}, {DD}, "
                "{orig}, {num}, {cam}, {camera}, {lens}, {iso}, {aperture}, {shutter}, {shutter_count}, {label}).\n"
                "• Benutzerdefiniertes {label}: wird vor dem Import abgefragt; bei leerem Feld wird das angrenzende "
                "Trennzeichen automatisch entfernt.\n"
                "• Zwischenablage in Eingabefeldern: Strg+C, Strg+V, Strg+X, Strg+A und Rechtsklick-Kontextmenü "
                "funktionieren unabhängig vom Tastaturlayout.\n"
                "• MTP/WPD-Geräte: während des Imports pausiert die Miniaturansicht-Ladung automatisch."
            ),
        ),
        HelpSection(
            "import_duplicates",
            "5. Import & Duplikatschutz",
            (
                "• Schnelles paralleles & atomares Kopieren: temporäre .part-Datei mit 1-MiB-Puffern, parallele "
                "Worker (für lokale Ordner und Speicherkarten), zwischengespeicherte Ordnererstellung, gebündelte "
                "SQLite-Schreibvorgänge, zweizeiliger Fortschrittsbalken, Zähler, Geschwindigkeit und ETA.\n"
                "• SQLite-Verlauf: Dateigröße, Schnell-Hash und vollständiger BLAKE2b-Hash verhindern erneutes Kopieren "
                "(grünes Häkchen-Symbol „Geladen“ unter der Miniatur, plus durchgestrichenes Warnsymbol „Fehlt“, falls die Datei am Zielpfad nicht existiert).\n"
                "• Als geladen markieren, Markierung aufheben & Fehlend: „Als geladen markieren“ trägt ausgewählte Dateien gemäß aktivem Template ohne Kopieren in den Verlauf ein; "
                "„Markierung aufheben“ entfernt die Einträge wieder aus dem Verlauf (beides auch per Rechtsklick auf Miniaturen). Über «Fehlend» im Menü Auswahl lassen sich Dateien mit gelber Warnmarke direkt auswählen.\n"
                "• Bereits geladene Dateien: Enthält die Auswahl zum Import bereits als „Geladen“ markierte Dateien, fragt Importieren direkt nach, ob sie erneut geladen werden sollen.\n"
                "• Namenskonflikte: Umbenennen (_1, _2), Überspringen oder Überschreiben."
                "\n• Miniaturansicht-Cache: unter Einstellungen → Import & Duplikate werden Anzahl und Größe "
                "zwischengespeicherter Miniaturen angezeigt und können dort geleert werden; beim Zurücksetzen "
                "des Verlaufs wird auf Wunsch auch das Leeren des Caches angeboten."
            ),
        ),
        HelpSection(
            "integrity_errors",
            "6. Integritätsprüfung & Fehlerbehebung",
            (
                "• Prüfung nach dem Kopieren: standardmäßig aktiv unter Einstellungen → Import & Duplikate. Lokale/Karten-"
                "Kopien werden per BLAKE2b erneut vom Ziel gelesen und abgeglichen; bei MTP/gphoto2 wird die empfangene "
                "Dateigröße geprüft.\n"
                "• Optional abschaltbar, z. B. für sehr langsame Laufwerke oder bei Android-MTP-Transkodierung.\n"
                "• Fehlerkennzeichnung: bei Fehlern wird .part gelöscht und die Karte erhält ein rotes Warnsymbol unter der Miniatur.\n"
                "• Wiederholen: auf Fehlerhaft (N) klicken (oder Filter Kopierfehler wählen) und erneut Importieren klicken — "
                "bei Erfolg verschwindet die Markierung automatisch."
            ),
        ),
        HelpSection(
            "settings_shortcuts",
            "7. Design, Sprachen & Einstellungen sichern",
            (
                "Unter Einstellungen → Über:\n"
                "• Hellblau / Hellgrau / Hellorange / Dunkelblau / Dunkelgrau / Dunkelorange, Sprache & HiDPI: Wählen Sie eine der 6 Designkarten (3×2-Raster) sowie die Sprache unter Einstellungen → Erscheinungsbild; unter Windows und Linux skaliert die Oberfläche scharf mit der DPI-Einstellung.\n"
                "• Sprache: English (Standard), Français, Deutsch, Italiano, Español, Русский. Die integrierte Hilfe "
                "öffnet sich immer in der aktuell laufenden Oberflächensprache.\n"
                "• Export / Import / Zurücksetzen: sichert Einstellungen als JSON ohne den Importverlauf zu löschen (Fenstergröße, Position, Ordnerauswahl-Größe, Vollbildstatus und Trennlinienposition werden gespeichert).\n"
                "• Updates & Versionsverlauf: Klicken Sie auf „Versionsverlauf“, um die Änderungen bis zur aktuellen Version anzuzeigen, "
                "oder auf „Nach Updates suchen“ (oben rechts unter Über) bzw. lassen Sie „Beim Start nach Updates suchen“ darunter aktiviert (standardmäßig aktiv). Bei einer neueren Version "
                "lädt „Jetzt aktualisieren“ das Release-Archiv herunter, ersetzt Programmdateien sicher (Einstellungen, Verlauf, Cache, .venv und ungesicherte Git-Änderungen bleiben geschützt) und bietet den Neustart an. Die Installationsskripte (install.sh / install.ps1 / install.bat) bestätigen zunächst den aktuellen Installationsordner, unterstützen eine saubere Web-Installation per Einzelskript bei fehlenden lokalen Dateien und prüfen online auf neuere Versionen."
            ),
        ),
    ],
    "it": [
        HelpSection(
            "quick_start",
            "1. Avvio rapido",
            (
                "Just Photo Copier importa foto, file RAW e video da schede di memoria, fotocamere, smartphone o cartelle "
                "locali organizzandoli automaticamente per data e metadati EXIF.\n\n"
                "Flusso di base:\n"
                "• Collega una scheda SD, fotocamera o smartphone (oppure clicca Scegli cartella da importare a sinistra).\n"
                "• Controlla le miniature (i nuovi file vengono selezionati automaticamente aprendo una sorgente) e usa il menu Selezione o clicca le schede.\n"
                "• Controlla la cartella di destinazione a sinistra con i prefissi Foto: / Video: (puoi trascinare il divisore: il testo si adatta e la posizione viene salvata).\n"
                "• Clicca Importa: i file vengono copiati in modo atomico, verificati e salvati nella cronologia."
            ),
        ),
        HelpSection(
            "sources",
            "2. Origini e dispositivi collegati",
            (
                "L’elenco Dispositivi e fotocamere si aggiorna automaticamente o tramite il pulsante ↻:\n"
                "• Linux: rileva schede SD/USB (montaggio con un clic via udisksctl), telefoni e fotocamere MTP/PTP/AFC GVFS (montaggio con un clic via gio mount, sincronizzato con il file manager) e gphoto2.\n"
                "• Windows: rileva schede rimovibili, unità DCIM non di sistema e telefoni/fotocamere MTP/WPD.\n"
                "• macOS: rileva schede e volumi fotocamera in /Volumes (più gphoto2 opzionale).\n"
                "• Promemoria USB: se un telefono collegato è bloccato o in modalità solo ricarica, l’app ricorda di attivare «Trasferimento file» (MTP).\n"
                "• Cartelle: apri qualsiasi cartella locale; le ultime 8 restano nell’elenco a sinistra (clic destro per rimuoverle o svuotare la cronologia). "
                "Per impostazione predefinita le cartelle locali mostrano solo i file nella cartella aperta; attiva «Includi sottocartelle (per cartelle locali)» in Impostazioni → Regole di importazione se desideri includere le sottocartelle.\n\n"
                "Per impostazione predefinita, su schede e dispositivi vengono analizzate le cartelle fotocamera (DCIM, PRIVATE/AVCHD, M4ROOT, "
                "MP_ROOT) ignorando le cartelle di sistema o nascoste."
            ),
        ),
        HelpSection(
            "browsing_selection",
            "3. Esplorazione, filtri e selezione multipla",
            (
                "• Coppie RAW+JPG: i file RAW e JPEG con lo stesso nome sono raggruppati e rinominati insieme.\n"
                "• Filtri, ricerca e ordinamento: chip rapidi (Tutti, Nuovi, Foto e RAW, Video, Errori, Mancanti), "
                "barra di ricerca istantanea (Invio o × per pulire), pannello Filtri espandibile (Tipo, Stato, Formato, Fotocamera, Date, Dim. min.) e ordinamento. Le cartelle grandi caricano le schede su richiesta nell’area visibile.\n\n"
                "Scorciatoie di selezione:\n"
                "• Clic singolo: seleziona solo il file cliccato e imposta l’ancora dell’intervallo.\n"
                "• Spazio: attiva/disattiva l’elemento focalizzato (le schede selezionate sono evidenziate dal bordo; le icone di tipo e stato appaiono sotto la miniatura a pieno formato).\n"
                "• Ctrl + Clic (Cmd + Clic su macOS): aggiunge o rimuove singoli file.\n"
                "• Maiusc + Clic: seleziona un intervallo continuo dall’ancora.\n"
                "• Ctrl + Maiusc + Clic: aggiunge l’intervallo alla selezione attuale.\n"
                "• Ctrl + A (Cmd + A su macOS): seleziona tutti gli elementi visibili.\n"
                "• Ctrl + Maiusc + A (Cmd + Maiusc + A su macOS): deseleziona tutti gli elementi visibili.\n"
                "• Menu Selezione e barra di stato: scegli Tutti, Nuovi, Mancanti, File con errori o Deseleziona tutto "
                "(aprendo una nuova sorgente i filtri si azzerano e i nuovi file vengono selezionati), Con errori (N) seleziona i file non riusciti, "
                "ogni controllo mostra suggerimenti al passaggio del mouse e la barra di stato globale in basso mostra nome/versione a sinistra e dettagli/scorciatoie a destra."
            ),
        ),
        HelpSection(
            "templates",
            "4. Cartelle di destinazione e modelli",
            (
                "In Impostazioni → Cartelle e modelli:\n"
                "• Cartelle: scegli o incolla/modifica la destinazione Foto/RAW ed eventualmente una cartella separata per i Video.\n"
                "• Modelli, preset personalizzati e tag EXIF ({…}): usa i preset integrati, crea/rinomina/elimina più preset personalizzati (+ / ✎ / 🗑, incluso rinominare «Personalizzato») o personalizza i modelli con tag come {YYYY}, {MM}, {DD}, "
                "{orig}, {num}, {cam}, {camera}, {lens}, {iso}, {aperture}, {shutter}, {shutter_count}, {label}.\n"
                "• Etichetta {label}: richiesta all’importazione con cronologia; se vuota, i separatori adiacenti vengono rimossi.\n"
                "• Appunti nei campi testo: Ctrl+C, Ctrl+V, Ctrl+X, Ctrl+A e menu contestuale clic destro funzionano con "
                "qualsiasi layout di tastiera.\n"
                "• Dispositivi MTP/WPD: durante la copia il caricamento delle miniature si mette automaticamente in pausa."
            ),
        ),
        HelpSection(
            "import_duplicates",
            "5. Importazione e protezione duplicati",
            (
                "• Copia atomica rapida e parallela: scrittura su file temporaneo .part con buffer da 1 MiB, worker "
                "paralleli (cartelle locali e schede), cache delle cartelle create, salvataggio SQLite a lotti, barra "
                "su due righe, velocità e stima ETA.\n"
                "• Cronologia SQLite: salva dimensione, hash rapido e BLAKE2b completo (icona verde spuntata «Scaricato» sotto la miniatura e icona barrata «Mancante» se il file non è presente al percorso salvato).\n"
                "• Segna scaricati, Rimuovi stato & Mancanti: «Segna scaricati» registra i file selezionati nella cronologia con i modelli attivi senza copiarli; "
                "«Rimuovi stato» rimuove le voci dalla cronologia (anche da tasto destro). La voce «Mancanti» nel menu Selezione seleziona subito tutti i file mancanti.\n"
                "• File già scaricati: se la selezione contiene file già segnati come «Scaricato», al clic su Importa viene chiesto direttamente se scaricarli di nuovo.\n"
                "• Conflitti di nome: Rinomina (_1, _2), Salta o Sovrascrivi.\n"
                "• Cache miniature: Impostazioni → Importazione e duplicati mostra numero e dimensione delle miniature "
                "salvate su disco e consente di svuotarle; cancellando la cronologia viene chiesto se svuotare anche la cache."
            ),
        ),
        HelpSection(
            "integrity_errors",
            "6. Verifica integrità ed errori di copia",
            (
                "• Verifica post-copia: attiva per impostazione predefinita in Impostazioni → Importazione e duplicati. "
                "I file locali/su scheda vengono riletti dal file .part e confrontati tramite BLAKE2b; su MTP/gphoto2 "
                "viene verificata la dimensione attesa dal dispositivo.\n"
                "• Puoi disattivarla nelle Impostazioni se preferisci la massima velocità o usi la transcodifica MTP Android.\n"
                "• Segnalazione errori: in caso di errore .part viene eliminato e la scheda mostra l’icona rossa «Errore» sotto la miniatura.\n"
                "• Nuovo tentativo: clicca Con errori (N) (o il filtro Errori di copia) e avvia di nuovo Importa; "
                "al termine positivo il contrassegno viene rimosso automaticamente."
            ),
        ),
        HelpSection(
            "settings_shortcuts",
            "7. Tema, lingua e backup impostazioni",
            (
                "In Impostazioni → Informazioni:\n"
                "• Temi Blu chiaro / Grigio chiaro / Arancione chiaro / Blu scuro / Grigio scuro / Arancione scuro, lingua e HiDPI: scegli una delle 6 schede tema (griglia 3×2) e la lingua in Impostazioni → Aspetto; su schermi HiDPI Windows e Linux testi, schede e miniature si adattano con nitidezza.\n"
                "• Lingua: English (predefinita), Français, Deutsch, Italiano, Español, Русский. Questa guida si apre "
                "sempre nella lingua attiva.\n"
                "• Esporta / Importa / Ripristina impostazioni: gestisce il file JSON senza cancellare la cronologia SQLite (dimensioni e posizione delle finestre e del selettore cartelle, stato ingrandito e posizione del divisore vengono memorizzati).\n"
                "• Aggiornamenti & cronologia: fai clic su «Cronologia versioni» per consultare le novità fino alla versione attuale, "
                "oppure su «Verifica aggiornamenti» (in alto a destra in Informazioni) o mantieni attiva l’opzione «Verifica aggiornamenti all’avvio» subito sotto (attiva per impostazione predefinita). "
                "Con «Aggiorna ora» l’app scarica e installa l’archivio della nuova release preservando configurazione, cronologia, cache, .venv e modifiche Git locali, poi propone il riavvio. Gli script di installazione (install.sh / install.ps1 / install.bat) chiedono prima conferma della cartella corrente, supportano l’installazione web da singolo script se mancano i file locali e verificano online se esiste una versione più recente."
            ),
        ),
    ],
    "es": [
        HelpSection(
            "quick_start",
            "1. Inicio rápido",
            (
                "Just Photo Copier importa fotos, archivos RAW y vídeos desde tarjetas de memoria, cámaras, móviles o "
                "carpetas locales, organizándolos automáticamente por fecha y metadatos EXIF.\n\n"
                "Flujo básico:\n"
                "• Conecta una tarjeta, cámara o teléfono (o pulsa Elegir carpeta a importar a la izquierda).\n"
                "• Revisa las miniaturas (los archivos nuevos se seleccionan automáticamente al abrir una fuente) y usa el menú Selección o haz clic en las tarjetas.\n"
                "• Comprueba la carpeta de destino a la izquierda con los prefijos Fotos: / Vídeos: (puedes mover el divisor: el ajuste de línea se adapta y la posición se guarda).\n"
                "• Pulsa Importar: los archivos se copian de forma atómica, se verifican y se guardan en el historial."
            ),
        ),
        HelpSection(
            "sources",
            "2. Orígenes y dispositivos conectados",
            (
                "La lista Dispositivos y cámaras se actualiza automáticamente o con el botón ↻:\n"
                "• Linux: detecta tarjetas SD/USB (montaje en un clic con udisksctl), teléfonos/cámaras MTP/PTP/AFC GVFS (montaje en un clic con gio mount, sincronizado con el gestor de archivos) y cámaras gphoto2.\n"
                "• Windows: detecta unidades extraíbles, unidades con DCIM y teléfonos/cámaras MTP/WPD.\n"
                "• macOS: detecta tarjetas y volúmenes en /Volumes (más gphoto2 opcional).\n"
                "• Aviso USB: si un teléfono conectado está bloqueado o en modo solo carga, la aplicación recuerda activar «Transferencia de archivos» (MTP).\n"
                "• Carpetas: abre cualquier carpeta local; las últimas 8 quedan guardadas (clic derecho para quitar una carpeta o vaciar el historial). "
                "De forma predeterminada, las carpetas locales muestran solo los archivos de la carpeta abierta; activa «Incluir subcarpetas (para carpetas locales)» en Ajustes → Reglas de importación si deseas incluir subcarpetas.\n\n"
                "De forma predeterminada, en tarjetas y dispositivos se analizan carpetas de cámara (DCIM, PRIVATE/AVCHD, M4ROOT, MP_ROOT) e ignoran "
                "carpetas ocultas o del sistema."
            ),
        ),
        HelpSection(
            "browsing_selection",
            "3. Exploración, filtros y selección múltiple",
            (
                "• Parejas RAW+JPG: los pares RAW y JPEG con el mismo nombre se muestran en una sola tarjeta.\n"
                "• Filtros, búsqueda y orden: chips rápidos (Todos, Nuevos, Fotos y RAW, Vídeos, Fallos, Faltantes), "
                "barra de búsqueda instantánea (Intro o × para limpiar), panel desplegable de Filtros (Tipo, Estado, Formato, Cámara, Fechas, Tamaño mín.) y ordenación. Las carpetas grandes cargan solo las tarjetas visibles.\n\n"
                "Atajos de selección:\n"
                "• Clic normal: selecciona solo esa tarjeta y fija el punto de inicio del rango.\n"
                "• Barra espaciadora: alterna el elemento enfocado (las tarjetas seleccionadas se resaltan con el borde; los iconos de tipo y estado se muestran bajo la miniatura sin márgenes).\n"
                "• Ctrl + Clic (Cmd + Clic en macOS): añade o quita tarjetas individuales.\n"
                "• Mayús + Clic: selecciona un rango continuo desde el ancla.\n"
                "• Ctrl + Mayús + Clic: suma un rango a la selección actual.\n"
                "• Ctrl + A (Cmd + A en macOS): selecciona todo lo visible.\n"
                "• Ctrl + Mayús + A (Cmd + Mayús + A en macOS): quita la selección de todo lo visible.\n"
                "• Menú Selección y barra di stato: elige Todos, Nuevos, Faltantes, Archivos fallidos o Quitar selección "
                "(al abrir una fuente nueva se reinician filtros y se seleccionan los archivos nuevos), Fallidos (N) selecciona archivos con error, "
                "todos los controles muestran ayuda flotante adaptada a los bordes de pantalla y la barra inferior muestra versión a la izquierda y detalles/atajos a la derecha."
            ),
        ),
        HelpSection(
            "templates",
            "4. Carpetas de destino y plantillas",
            (
                "En Ajustes → Carpetas y plantillas:\n"
                "• Destinos: elige o pega/edita la carpeta para Fotos/RAW y opcionalmente una carpeta aparte para Vídeos.\n"
                "• Plantillas, ajustes propios y selector EXIF ({…}): usa preajustes integrados, crea/renombra/elimina múltiples plantillas personalizadas (+ / ✎ / 🗑, incluso renombrar «Personalizado») o inserta etiquetas ({YYYY}, {MM}, {DD}, {orig}, "
                "{num}, {cam}, {camera}, {lens}, {iso}, {aperture}, {shutter}, {shutter_count}, {label}).\n"
                "• Etiqueta {label}: se solicita al importar con autocompletado; si queda vacía, elimina el separador.\n"
                "• Portapapeles en campos de texto: Ctrl+C, Ctrl+V, Ctrl+X, Ctrl+A y menú contextual con clic derecho "
                "funcionan con cualquier distribución de teclado.\n"
                "• Teléfonos MTP/WPD: la carga de miniaturas se pausa al importar para evitar conflictos del dispositivo."
            ),
        ),
        HelpSection(
            "import_duplicates",
            "5. Importación y protección de duplicados",
            (
                "• Copia atómica rápida y paralela: escritura en archivo temporal .part con búferes de 1 MiB, hilos "
                "paralelos (carpetas locales y tarjetas), caché de carpetas creadas, registro SQLite por lotes, barra "
                "en dos filas, velocidad y ETA.\n"
                "• Base de historial SQLite: guarda tamaño, hash rápido y BLAKE2b completo (icono verde marcado «Descargado» bajo la miniatura e icono tachado «Falta» si el archivo no existe en su ruta guardada).\n"
                "• Marcar descargados, Desmarcar y Faltantes: «Marcar descargados» guarda la selección en el historial según las plantillas actuales sin copiar archivos; "
                "«Desmarcar» elimina esos registros (también con clic derecho). La opción «Faltantes» del menú Selección selecciona todos los archivos marcados como ausentes.\n"
                "• Archivos ya descargados: si la selección incluye archivos ya marcados como «Descargado», al pulsar Importar se pregunta directamente si deseas descargarlos de nuevo.\n"
                "• Colisiones de nombre: Renombrar (_1, _2), Omitir o Sobrescribir.\n"
                "• Caché de miniaturas: en Ajustes → Importación y duplicados se muestran la cantidad y el tamaño en disco "
                "con un botón para vaciarla; al borrar el historial también se pregunta si deseas vaciar la caché."
            ),
        ),
        HelpSection(
            "integrity_errors",
            "6. Comprobación de integridad y errores",
            (
                "• Verificación tras la copia: activada por defecto en Ajustes → Importación y duplicados. En copias "
                "locales/tarjetas se relee .part desde el disco destino y se compara su hash BLAKE2b; en MTP/gphoto2 se "
                "comprueba el tamaño esperado si el dispositivo lo informa.\n"
                "• Puede desactivarse en Ajustes para discos muy lentos o transcodificación MTP.\n"
                "• Si algo falla: se borra el .part dañado y la tarjeta muestra un icono rojo de «Error» bajo la miniatura.\n"
                "• Reintentar: pulsa Fallidos (N) (o el filtro Errores de copia) e importa de nuevo; al completarse bien, "
                "la marca de error desaparece automáticamente."
            ),
        ),
        HelpSection(
            "settings_shortcuts",
            "7. Apariencia, idioma y copia de ajustes",
            (
                "En Ajustes → Acerca de:\n"
                "• Temas Azul claro / Gris claro / Naranja claro / Azul oscuro / Gris oscuro / Naranja oscuro, idioma y HiDPI: elige una de las 6 tarjetas de tema (cuadrícula 3×2) y el idioma en Ajustes → Apariencia; en pantallas HiDPI de Windows y Linux la interfaz escala con nitidez al DPI del sistema.\n"
                "• Idioma: English (predeterminado), Français, Deutsch, Italiano, Español, Русский. Esta guía se abre "
                "siempre en el idioma activo de la sesión.\n"
                "• Exportar / Importar / Restablecer ajustes: respalda o restaura la configuración JSON sin borrar la "
                "base de datos de archivos ya importados (el tamaño y posición de las ventanas y del selector de carpetas, el estado maximizado y la posición del divisor también se recuerdan).\n"
                "• Actualizaciones e historial: haz clic en «Historial de versiones» para ver los cambios hasta la versión actual, "
                "o en «Buscar actualizaciones» (arriba a la derecha en Acerca de) o mantén activa la opción «Buscar actualizaciones al iniciar» debajo (activada por defecto). Si hay una versión nueva, "
                "«Actualizar ahora» descarga e instala el archivo de la versión manteniendo ajustes, historial, caché, .venv y cambios Git sin confirmar, y ofrece reiniciar la aplicación. Los instaladores (install.sh / install.ps1 / install.bat) confirman primero la carpeta actual de instalación, admiten instalación web limpia desde un solo script si faltan archivos locales y comprueban en línea si hay una versión más reciente."
            ),
        ),
    ],
    "ru": [
        HelpSection(
            "quick_start",
            "1. Быстрый старт",
            (
                "Just Photo Copier импортирует фотографии, RAW-файлы и видео с карт памяти, камер, смартфонов и "
                "локальных папок, автоматически раскладывая их по датам и EXIF-метаданным.\n\n"
                "Базовый порядок работы:\n"
                "• Подключите карту памяти, камеру или телефон по USB (или нажмите «Выбрать папку для импорта» слева).\n"
                "• Отметьте нужные файлы через выпадающий список «Выделить файлы» (Все файлы, Новые файлы, Отсутствующие файлы, Снять выделение) или кликом по карточкам (при открытии нового источника все новые файлы выбираются автоматически).\n"
                "• Проверьте папки назначения слева с явными префиксами Фото: / Видео: (перетащите разделитель панелей — перенос строк подстраивается под ширину, а позиция разделителя запоминается; или нажмите «Выбрать папку назначения»).\n"
                "• Нажмите Импорт — файлы копируются атомарно, проходят проверку целостности и заносятся в историю."
            ),
        ),
        HelpSection(
            "sources",
            "2. Источники и подключённые устройства",
            (
                "Список «Устройства и камеры» обновляется автоматически каждые несколько секунд или кнопкой ↻:\n"
                "• Linux: находит SD-карты и USB-диски (непримонтированные подключаются в один клик через udisksctl), "
                "примонтированные и непримонтированные смартфоны/камеры MTP/PTP/AFC через GVFS (подключение в один клик через gio mount с отметкой в файловом менеджере) и камеры PTP/MTP через gphoto2.\n"
                "• Windows: находит съёмные карты/кардридеры, несистемные диски с DCIM и телефоны/камеры по MTP/WPD ([Камера]).\n"
                "• macOS: находит подключённые тома в /Volumes (плюс gphoto2 при наличии).\n"
                "• Напоминание о доступе по USB: если телефон подключён, но экран заблокирован или не выбран режим «Передача файлов / данных» (MTP), программа уведомит об этом и покажет подсказку.\n"
                "• Папки: можно открыть любую папку вручную (последние 8 сохраняются в быстром списке слева; по правой кнопке мыши можно удалить папку из истории или очистить весь список). "
                "По умолчанию при открытии локальной папки отображаются только файлы непосредственно внутри неё — чтобы показывать вложенные папки, включите переключатель «Содержимое подпапок (для локальных папок)» в Настройки → Правила импорта.\n\n"
                "По умолчанию на картах и устройствах сканируются только папки камеры (DCIM, PRIVATE/AVCHD, M4ROOT, MP_ROOT) "
                "и игнорируются системные/скрытые каталоги (.Trash, $RECYCLE.BIN, System Volume Information, Android и др.). "
                "Эти параметры можно изменить в разделе Настройки → Правила импорта."
            ),
        ),
        HelpSection(
            "browsing_selection",
            "3. Просмотр, фильтры и выделение файлов",
            (
                "• Пары RAW+JPG: совпадающие по имени RAW и JPEG объединяются в одну карточку RAW+JPG, копируются и "
                "переименовываются согласованно.\n"
                "• Фильтры, поиск и сортировка: быстрые чипы (Все, Новые, Фото и RAW, Видео, Ошибки, Отсутствующие), "
                "живой поиск по имени, камере или дате (с кнопкой × очистки и Enter), выдвижная панель расширенных фильтров "
                "(Тип, Статус, Формат, Камера, диапазон дат, мин. размер) и список сортировки. Для больших папок с тысячами файлов карточки подгружаются только для видимой области.\n\n"
                "Управление выделением:\n"
                "• Обычный клик: выбирает только нажатый файл и ставит опорную точку диапазона.\n"
                "• Пробел: переключает активный файл, не сбрасывая остальное выделение (выделение отображается рамкой и заливкой карточки, а миниатюра занимает всю верхнюю часть без отступов и лишних элементов; значки типа файла и статусов расположены под миниатюрой).\n"
                "• Ctrl + Клик (Cmd + Клик на macOS): добавляет или снимает отдельный файл.\n"
                "• Shift + Клик: выделяет весь диапазон от опорного файла до нажатого.\n"
                "• Ctrl + Shift + Клик: добавляет диапазон к уже выделенным файлам.\n"
                "• Ctrl + A (Cmd + A на macOS): выделяет все отображаемые карточки.\n"
                "• Ctrl + Shift + A (Cmd + Shift + A на macOS): снимает выделение со всех отображаемых карточек.\n"
                "• Список «Выделить файлы»: пункты «Все файлы», «Новые файлы», «Отсутствующие файлы», «Файлы с ошибкой» и «Снять выделение» управляют выделением карточек (при открытии нового источника фильтры сбрасываются и автоматически выбираются все новые файлы), а «С ошибкой (N)» быстро выделяет сбойные файлы.\n"
                "• Строка состояния и подсказки: на всю ширину нижней границы окна выведена единая строка состояния (слева — название и версия программы, от разделителя — счётчик «Выбрано», справа — подсказки выделения или составная сводка о выбранном файле с путём назначения; во время сканирования и импорта там же отображаются прогресс-бар и кнопка «Отмена»), а при наведении на любой элемент управления появляется всплывающая подсказка в пределах экрана."
            ),
        ),
        HelpSection(
            "templates",
            "4. Папки назначения и шаблоны имён",
            (
                "Настраиваются в разделе Настройки → Папки и шаблоны:\n"
                "• Папки назначения: основная папка для фото/RAW и при желании отдельная папка для видео — пути можно выбрать через «Выбрать…» или вставить/отредактировать прямо в поле (Ctrl+V / ПКМ).\n"
                "• Пресеты, пользовательские шаблоны и подбор тегов ({…}): готовые пресеты, создание нескольких пользовательских шаблонов подпапок и имён (+ создать, ✎ переименовать «Свой шаблон» или сохранённый пресет, 🗑 удалить) и ручное редактирование с подсказкой EXIF-тегов "
                "({YYYY}, {MM}, {DD}, {HH}, {mm}, {ss}, {orig}, {num}, {cam}, {camera}, {lens}, {iso}, {aperture}, "
                "{shutter}, {shutter_count}, {label}).\n"
                "• Пользовательская метка {label}: если используется в шаблоне, перед копированием появится запрос метки "
                "с автоподстановкой; пустая метка аккуратно убирает прилегающий разделитель.\n"
                "• Буфер обмена в полях ввода: Ctrl+C, Ctrl+V, Ctrl+X, Ctrl+A и контекстное меню по правой кнопке мыши "
                "работают на любой раскладке клавиатуры (русской и английской).\n"
                "• Смартфоны MTP/WPD: при запуске импорта загрузка миниатюр автоматически ставится на паузу, чтобы "
                "телефон не возвращал ошибку занятого ресурса, а после копирования автоматически продолжается."
            ),
        ),
        HelpSection(
            "import_duplicates",
            "5. Импорт и защита от дубликатов",
            (
                "• Быстрое параллельное и атомарное копирование: запись во временный .part с буфером 1 МиБ, "
                "многопоточная передача (для локальных папок и карт памяти), кэш созданных папок, пакетная запись в SQLite, "
                "а внизу отображаются двухстрочный прогресс-бар, число файлов, скорость и оставшееся время.\n"
                "• База истории (SQLite): сохраняет размер, быстрый хеш и полный хеш BLAKE2b. При повторном сканировании "
                "такие файлы отмечены зелёным значком отмеченного чекбокса под миниатюрой (а если файл отсутствует по сохранённому пути на диске — также перечёркнутым чекбоксом «Отсутствует») и сняты с выделения.\n"
                "• Отметить скачанными, Снять отметку и Отсутствующие: две акцентные кнопки-иконки слева от кнопки «Импорт» "
                "(загрузка + отмеченный чекбокс — записать выбранные файлы в историю по текущему шаблону без копирования; "
                "загрузка + пустой чекбокс — снять статус «Скачан» и удалить записи из базы; оба действия также доступны по ПКМ на миниатюре), "
                "а пункт «Отсутствующие файлы» в списке «Выделить файлы» выделяет все файлы с жёлтой меткой «Отсутствует».\n"
                "• Повторная загрузка уже скачанных файлов: если среди выбранных для импорта файлов есть отмеченные как «Скачан», программа при нажатии «Импорт» напрямую уведомит об этом и спросит, загружать ли их повторно (или импортировать только новые / отменить).\n"
                "• Совпадение имён: переименовать (_1, _2), пропустить или перезаписать в Настройки → Правила импорта.\n"
                "• Кэш миниатюр: в разделе Настройки → Данные и кэш отображается количество и объём сохранённых "
                "миниатюр на диске с кнопкой очистки; при сбросе базы истории программа также предложит очистить кэш."
            ),
        ),
        HelpSection(
            "integrity_errors",
            "6. Проверка целостности и повтор при ошибках",
            (
                "• Проверка целостности после копирования: включена по умолчанию в Настройки → Импорт и дубликаты. "
                "При копировании с дисков и карт памяти программа перечитывает временный файл .part на целевом диске "
                "и сверяет его BLAKE2b-хеш и размер с исходным файлом; при скачивании с MTP/gphoto2 сверяется размер "
                "с ожидаемым (если устройство передаёт размер).\n"
                "• При необходимости опцию можно отключить (например, для экономии времени на медленных сетевых дисках "
                "или при перекодировке фото «на лету» в настройках USB на Android).\n"
                "• Пометка об ошибке: если копирование или проверка не удались, временный .part удаляется, а на карточке "
                "появляется красная рамка и красный значок ошибки под миниатюрой (причина видна в подсказке и нижней строке состояния).\n"
                "• Повторное копирование: нажмите чип «С ошибкой» на верхней панели (или кнопку «С ошибкой (N)») "
                "и снова нажмите Импорт. После успешной записи пометка «Ошибка» снимается автоматически."
            ),
        ),
        HelpSection(
            "settings_shortcuts",
            "7. Тема, язык и резервная копия настроек",
            (
                "Параметры разделены по боковым вкладкам окна Настройки:\n"
                "• Темы (Светлая Синяя / Светлая Серая / Светлая Оранжевая / Тёмная Синяя / Тёмная Серая / Тёмная Оранжевая), язык и HiDPI: выберите карточку нужной темы (в сетке 3×2) и язык в разделе Настройки → Оформление; на экранах высокого разрешения Windows и Linux интерфейс и миниатюры масштабируются чётко без размытия.\n"
                "• Язык интерфейса: English (по умолчанию), Français, Deutsch, Italiano, Español, Русский. "
                "Встроенная справка всегда открывается на языке текущего интерфейса.\n"
                "• Экспорт / Импорт / Сброс настроек: в разделе Настройки → Данные и кэш — сохранение и восстановление конфигурации в JSON (база уже "
                "импортированных файлов при этом не затрагивается; размеры и положение окон (включая окно выбора папок), состояние развёрнутого окна и позиция разделителя панелей сохраняются автоматически).\n"
                "• История версий и обновления (Настройки → О программе): кнопка «История версий» открывает список изменений до текущей установленной версии; "
                "кнопка «Проверить обновления» справа проверяет новые релизы на GitHub вручную, "
                "а чекбокс «Проверять обновления при запуске» под ней (включён по умолчанию) запускает проверку при старте. "
                "При наличии обновления в окне с историей изменений доступна кнопка «Обновить сейчас» (скачивает архив релиза без Git, "
                "сохраняет настройки, историю импорта, кэш, .venv и защищает от перезаписи незакоммиченные правки в Git) и кнопка перехода на страницу релизов. Скрипты установки (install.sh / install.ps1 / install.bat) в начале запрашивают подтверждение текущего расположения папки, поддерживают чистую веб-установку одним файлом (при отсутствии локальных файлов скачивают и распаковывают последний релиз с GitHub), автоматически выводят сообщения установки и удаления на русском или английском языке ОС, а при наличии интернета проверяют и предлагают сразу установить новую версию.\n"
                "• Открыть папку назначения: кнопка под выбором папки назначения слева сразу открывает папку назначения в проводнике."
            ),
        ),
    ],
}


def get_help_sections(lang: str | None = None) -> list[HelpSection]:
    """Return built-in user guide sections for the given (or active) locale."""
    loc = normalize_locale(lang) if lang else normalize_locale(get_locale())
    return list(_HELP_CONTENT.get(loc, _HELP_CONTENT[DEFAULT_LOCALE]))
