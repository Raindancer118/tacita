//! Oberfläche: Live, Rückfragen, Begriffe, Dokumente.

use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};

use egui::text::LayoutJob;
use egui::{
    Align, Color32, CornerRadius, Frame, Layout, Margin, Rect, RichText, Sense, Stroke, TextFormat, TextureHandle,
    Ui, Vec2, pos2, vec2,
};
use serde::{Deserialize, Serialize};
use serde_json::json;

use crate::engine::Engine;
use crate::model::{Event, Mode, Model, PagePreview, duration_label, phase_label, thousands, wipe_schedule};
use crate::theme::{Palette, palette, sans, strong};

/// Lucide-Icon aus assets/icons, weiß gezeichnet und beim Malen eingefärbt
macro_rules! icon {
    ($name:literal) => {
        egui::include_image!(concat!("../assets/icons/", $name, ".svg"))
    };
}

mod editor_ui;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Page {
    Live,
    Fragen,
    Begriffe,
    Pruefliste,
    Einstellungen,
    /// Ein Dokument nachschwärzen oder Schwärzungen freigeben (kein Eintrag in der Navigation)
    Bearbeiten,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug, Serialize, Deserialize, Default)]
#[serde(rename_all = "lowercase")]
pub enum ThemeMode {
    #[default]
    Dunkel,
    Hell,
    System,
}

#[derive(Serialize, Deserialize, Default)]
struct Config {
    workspace: Option<PathBuf>,
    #[serde(default)]
    theme: ThemeMode,
    #[serde(default = "ja")]
    auto_update: bool,
    /// Letzte Suche nach Updates (Unix-Sekunden)
    #[serde(default)]
    last_update_check: u64,
    /// Version, deren Neuigkeiten zuletzt ausgeblendet wurden
    #[serde(default)]
    seen_version: Option<String>,
    /// Anonyme Fehlerberichte an fraw
    #[serde(default = "ja")]
    error_reports: bool,
    #[serde(default = "fraw_standard")]
    fraw_url: String,
    /// Arbeitsordner im Cloud-Ordner, dessen Hinweis weggeklickt wurde
    #[serde(default)]
    sync_ok: Option<PathBuf>,
}

pub const FRAW_STANDARD: &str = "https://fraw.tstieh.de";

fn fraw_standard() -> String {
    FRAW_STANDARD.to_string()
}

/// Adresse des Fehlerdienstes, bereinigt. Nur https: Berichte gehen nie unverschlüsselt durchs Netz,
/// http nur an diesen Rechner selbst (eigener Testserver).
pub fn fraw_url(input: &str) -> Option<String> {
    let url = input.trim().trim_end_matches('/');
    let host = url.strip_prefix("https://")
        .or_else(|| url.strip_prefix("http://").filter(|h| h.starts_with("localhost") || h.starts_with("127.0.0.1")))?;
    let ok = !host.is_empty() && !host.contains(char::is_whitespace) && !host.starts_with(['/', ':', '.']);
    ok.then(|| url.to_string())
}

fn ja() -> bool {
    true
}

fn unix_now() -> u64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

const KATEGORIEN: [(&str, &str); 6] = [
    ("", "Begriff"), ("PERSON", "Person"), ("ORGANISATION", "Organisation"), ("ADRESSE", "Adresse"),
    ("ORT", "Ort"), ("KENNUMMER", "Kennnummer"),
];

pub struct TacitaApp {
    pub model: Model,
    pub page: Page,
    pub dark: bool,
    pub theme: ThemeMode,
    pub workspace: PathBuf,
    /// Gesendete Befehle (für Tests sichtbar)
    pub outbox: Vec<serde_json::Value>,
    engine: Option<Engine>,
    engine_error: Option<String>,
    textures: HashMap<String, TextureHandle>,
    /// Miniaturen bleiben über Frames geladen, getrennt von den kurzlebigen Live-Seiten
    thumbs: HashMap<String, TextureHandle>,
    /// Für welche Eingangszahl zuletzt Miniaturen angefragt wurden
    inbox_requested: Option<usize>,
    image_base: PathBuf,
    new_term: String,
    new_exception: String,
    new_category: &'static str,
    answers_since_run: usize,
    preview_page: usize,
    /// Hat jemand selbst eine Seite gewählt? Dann wird nicht mehr automatisch weitergeblättert
    manual_page: bool,
    persist: bool,
    fonts_ready: bool,
    hardware_requested: bool,
    /// Engine nach einer torch-Nachinstallation neu starten (das neue Paket wird erst beim Start geladen)
    restart_engine: bool,
    /// Startpunkt beim Ziehen eines eigenen Balkens im Editor
    editor_view: editor_ui::View,
    /// Aufgeklappte Abschnitte der Einstellungen
    pub open_sections: std::collections::HashSet<String>,
    docs_all: bool,
    docs_search: String,
    /// Reihenfolge für »Fertig, weiter« im Editor: die Liste, aus der das Dokument geöffnet wurde
    queue: Vec<String>,
    thumbs_requested: std::collections::HashSet<String>,
    /// Die Warteschlange wurde bis zum Ende durchgesehen: Dokumente-Seite sagt es einmal
    queue_done: bool,
    /// Befehl für die frisch gestartete Engine (torch tauschen geht unter Windows nur, solange es nicht geladen ist)
    pending_after_restart: Option<serde_json::Value>,
    pub auto_update: bool,
    last_update_check: u64,
    pub update: std::sync::Arc<std::sync::Mutex<crate::updater::Status>>,
    /// Von Hand angestoßene Suche, gilt auch bei abgeschalteter Automatik
    pub update_requested: bool,
    /// Release Notes, die gerade als Karte oben stehen (leer: keine Karte)
    pub news: Vec<crate::neu::Release>,
    pub seen_version: Option<String>,
    pub error_reports: bool,
    pub fraw_url: String,
    /// Ergebnis der Fehlermeldung an fraw je Fehler: »engine« oder der Dokumentpfad
    pub fehler: std::sync::Arc<std::sync::Mutex<HashMap<String, crate::fraw::Outcome>>>,
    /// Vorfalls-ID des Berichts → Schlüssel in `fehler`, damit das Zustell-Ergebnis zugeordnet werden kann
    fehler_ids: std::sync::Arc<std::sync::Mutex<HashMap<String, String>>>,
    last_fraw_flush: f64,
    repaint: Option<egui::Context>,
    /// Eingabe im Feld, wird erst bei gültiger Adresse übernommen
    fraw_input: String,
    fraw_invalid: bool,
    sync_ok: Option<PathBuf>,
    /// Hineingezogene oder eingefügte Dateien, die gerade kopiert werden. Ergebnis ist der Text der Meldung.
    import_job: Option<std::sync::Arc<std::sync::Mutex<Option<String>>>>,
    /// Kurze Meldung unten, mit Zeitpunkt (unendlich: bleibt, bis sie ersetzt wird)
    toast: Option<(String, f64)>,
    /// Zuletzt im Explorer geöffneter Ordner (in Tests wird nichts wirklich geöffnet)
    pub opened: Option<PathBuf>,
    /// Liest die Zwischenablage für »Einfügen«, in Tests ersetzbar
    pub clipboard: std::sync::Arc<dyn Fn() -> crate::einlegen::Clip + Send + Sync>,
}

impl TacitaApp {
    /// Echte App: Konfiguration laden und Engine starten.
    pub fn new(ctx: &egui::Context) -> Self {
        let cfg = load_config();
        let workspace = cfg.workspace.clone().unwrap_or_else(default_workspace);
        // Ein schon geladenes und geprüftes Update wird vor allem anderen installiert (nie während eines Laufs)
        if cfg!(windows) && cfg.auto_update {
            if let Some((_, setup)) = crate::updater::pending(&crate::updater::update_dir())
                && crate::updater::launch(&setup).is_ok() {
                    std::process::exit(0);
                }
            crate::updater::cleanup(&crate::updater::update_dir());
        }
        let mut app = Self::detached(workspace, cfg.theme != ThemeMode::Hell);
        app.theme = cfg.theme;
        app.auto_update = cfg.auto_update;
        app.last_update_check = cfg.last_update_check;
        app.news = crate::neu::since(&crate::neu::parse(crate::neu::NOTES), cfg.seen_version.as_deref(),
                                     env!("CARGO_PKG_VERSION"));
        app.seen_version = cfg.seen_version;
        app.error_reports = cfg.error_reports;
        app.fraw_url = fraw_url(&cfg.fraw_url).unwrap_or_else(fraw_standard);
        app.fraw_input = app.fraw_url.clone();
        app.sync_ok = cfg.sync_ok;
        app.persist = true;
        crate::theme::apply(ctx, app.dark);
        app.connect(ctx);
        app
    }

    /// Ohne Engine, z. B. für Tests und Vorschaubilder.
    pub fn detached(workspace: PathBuf, dark: bool) -> Self {
        Self {
            model: Model::default(),
            page: Page::Live,
            dark,
            theme: if dark { ThemeMode::Dunkel } else { ThemeMode::Hell },
            workspace,
            outbox: vec![],
            engine: None,
            engine_error: None,
            textures: HashMap::new(),
            thumbs: HashMap::new(),
            inbox_requested: None,
            image_base: PathBuf::new(),
            new_term: String::new(),
            new_exception: String::new(),
            new_category: "",
            answers_since_run: 0,
            preview_page: 0,
            manual_page: false,
            persist: false,
            fonts_ready: false,
            hardware_requested: false,
            restart_engine: false,
            editor_view: editor_ui::View::default(),
            docs_all: false,
            docs_search: String::new(),
            queue: vec![],
            thumbs_requested: Default::default(),
            queue_done: false,
            open_sections: Default::default(),
            pending_after_restart: None,
            auto_update: true,
            last_update_check: 0,
            update: Default::default(),
            update_requested: false,
            news: vec![],
            seen_version: None,
            error_reports: true,
            fraw_url: fraw_standard(),
            fraw_input: fraw_standard(),
            fraw_invalid: false,
            sync_ok: None,
            import_job: None,
            toast: None,
            opened: None,
            clipboard: std::sync::Arc::new(crate::einlegen::read_clipboard),
            fehler: Default::default(),
            fehler_ids: Default::default(),
            last_fraw_flush: f64::NEG_INFINITY,
            repaint: None,
        }
    }

    pub fn with_image_base(mut self, base: PathBuf) -> Self {
        self.image_base = base;
        self
    }

    fn connect(&mut self, ctx: &egui::Context) {
        self.engine = None;
        self.model = Model::default();
        self.hardware_requested = false;
        let _ = std::fs::create_dir_all(&self.workspace);
        let c = ctx.clone();
        match Engine::spawn(&self.workspace, move || c.request_repaint()) {
            Ok(e) => {
                self.engine = Some(e);
                self.engine_error = None;
            }
            Err(e) => self.engine_error = Some(e),
        }
    }

    fn send(&mut self, cmd: serde_json::Value) {
        if let Some(e) = &mut self.engine {
            e.send(cmd.clone());
        }
        self.outbox.push(cmd);
        if self.outbox.len() > 100 {
            self.outbox.remove(0);
        }
    }

    pub fn feed(&mut self, ev: Event, now: f64) {
        self.editor_event(&ev);
        if let Event::DocDone { doc, .. } | Event::ManualApplied { doc, .. } = &ev {
            self.thumbs_requested.remove(doc); // neues Ergebnis, neue Miniatur
        }
        match &ev {
            Event::Error { bericht: Some(b), .. } => self.report_error("engine", b),
            Event::DocDone { doc, status, bericht: Some(b), .. } if status == "FEHLER" => {
                let doc = doc.clone();
                self.report_error(&doc, b);
            }
            _ => {}
        }
        if matches!(&ev, Event::Download { model, status, .. } if model == "ki_gpu" && status == "fertig") {
            self.restart_engine = true;
        }
        if matches!(ev, Event::Ready { .. })
            && let Some(cmd) = self.pending_after_restart.take() {
                self.send(cmd);
                self.model.downloads.insert("ki_gpu".into(), "läuft".into());
            }
        let refresh = matches!(ev, Event::Ready { .. } | Event::Done { .. } | Event::Stopped)
            || matches!(&ev, Event::Download { status, .. } if status == "fertig");
        self.model.apply(ev, now);
        if refresh {
            self.send(json!({"cmd": "state"}));
        }
        // Miniaturen nachladen, wenn sich der Eingang verändert hat
        let inbox = self.model.state.inbox;
        if !self.model.running && self.inbox_requested != Some(inbox)
            && self.model.version.is_some() {
            self.inbox_requested = Some(inbox);
            self.send(json!({"cmd": "inbox", "limit": 48}));
        }
    }

    fn save_config(&self) {
        if !self.persist {
            return;
        }
        if let Some(path) = config_path() {
            let _ = std::fs::create_dir_all(path.parent().unwrap());
            let cfg = Config { workspace: Some(self.workspace.clone()), theme: self.theme, auto_update: self.auto_update,
                               last_update_check: self.last_update_check, seen_version: self.seen_version.clone(),
                               error_reports: self.error_reports, fraw_url: self.fraw_url.clone(),
                               sync_ok: self.sync_ok.clone() };
            let _ = std::fs::write(path, serde_json::to_string_pretty(&cfg).unwrap_or_default());
        }
    }

    pub fn show(&mut self, ui: &mut Ui) {
        let ctx = ui.ctx().clone();
        if !self.fonts_ready {
            // Schriften wirken erst ab dem nächsten Frame, bis dahin nichts zeichnen
            crate::theme::install_fonts(&ctx);
            egui_extras::install_image_loaders(&ctx);
            crate::theme::apply(&ctx, self.dark);
            self.fonts_ready = true;
            ctx.request_repaint();
            return;
        }
        let now = ctx.input(|i| i.time);
        self.maybe_check_update(&ctx);
        self.repaint = Some(ctx.clone());
        self.maybe_flush_fraw(now);
        if self.restart_engine && self.engine.is_some() && !self.model.running {
            self.restart_engine = false;
            self.connect(&ctx);
        }
        let mut incoming = vec![];
        if let Some(e) = &self.engine {
            while let Ok(ev) = e.events.try_recv() {
                incoming.push(ev);
            }
        }
        for ev in incoming {
            if matches!(ev, Event::Phase { .. }) && !self.model.running {
                self.answers_since_run = 0;
                self.preview_page = 0;
            }
            self.feed(ev, now);
        }
        let want_dark = match self.theme {
            ThemeMode::Dunkel => true,
            ThemeMode::Hell => false,
            ThemeMode::System => ctx.system_theme().is_none_or(|t| t == egui::Theme::Dark),
        };
        if want_dark != self.dark {
            self.dark = want_dark;
            crate::theme::apply(&ctx, want_dark);
        }
        let before = self.model.shown_since;
        self.model.promote(now);
        if self.model.shown_since != before {
            self.preview_page = 0;
            self.manual_page = false;
        }
        if self.model.running || now - self.model.shown_since < self.model.shown_hold + 0.5 || !self.model.pending.is_empty() {
            ctx.request_repaint_after(std::time::Duration::from_millis(16));
        }

        let p = palette(self.dark);
        egui::Panel::left("nav")
            .exact_size(252.0)
            .resizable(false)
            .show_separator_line(false)
            .frame(Frame::NONE.fill(p.surface).inner_margin(Margin { left: 16, right: 16, top: 20, bottom: 16 }))
            .show(ui, |ui| self.sidebar(ui, &p));
        let rect = ui.max_rect();
        ui.painter().vline(rect.left() + 252.0, rect.y_range(), Stroke::new(1.0, p.line));
        egui::CentralPanel::default()
            .frame(Frame::NONE.fill(p.bg).inner_margin(Margin::symmetric(32, 0)))
            .show(ui, |ui| {
                if self.page == Page::Bearbeiten {
                    self.editor_header(ui, &p, now);
                    self.bearbeiten(ui, &p, now);
                    return;
                }
                self.topbar(ui, &p);
                self.banner(ui, &p);
                // Die Leiste sitzt ganz rechts am Fensterrand statt direkt neben dem Inhalt.
                let gutter = 32.0;
                let mut area = ui.available_rect_before_wrap();
                area.max.x += gutter;
                let mut outer = ui.new_child(egui::UiBuilder::new().max_rect(area));
                outer.spacing_mut().scroll.bar_outer_margin = 6.0;
                egui::ScrollArea::vertical().auto_shrink([false, false]).show(&mut outer, |ui| {
                    ui.set_max_width(ui.available_width() - gutter);
                    ui.add_space(24.0);
                    match self.page {
                        Page::Live => self.live(ui, &p, now),
                        Page::Fragen => self.fragen(ui, &p),
                        Page::Begriffe => self.begriffe(ui, &p),
                        Page::Pruefliste => self.pruefliste(ui, &p),
                        Page::Einstellungen => self.einstellungen(ui, &p),
                        Page::Bearbeiten => {}
                    }
                    ui.add_space(32.0);
                });
            });
        self.drop_zone(&ctx, &p, now);
    }

    /// Dateien aus dem Explorer aufs Fenster ziehen: Hinweis beim Darüberhalten, Kopieren im Hintergrund,
    /// danach eine kurze Meldung. Große Scans blockieren so nicht die Oberfläche.
    fn drop_zone(&mut self, ctx: &egui::Context, p: &Palette, now: f64) {
        let (hovering, dropped) = ctx.input(|i| {
            (!i.raw.hovered_files.is_empty(),
             i.raw.dropped_files.iter().map(|f| f.path().to_path_buf()).collect::<Vec<_>>())
        });
        if !dropped.is_empty() {
            self.start_import(ctx, move |eingang, formats| {
                crate::einlegen::summary(&crate::einlegen::import(eingang, &dropped, formats))
            });
        }
        // Strg+V außerhalb von Textfeldern: Bildschirmfotos, unter Linux auch kopierte Dateien (als Pfade im Text)
        if !ctx.egui_wants_keyboard_input() {
            let pasted = ctx.input(|i| i.events.iter().find_map(|e| match e {
                egui::Event::PasteImage(img) => Some(crate::einlegen::Clip::Image((**img).clone())),
                egui::Event::Paste(text) => crate::einlegen::paths_in_text(text).map(crate::einlegen::Clip::Files),
                _ => None,
            }));
            if let Some(clip) = pasted {
                self.start_import(ctx, move |eingang, formats| paste(eingang, formats, clip));
            }
        }
        if let Some(text) = self.import_job.as_ref().and_then(|j| j.lock().unwrap().take()) {
            self.import_job = None;
            self.toast = Some((text, now));
        }
        if hovering {
            let screen = ctx.content_rect();
            let n = ctx.input(|i| i.raw.hovered_files.len());
            egui::Area::new(egui::Id::unique("ablegen")).order(egui::Order::Foreground).fixed_pos(screen.min)
                .interactable(false).show(ctx, |ui| {
                    let (r, _) = ui.allocate_exact_size(screen.size(), Sense::hover());
                    ui.painter().rect_filled(r, CornerRadius::ZERO, p.bg.gamma_multiply(0.94));
                    // Die Zone: ein Feld mit gestrichelter Kante in der Mitte, wie ein Ablagefach
                    let zone = Rect::from_center_size(r.center(), vec2(r.width().min(560.0) - 64.0, 300.0));
                    ui.painter().rect_filled(zone, CornerRadius::ZERO, p.surface);
                    let corners = [zone.left_top(), zone.right_top(), zone.right_bottom(), zone.left_bottom(), zone.left_top()];
                    for w in corners.windows(2) {
                        ui.painter().extend(egui::Shape::dashed_line(&[w[0], w[1]], Stroke::new(2.0, p.live), 10.0, 6.0));
                    }
                    let icon = Rect::from_center_size(zone.center() - vec2(0.0, 52.0), vec2(56.0, 56.0));
                    ui.put(icon, egui::Image::new(egui::include_image!("../assets/icons/file-down.svg")).tint(p.live)
                        .fit_to_exact_size(icon.size()));
                    let mut inner = ui.new_child(egui::UiBuilder::new()
                        .max_rect(Rect::from_min_max(pos2(zone.left() + 24.0, icon.bottom() + 20.0), zone.right_bottom()))
                        .layout(Layout::top_down(Align::Center)));
                    let what = match n {
                        0 | 1 => "Hier ablegen, um sie in den Eingang zu legen".to_string(),
                        n => format!("{n} Dateien hier ablegen, um sie in den Eingang zu legen"),
                    };
                    inner.add(egui::Label::new(RichText::new(what).font(strong(20.0)).color(p.text1)).wrap());
                    inner.add_space(8.0);
                    inner.label(RichText::new("Die Originale bleiben, wo sie sind.").font(sans(15.0)).color(p.text2));
                });
            ctx.request_repaint();
        }
        let Some((text, since)) = self.toast.clone() else { return };
        if now - since > 10.0 {
            self.toast = None;
            return;
        }
        let screen = ctx.content_rect();
        egui::Area::new(egui::Id::unique("meldung")).order(egui::Order::Foreground)
            .anchor(egui::Align2::CENTER_BOTTOM, vec2(126.0, -24.0)).show(ctx, |ui| {
                Frame::NONE.fill(p.surface).stroke(Stroke::new(1.0, p.line_strong)).corner_radius(6)
                    .inner_margin(Margin::symmetric(16, 12)).show(ui, |ui| {
                        let w = (screen.width() - 252.0 - 96.0).clamp(240.0, 640.0);
                        ui.set_width(w);
                        ui.horizontal(|ui| {
                            if self.import_job.is_some() {
                                ui.add(egui::Spinner::new().size(14.0).color(p.text3));
                            }
                            ui.vertical(|ui| {
                                ui.set_max_width(w - 96.0);
                                ui.add(egui::Label::new(RichText::new(&text).font(sans(14.0)).color(p.text1)).wrap());
                            });
                            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                                if self.import_job.is_none() && link(ui, p, "Schließen").clicked() {
                                    self.toast = None;
                                }
                            });
                        });
                    });
            });
        if self.toast.is_some() {
            ctx.request_repaint_after(std::time::Duration::from_millis(500));
        }
    }

    // ------------------------------------------------------------------ Seitenleiste

    fn sidebar(&mut self, ui: &mut Ui, p: &Palette) {
        // Wortmarke: Schrift aus dem Balken ausgespart, eingefärbt in der Textfarbe, passt so zu Hell und Dunkel
        ui.add(egui::Image::new(egui::include_image!("../assets/wortmarke.svg")).tint(p.text1)
            .fit_to_exact_size(vec2(150.0, 48.0)).alt_text("Tacita"));
        ui.add_space(24.0);
        let fragen = self.model.open_questions();
        let pruef = self.model.review_docs().len();
        let items = [
            (Page::Live, icon!("activity"), "Live", None),
            (Page::Fragen, icon!("message-circle-question-mark"), "Rückfragen", Some(fragen)),
            (Page::Begriffe, icon!("tags"), "Begriffe", None),
            (Page::Pruefliste, icon!("files"), "Dokumente", Some(pruef)),
        ];
        for (page, icon, label, count) in items {
            self.nav_item(ui, p, page, icon, label, count);
        }
        ui.with_layout(Layout::bottom_up(Align::Min), |ui| self.settings_button(ui, p));
    }

    /// Zahnrad statt ausgeschriebenem Wort, mit Tooltip und Namen für Bildschirmleser.
    fn settings_button(&mut self, ui: &mut Ui, p: &Palette) {
        let active = self.page == Page::Einstellungen;
        let (rect, resp) = ui.allocate_exact_size(vec2(36.0, 36.0), Sense::click());
        if resp.hovered() || active {
            ui.painter().rect_filled(rect, CornerRadius::same(4), p.surface2);
        }
        let color = if resp.hovered() || active { p.text1 } else { p.text2 };
        egui::Image::new(egui::include_image!("../assets/icons/settings.svg")).tint(color)
            .paint_at(ui, rect.shrink(8.0));
        resp.widget_info(|| egui::WidgetInfo::selected(egui::Role::Button, true, active, "Einstellungen"));
        if resp.on_hover_text("Einstellungen").clicked() {
            self.page = Page::Einstellungen;
        }
    }

    fn nav_item(&mut self, ui: &mut Ui, p: &Palette, page: Page, icon: egui::ImageSource<'static>, label: &str,
                count: Option<usize>) {
        let active = self.page == page;
        let (rect, resp) = ui.allocate_exact_size(vec2(ui.available_width(), 36.0), Sense::click());
        if resp.hovered() && !active {
            ui.painter().rect_filled(rect, CornerRadius::same(4), p.surface2);
        }
        if active {
            ui.painter().rect_filled(Rect::from_min_size(rect.min + vec2(-16.0, 6.0), vec2(2.0, 24.0)),
                                     CornerRadius::ZERO, p.text1);
        }
        let color = if active { p.text1 } else { p.text2 };
        let font = if active { strong(15.0) } else { sans(15.0) };
        egui::Image::new(icon).tint(if active { p.text1 } else { p.text3 })
            .paint_at(ui, Rect::from_center_size(rect.left_center() + vec2(17.0, 0.0), vec2(17.0, 17.0)));
        ui.painter().text(rect.left_center() + vec2(36.0, 0.0), egui::Align2::LEFT_CENTER, label, font, color);
        if let Some(n) = count.filter(|n| *n > 0) {
            ui.painter().text(rect.right_center() - vec2(8.0, 0.0), egui::Align2::RIGHT_CENTER, thousands(n),
                              sans(13.0), p.text3);
        }
        resp.widget_info(|| egui::WidgetInfo::selected(egui::Role::Tab, true, active, label));
        if resp.clicked() {
            self.page = page;
        }
        ui.add_space(2.0);
    }

    // ------------------------------------------------------------------ Kopfzeile

    fn topbar(&mut self, ui: &mut Ui, p: &Palette) {
        let title = match self.page {
            Page::Live => "Live",
            Page::Fragen => "Rückfragen",
            Page::Begriffe => "Begriffe",
            Page::Pruefliste => "Dokumente",
            Page::Einstellungen => "Einstellungen",
            Page::Bearbeiten => "Bearbeiten",
        };
        let (rect, _) = ui.allocate_exact_size(vec2(ui.available_width(), 64.0), Sense::hover());
        ui.painter().text(rect.left_center(), egui::Align2::LEFT_CENTER, title, strong(24.0), p.text1);
        ui.painter().hline(rect.x_range(), rect.bottom(), Stroke::new(1.0, p.line));
        // Während eines Laufs füllt sich die Linie unter der Kopfzeile, auf jeder Seite
        let now = ui.input(|i| i.time);
        let headline = self.model.headline(now, local_minutes());
        if let Some((_, frac)) = &headline {
            let bar = Rect::from_min_size(pos2(rect.left(), rect.bottom() - 1.0), vec2(rect.width() * frac, 3.0));
            ui.painter().rect_filled(bar, CornerRadius::ZERO, p.live);
        }
        let mut child = ui.new_child(egui::UiBuilder::new().max_rect(rect).layout(Layout::right_to_left(Align::Center)));
        if self.model.running && self.model.stopping {
            child.add_enabled_ui(false, |ui| secondary(ui, p, "Hält an …"))
                .inner
                .on_disabled_hover_text("Die gerade bearbeiteten Dokumente werden noch fertig, das dauert nur Sekunden");
            child.add_space(12.0);
            child.add(egui::Spinner::new().size(14.0).color(p.text2));
        } else if self.model.running {
            if secondary_icon(&mut child, p, icon!("pause"), "Anhalten").clicked() {
                self.model.stopping = true;
                self.send(json!({"cmd": "stop"}));
            }
            child.add_space(12.0);
            match headline {
                Some((text, _)) => {
                    // Live zeigt den Fortschritt groß, dort reicht der Balken
                    if self.page != Page::Live {
                        child.add(egui::Label::new(RichText::new(text).font(sans(14.0)).color(p.text2)).truncate());
                    }
                    child.add(egui::Spinner::new().size(14.0).color(p.live));
                }
                None => live_dot(&mut child, p, "läuft"),
            }
        } else {
            let label = if self.answers_since_run > 0 { "Antworten anwenden" } else { "Schwärzen starten" };
            let ready = self.model.state.ki_ready;
            let resp = child.add_enabled_ui(ready, |ui| primary_icon(ui, p, icon!("play"), label)).inner;
            if resp.on_disabled_hover_text("Zuerst die KI-Modelle laden (Live-Seite)").clicked() {
                self.send(json!({"cmd": "start"}));
                self.page = Page::Live;
            }
            child.add_space(8.0);
            self.turbo_toggle(&mut child, p);
        }
        child.add_space(8.0);
        if editor_ui::text_icon_button(&mut child, p, egui::include_image!("../assets/icons/folder-open.svg"),
                                       "Eingang öffnen", "Den Ordner öffnen, aus dem Tacita die Dokumente nimmt").clicked() {
            self.open_inbox();
        }
        child.add_space(4.0);
        if editor_ui::text_icon_button(&mut child, p, egui::include_image!("../assets/icons/clipboard-paste.svg"),
                                       "Einfügen", "Bildschirmfoto oder kopierte Dateien in den Eingang legen (Strg+V)")
            .clicked() {
            let ctx = child.ctx().clone();
            self.paste_from_clipboard(&ctx);
        }
    }

    /// Kopiert im Hintergrund in den Eingang, große Scans blockieren so nicht die Oberfläche. Läuft schon ein
    /// Import, wird nichts Neues angenommen.
    fn start_import(&mut self, ctx: &egui::Context,
                    work: impl FnOnce(&std::path::Path, &[String]) -> String + Send + 'static) {
        if self.import_job.is_some() {
            return;
        }
        let job = std::sync::Arc::new(std::sync::Mutex::new(None));
        let (eingang, formats, out) = (self.workspace.join("Eingang"), self.model.formats.clone(), job.clone());
        let repaint = ctx.clone();
        std::thread::spawn(move || {
            *out.lock().unwrap() = Some(work(&eingang, &formats));
            repaint.request_repaint();
        });
        self.import_job = Some(job);
        self.toast = Some(("Wird in den Eingang gelegt".into(), f64::INFINITY));
    }

    fn paste_from_clipboard(&mut self, ctx: &egui::Context) {
        let read = self.clipboard.clone();
        self.start_import(ctx, move |eingang, formats| paste(eingang, formats, read()));
    }

    fn open_inbox(&mut self) {
        let eingang = self.workspace.join("Eingang");
        let _ = std::fs::create_dir_all(&eingang);
        if self.persist {
            let _ = open::that(&eingang);
        }
        self.opened = Some(eingang);
    }

    /// Turbo: alle Kerne, nur ein KI-Modell, Sprachmodell nur zum Gegenlesen. Überlagert die Einstellungen nur.
    fn turbo_toggle(&mut self, ui: &mut Ui, p: &Palette) {
        let on = self.option_str("turbo") == "true";
        // An: gleiche Form wie die anderen Knöpfe, aber kräftiger Rand und heller Grund, damit er sich vom
        // Startknopf abhebt und trotzdem ruhig bleibt
        let text = RichText::new(if on { "Turbo an" } else { "Turbo" }).font(strong(14.0)).color(p.text1);
        let img = egui::Image::new(icon!("zap")).tint(if on { p.text1 } else { p.text2 }).fit_to_exact_size(vec2(16.0, 16.0));
        let btn = egui::Button::image_and_text(img, text).fill(if on { p.surface2 } else { p.surface })
            .stroke(Stroke::new(if on { 2.0 } else { 1.0 }, if on { p.text1 } else { p.field_border }))
            .corner_radius(6).min_size(vec2(0.0, 40.0));
        let r = ui.add(btn).on_hover_text(
            "Schneller: alle Prozessorkerne, nur ein KI-Modell, das Sprachmodell liest nur zweifelhafte Stellen gegen \
             statt jede Seite. Findet etwas weniger.");
        if r.clicked() {
            self.set_option("turbo", json!(!on));
        }
    }

    /// Fehler an fraw melden (wenn erlaubt). Das Ergebnis erscheint unter der Fehlermeldung: Code und Vorfall oder,
    /// ohne Zustellung, der feste Offline-Code. Gesendet wird im Hintergrund, die Warteschlange liegt auf der Platte.
    fn report_error(&mut self, key: &str, bericht: &serde_json::Value) {
        if !self.error_reports {
            return;
        }
        let Some(report) = crate::fraw::report_from(bericht, unix_now()) else { return };
        let mut fehler = self.fehler.lock().unwrap();
        let (Some(api_key), true) = (crate::fraw::KEY, self.persist) else {
            fehler.insert(key.to_string(), crate::fraw::Outcome::NotReported);  // Test- oder Entwicklungsbuild
            return;
        };
        fehler.insert(key.to_string(), crate::fraw::Outcome::Sending);
        drop(fehler);
        self.fehler_ids.lock().unwrap().insert(report.report_id.clone(), key.to_string());
        crate::fraw::enqueue(&crate::fraw::queue_path(), report, unix_now());
        self.flush_fraw(api_key);
    }

    /// Wartende Berichte zustellen: beim Start und danach alle 15 Minuten, falls etwas liegen geblieben ist.
    fn maybe_flush_fraw(&mut self, now: f64) {
        let Some(api_key) = crate::fraw::KEY else { return };
        if !self.persist || !self.error_reports || now - self.last_fraw_flush < 900.0 {
            return;
        }
        self.last_fraw_flush = now;
        if !crate::fraw::load(&crate::fraw::queue_path()).is_empty() {
            self.flush_fraw(api_key);
        }
    }

    fn flush_fraw(&self, api_key: &'static str) {
        let (fehler, ids, url, ctx) = (self.fehler.clone(), self.fehler_ids.clone(), self.fraw_url.clone(),
                                       self.repaint.clone());
        std::thread::spawn(move || {
            for (rid, outcome) in crate::fraw::deliver(&crate::fraw::queue_path(), &url, api_key) {
                if let Some(key) = ids.lock().unwrap().get(&rid) {
                    fehler.lock().unwrap().insert(key.clone(), outcome);
                }
            }
            if let Some(ctx) = ctx {
                ctx.request_repaint();
            }
        });
    }

    /// Zeile unter einer Fehlermeldung: »Fehler K7QM-XRT · Vorfall 7QK3M2-X4TD« bzw. der Offline-Code
    fn error_code_line(&self, ui: &mut Ui, p: &Palette, key: &str) {
        if let Some(outcome) = self.fehler.lock().unwrap().get(key) {
            ui.label(RichText::new(outcome.line()).font(sans(13.0)).color(p.text3));
        }
    }

    fn update_busy(&self) -> bool {
        matches!(*self.update.lock().unwrap(), crate::updater::Status::Checking
                 | crate::updater::Status::Downloading(_) | crate::updater::Status::Ready { .. })
    }

    /// Einmal täglich oder auf Knopfdruck im Hintergrund nach einem neuen Release fragen und es laden (nur echte
    /// App, nie in Tests).
    fn maybe_check_update(&mut self, ctx: &egui::Context) {
        if !self.persist {
            return;
        }
        let daily = self.auto_update && unix_now() >= self.last_update_check + 24 * 3600;
        if !(daily || self.update_requested) || self.update_busy() {
            self.update_requested = false;
            return;
        }
        self.update_requested = false;
        self.last_update_check = unix_now();
        self.save_config();
        let state = self.update.clone();
        let ctx = ctx.clone();
        *state.lock().unwrap() = crate::updater::Status::Checking;
        std::thread::spawn(move || {
            use crate::updater::{Status, check, download, update_dir};
            let set = |s: Status| {
                *state.lock().unwrap() = s;
                ctx.request_repaint();
            };
            match check() {
                Ok(None) => set(Status::Current),
                Ok(Some(rel)) if cfg!(windows) => {
                    set(Status::Downloading(0.0));
                    let st = state.clone();
                    let c2 = ctx.clone();
                    match download(&rel, &update_dir(), move |f| {
                        *st.lock().unwrap() = Status::Downloading(f);
                        c2.request_repaint();
                    }) {
                        Ok(path) => set(Status::Ready { version: rel.version, path }),
                        Err(e) => set(Status::Error(e)),
                    }
                }
                Ok(Some(rel)) => set(Status::Available { version: rel.version }),
                Err(e) if e.starts_with("NOSHA:") => set(Status::Available { version: e[6..].to_string() }),
                Err(e) => set(Status::Error(e)),
            }
        });
    }

    fn install_update_now(&mut self, path: &Path) {
        self.engine = None; // wartet, bis die Engine beendet ist, sonst sperrt Windows ihre Dateien
        if crate::updater::launch(path).is_ok() {
            std::process::exit(0);
        }
    }

    fn update_banner(&mut self, ui: &mut Ui, p: &Palette) {
        let status = self.update.lock().unwrap().clone();
        let (text, action): (String, Option<&str>) = match &status {
            // Beim Start installiert nur die Automatik, eine Handsuche bei abgeschalteter Automatik nicht
            crate::updater::Status::Ready { version, .. } if self.auto_update =>
                (format!("Tacita {version} ist bereit. Ohne Klick wird beim nächsten Start aktualisiert."),
                 Some("Update installieren und neu starten")),
            crate::updater::Status::Ready { version, .. } =>
                (format!("Tacita {version} ist bereit."), Some("Update installieren und neu starten")),
            crate::updater::Status::Available { version } =>
                (format!("Tacita {version} ist erschienen."), Some("Zur Download-Seite")),
            _ => return,
        };
        ui.add_space(16.0);
        Frame::NONE.fill(p.surface).stroke(Stroke::new(1.0, p.line)).corner_radius(6)
            .inner_margin(Margin::symmetric(16, 12)).show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.horizontal(|ui| {
                    let (r, _) = ui.allocate_exact_size(vec2(3.0, 20.0), Sense::hover());
                    ui.painter().rect_filled(r, CornerRadius::ZERO, p.live);
                    ui.label(RichText::new(text).color(p.text1));
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        let Some(label) = action else { return };
                        let busy = self.model.running;
                        let resp = ui.add_enabled_ui(!busy || label != "Update installieren und neu starten",
                                                     |ui| primary_icon(ui, p, icon!("download"), label)).inner;
                        if resp.on_disabled_hover_text("Nach dem laufenden Durchgang").clicked() {
                            match &status {
                                crate::updater::Status::Ready { path, .. } => self.install_update_now(&path.clone()),
                                _ => {
                                    let _ = open::that(crate::updater::SEITE);
                                }
                            }
                        }
                    });
                });
            });
    }

    /// Neuigkeiten nach einem Update, einmal, bis »Ausblenden«. Gleiche Karte wie das Update-Banner.
    fn news_card(&mut self, ui: &mut Ui, p: &Palette) {
        if self.news.is_empty() {
            return;
        }
        let title = match self.news.as_slice() {
            [one] => format!("Neu in Tacita {}", one.version),
            _ => "Neu seit dem letzten Update".to_string(),
        };
        let several = self.news.len() > 1;
        let news = self.news.clone();
        let mut hide = false;
        ui.add_space(16.0);
        Frame::NONE.fill(p.surface).stroke(Stroke::new(1.0, p.line)).corner_radius(6)
            .inner_margin(Margin::symmetric(16, 12)).show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.horizontal(|ui| {
                    let (r, _) = ui.allocate_exact_size(vec2(3.0, 20.0), Sense::hover());
                    ui.painter().rect_filled(r, CornerRadius::ZERO, p.live);
                    ui.label(RichText::new(title).font(strong(14.0)).color(p.text1));
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        hide = secondary(ui, p, "Ausblenden").clicked();
                    });
                });
                for release in &news {
                    if several {
                        ui.add_space(8.0);
                        ui.label(RichText::new(format!("Version {}", release.version)).font(strong(13.0)).color(p.text2));
                    }
                    for item in &release.items {
                        ui.add_space(4.0);
                        ui.horizontal_top(|ui| {
                            ui.add_space(11.0);
                            ui.label(RichText::new("·").font(sans(14.0)).color(p.text3));
                            ui.add(egui::Label::new(RichText::new(item).font(sans(14.0)).color(p.text1)).wrap());
                        });
                    }
                }
            });
        if hide {
            self.news.clear();
            self.seen_version = Some(env!("CARGO_PKG_VERSION").to_string());
            self.save_config();
        }
    }

    fn banner(&mut self, ui: &mut Ui, p: &Palette) {
        self.update_banner(ui, p);
        self.news_card(ui, p);
        self.sync_card(ui, p);
        let msg = self.engine_error.clone().or_else(|| self.model.error.clone());
        let Some(msg) = msg else { return };
        ui.add_space(16.0);
        Frame::NONE.fill(p.surface).stroke(Stroke::new(1.0, p.line)).corner_radius(6)
            .inner_margin(Margin::symmetric(16, 12)).show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.horizontal(|ui| {
                    let (r, _) = ui.allocate_exact_size(vec2(3.0, 20.0), Sense::hover());
                    ui.painter().rect_filled(r, CornerRadius::ZERO, p.err);
                    // Platz für den Knopf rechts lassen, sonst bricht ein langer Text nicht um und läuft aus dem Fenster
                    let text_w = (ui.available_width() - 170.0).max(120.0);
                    ui.vertical(|ui| {
                        ui.set_max_width(text_w);
                        ui.add(egui::Label::new(RichText::new(msg).color(p.text1)).wrap());
                        self.error_code_line(ui, p, "engine");
                    });
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if secondary_icon(ui, p, icon!("rotate-ccw"), "Engine neu starten").clicked() {
                            let ctx = ui.ctx().clone();
                            self.connect(&ctx);
                        }
                    });
                });
            });
    }

    /// Nur ein Hinweis, der Ordner bleibt, wo er ist: Manche Praxen synchronisieren bewusst.
    fn sync_card(&mut self, ui: &mut Ui, p: &Palette) {
        let Some(service) = sync_service(&self.workspace) else { return };
        if self.sync_ok.as_ref() == Some(&self.workspace) {
            return;
        }
        ui.add_space(16.0);
        Frame::NONE.fill(p.surface).stroke(Stroke::new(1.0, p.line)).corner_radius(6)
            .inner_margin(Margin::symmetric(16, 12)).show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.horizontal(|ui| {
                    let (r, _) = ui.allocate_exact_size(vec2(3.0, 20.0), Sense::hover());
                    ui.painter().rect_filled(r, CornerRadius::ZERO, p.warn);
                    let text_w = (ui.available_width() - 330.0).max(120.0);
                    ui.vertical(|ui| {
                        ui.set_max_width(text_w);
                        ui.add(egui::Label::new(RichText::new(sync_warning(service)).color(p.text1)).wrap());
                    });
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if link(ui, p, "Verstanden").clicked() {
                            self.sync_ok = Some(self.workspace.clone());
                            self.save_config();
                        }
                        if secondary_icon(ui, p, icon!("folder-input"), "Anderen Ordner wählen").clicked() {
                            self.pick_workspace(ui.ctx());
                        }
                    });
                });
            });
    }

    fn pick_workspace(&mut self, ctx: &egui::Context) {
        if let Some(dir) = rfd::FileDialog::new().set_directory(&self.workspace).pick_folder() {
            self.workspace = dir;
            self.save_config();
            let ctx = ctx.clone();
            self.connect(&ctx);
        }
    }

    // ------------------------------------------------------------------ Live

    /// Ersteinrichtung: das KI-Modell kommt nicht im Setup mit, sondern einmalig aus dem Internet.
    fn setup_card(&mut self, ui: &mut Ui, p: &Palette) {
        let mut missing = self.model.state.ki_missing.clone();
        if missing.is_empty() {
            let m = self.option_str("ki_modell");
            missing.push(if m.is_empty() { "urchade/gliner_multi_pii-v1".to_string() } else { m });
        }
        let names = missing.iter().map(|m| model_name(m)).collect::<Vec<_>>().join(" und ");
        let label = match self.model.state.ki_missing_mb {
            0 => format!("{names} herunterladen"),
            mb => format!("{names} herunterladen ({})", size_label(mb as f64)),
        };
        Frame::NONE.fill(p.surface).stroke(Stroke::new(1.0, p.line)).corner_radius(6)
            .inner_margin(Margin::same(24)).show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.label(RichText::new("Einmalig einrichten").font(strong(13.0)).color(p.text2));
                ui.add_space(4.0);
                ui.label(RichText::new("KI-Modelle fehlen noch").font(strong(24.0)).color(p.text1));
                ui.add_space(8.0);
                ui.add(egui::Label::new(RichText::new(
                    "Tacita erkennt Namen und Einrichtungen mit zwei KI-Modellen.").font(sans(15.0)).color(p.text2)).wrap());
                ui.add_space(16.0);
                let running = missing.iter().any(|m| self.model.downloads.get(m).map(String::as_str) == Some("läuft"));
                if running {
                    ui.horizontal(|ui| {
                        ui.add(egui::Spinner::new());
                        ui.label(RichText::new("Wird geladen, das dauert je nach Leitung einige Minuten")
                            .font(sans(14.0)).color(p.text2));
                    });
                } else if primary(ui, p, &label).clicked() {
                    for m in missing {
                        self.send(json!({"cmd": "download_model", "model": m}));
                        self.model.downloads.insert(m, "läuft".into());
                    }
                }
            });
        ui.add_space(24.0);
    }

    fn live(&mut self, ui: &mut Ui, p: &Palette, now: f64) {
        if !self.model.state.ki_ready {
            self.setup_card(ui, p);
        }
        if self.model.running {
            self.progress(ui, p, now);
            ui.add_space(24.0);
        } else if let Some(s) = self.model.summary.clone() {
            self.summary(ui, p, &s);
            ui.add_space(24.0);
        } else if self.model.shown.is_empty() {
            self.empty_live(ui, p);
            ui.add_space(32.0);
            self.inbox_grid(ui, p);
            return;
        }
        if self.model.shown.is_empty() {
            if !self.model.running {
                ui.add_space(8.0);
                self.inbox_grid(ui, p);
            }
            return;
        }
        let shown = self.model.shown.clone();
        let avail = ui.available_width();
        let side = 260.0_f32.min(avail * 0.3);
        ui.horizontal_top(|ui| {
            ui.vertical(|ui| {
                ui.set_width(avail - side - 48.0); // Abstand plus Zwischenraum des Layouts
                let (idx, start) = if self.manual_page {
                    (self.preview_page.min(shown.len() - 1), self.model.shown_since)
                } else {
                    self.model.auto_page(now)
                };
                let idx = idx.min(shown.len() - 1);
                self.page_view(ui, p, &shown[idx], now, start);
                if shown.len() > 1 {
                    ui.add_space(8.0);
                    ui.horizontal(|ui| {
                        for (i, _) in shown.iter().enumerate() {
                            let sel = i == idx;
                            let t = RichText::new(format!("Seite {}", i + 1)).font(if sel { strong(13.0) } else { sans(13.0) })
                                .color(if sel { p.text1 } else { p.text3 });
                            if ui.add(egui::Button::new(t).frame(false)).clicked() {
                                self.preview_page = i;
                                self.manual_page = true;
                            }
                        }
                    });
                }
            });
            ui.add_space(32.0);
            ui.vertical(|ui| {
                ui.set_width(side);
                self.doc_panel(ui, p, &shown);
            });
        });
    }

    fn empty_live(&mut self, ui: &mut Ui, p: &Palette) {
        let n = self.model.state.inbox;
        ui.label(RichText::new(format!("Eingang: {} Dokumente", thousands(n))).font(strong(33.0)).color(p.text1));
        ui.add_space(12.0);
        ui.label(RichText::new(
            "Unsichere Stellen werden vorsorglich geschwärzt und unter Rückfragen gesammelt.").font(sans(16.0)).color(p.text2));
        ui.add_space(8.0);
        ui.label(RichText::new(format!("Dateien hierher ziehen, mit Strg+V einfügen oder in {} legen", self.workspace.join("Eingang").display()))
            .font(sans(13.0)).color(p.text3));
    }

    fn progress(&mut self, ui: &mut Ui, p: &Palette, now: f64) {
        // Mehrere Zeilen nur, solange wirklich mehrere Phasen gleichzeitig laufen
        if self.model.lanes.iter().filter(|l| l.done < l.total).count() > 1 {
            return self.lanes(ui, p, now);
        }
        let m = &self.model;
        let label = phase_label(m.phase.as_deref().unwrap_or(""));
        let mut right = format!("{} von {}", thousands(m.done), thousands(m.total));
        if let Some(eta) = m.eta_seconds(now) {
            right.push_str(&format!(" · noch {}", duration_label(eta)));
        }
        ui.horizontal(|ui| {
            ui.label(RichText::new(label).font(strong(15.0)).color(p.text1));
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                ui.label(RichText::new(right).font(sans(13.0)).color(p.text2));
            });
        });
        ui.add_space(8.0);
        let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 4.0), Sense::hover());
        ui.painter().rect_filled(r, CornerRadius::same(2), p.surface2);
        let frac = if m.total > 0 { m.done as f32 / m.total as f32 } else { 0.0 };
        ui.painter().rect_filled(Rect::from_min_size(r.min, vec2(r.width() * frac, 4.0)), CornerRadius::same(2), p.live);
        ui.add_space(6.0);
        let doc = m.current_doc.clone();
        if !self.status_line(ui, p, now) {
            ui.label(RichText::new(doc).font(sans(12.0)).color(p.text3));
        }
    }

    /// Woran die Engine gerade arbeitet, mit laufender Uhr: hängt ein Schritt, sieht man es an der Zeit.
    /// Gibt zurück, ob etwas gezeigt wurde.
    fn status_line(&self, ui: &mut Ui, p: &Palette, now: f64) -> bool {
        let Some((text, since)) = self.model.status_line() else { return false };
        let (text, since) = (text.to_string(), crate::model::clock(now - since));
        ui.add_space(4.0);
        ui.horizontal(|ui| {
            ui.add(egui::Spinner::new().size(16.0).color(p.live));
            ui.add_space(4.0);
            ui.label(RichText::new(text).font(strong(14.0)).color(p.text1));
            ui.label(RichText::new(format!("· {since}")).font(sans(14.0)).color(p.text3));
        });
        true
    }

    /// Mehrere Phasen gleichzeitig: eine Zeile je Phase, darunter die Wartemeldung des Sprachmodells.
    fn lanes(&mut self, ui: &mut Ui, p: &Palette, now: f64) {
        let lanes: Vec<_> = self.model.lanes.iter().filter(|l| l.done < l.total).cloned().collect();
        for (i, l) in lanes.iter().enumerate() {
            if i > 0 {
                ui.add_space(14.0);
            }
            let mut right = format!("{} von {}", thousands(l.done), thousands(l.total));
            if let Some(eta) = l.eta_seconds(now) {
                right.push_str(&format!(" · noch {}", duration_label(eta)));
            }
            ui.horizontal(|ui| {
                ui.label(RichText::new(phase_label(&l.name)).font(strong(15.0)).color(p.text1));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    ui.label(RichText::new(right).font(sans(13.0)).color(p.text2));
                });
            });
            ui.add_space(6.0);
            let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 4.0), Sense::hover());
            ui.painter().rect_filled(r, CornerRadius::same(2), p.surface2);
            let frac = if l.total > 0 { l.done as f32 / l.total as f32 } else { 0.0 };
            ui.painter().rect_filled(Rect::from_min_size(r.min, vec2(r.width() * frac, 4.0)), CornerRadius::same(2),
                                     p.live);
        }
        if self.model.status_line().is_some() {
            ui.add_space(6.0);
            self.status_line(ui, p, now);
        }
    }

    /// Startseite: die ersten Seiten der Dokumente im Eingang, neueste zuerst.
    fn inbox_grid(&mut self, ui: &mut Ui, p: &Palette) {
        if self.model.inbox.is_empty() {
            return;
        }
        let docs = self.model.inbox.clone();
        let status: HashMap<String, String> =
            self.model.state.documents.iter().map(|d| (d.doc.clone(), d.status.clone())).collect();
        ui.horizontal(|ui| {
            ui.label(RichText::new("Im Eingang").font(strong(13.0)).color(p.text2));
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                ui.label(RichText::new("neueste zuerst").font(sans(12.0)).color(p.text3));
            });
        });
        ui.add_space(12.0);
        let card_w = 140.0;
        let gap = 20.0;
        let cols = (((ui.available_width() + gap) / (card_w + gap)).floor() as usize).max(1);
        let img_h = card_w * 1.414; // A4 hoch
        for row in docs.chunks(cols) {
            ui.horizontal_top(|ui| {
                ui.spacing_mut().item_spacing.x = gap;
                for d in row {
                    let done = status.contains_key(&d.doc);
                    let (rect, resp) = ui.allocate_exact_size(vec2(card_w, img_h + 54.0),
                                                              if done { Sense::click() } else { Sense::hover() });
                    let img_rect = Rect::from_min_size(rect.min, vec2(card_w, img_h));
                    ui.painter().rect_filled(img_rect, CornerRadius::same(2), p.surface);
                    if let Some(tex) = self.thumb(ui.ctx(), &d.image) {
                        let sz = tex.size_vec2();
                        let k = (card_w / sz.x).min(img_h / sz.y);
                        let r = Rect::from_center_size(img_rect.center(), sz * k);
                        // Seiten oben bündig, so wirkt die Reihe ruhig
                        let r = r.translate(vec2(0.0, img_rect.top() - r.top()));
                        ui.painter().image(tex.id(), r, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
                    } else {
                        ui.painter().text(img_rect.center(), egui::Align2::CENTER_CENTER, "keine Vorschau",
                                          sans(12.0), p.text3);
                    }
                    let line = if resp.hovered() { p.line_strong } else { p.line };
                    ui.painter().rect_stroke(img_rect, CornerRadius::same(2), Stroke::new(1.0, line),
                                             egui::StrokeKind::Outside);
                    let name = d.doc.rsplit('/').next().unwrap_or(&d.doc).to_string();
                    let name_rect = Rect::from_min_size(pos2(rect.left(), img_rect.bottom() + 8.0), vec2(card_w, 18.0));
                    let mut name_ui = ui.new_child(egui::UiBuilder::new().max_rect(name_rect));
                    // Status als Marke auf der Miniatur, damit die Namen in einer Linie bleiben
                    if let Some(st) = status.get(&d.doc) {
                        ui.painter().circle(img_rect.right_top() + vec2(-10.0, 10.0), 4.0, status_color(p, st),
                                            Stroke::new(2.0, p.bg));
                    }
                    name_ui.add(egui::Label::new(RichText::new(&name).font(sans(13.0)).color(p.text1)).truncate());
                    let pages = if d.pages == 1 { "1 Seite".to_string() } else { format!("{} Seiten", d.pages) };
                    ui.painter().text(pos2(rect.left(), img_rect.bottom() + 34.0), egui::Align2::LEFT_TOP, pages,
                                      sans(12.0), p.text3);
                    let resp = resp.on_hover_text(if done { format!("{} · zum Bearbeiten klicken", d.doc) } else { d.doc.clone() });
                    if done && resp.clicked() {
                        self.open_editor(&d.doc);
                    }
                }
            });
            ui.add_space(16.0);
        }
        if self.model.inbox_more > 0 {
            ui.label(RichText::new(format!("und {} weitere", thousands(self.model.inbox_more)))
                .font(sans(13.0)).color(p.text3));
        }
    }

    fn summary(&mut self, ui: &mut Ui, p: &Palette, s: &crate::model::Summary) {
        let total = s.ok + s.pruefen + s.fehler;
        ui.label(RichText::new(format!("{} Dokumente fertig", thousands(total))).font(strong(33.0)).color(p.text1));
        ui.add_space(8.0);
        let mut parts = vec![format!("{} automatisch", thousands(s.ok))];
        if s.pruefen > 0 {
            parts.push(format!("{} bitte ansehen", thousands(s.pruefen)));
        }
        if s.fehler > 0 {
            parts.push(format!("{} mit Fehler", thousands(s.fehler)));
        }
        let fragen = self.model.open_questions();
        if fragen > 0 {
            parts.push(format!("{} Rückfragen", thousands(fragen)));
        }
        ui.label(RichText::new(parts.join(" · ")).font(sans(16.0)).color(p.text2));
        if self.model.stopped {
            ui.label(RichText::new("Angehalten. Ein neuer Start macht dort weiter.").color(p.text3));
        }
        for h in &s.hinweise {
            ui.label(RichText::new(h).font(sans(14.0)).color(p.text3));
        }
        ui.add_space(16.0);
        ui.horizontal(|ui| {
            if fragen > 0 && primary_icon(ui, p, icon!("message-circle-question-mark"), "Rückfragen beantworten").clicked() {
                self.page = Page::Fragen;
            }
            if s.pruefen + s.fehler > 0 && secondary_icon(ui, p, icon!("list-checks"), "Zu prüfende Dokumente").clicked() {
                self.page = Page::Pruefliste;
            }
        });
    }

    /// Der Moment: die Seite des aktuellen Dokuments, die Balken werden in Lesereihenfolge gezogen.
    fn page_view(&mut self, ui: &mut Ui, p: &Palette, pv: &PagePreview, now: f64, start: f64) {
        let Some(tex) = self.texture(ui.ctx(), &pv.image) else {
            ui.label(RichText::new("Vorschau nicht verfügbar").color(p.text3));
            return;
        };
        let size = tex.size_vec2();
        // Die Seite füllt die Spaltenbreite, lesbar wie ein Blatt auf dem Tisch. Unten wird gescrollt.
        let max_w = ui.available_width().min(980.0);
        let scale = max_w / size.x;
        let (rect, _) = ui.allocate_exact_size(size * scale, Sense::hover());
        ui.painter().image(tex.id(), rect, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
        ui.painter().rect_stroke(rect, CornerRadius::ZERO, Stroke::new(1.0, p.line), egui::StrokeKind::Outside);

        let t = now - start;
        let px = |b: &(f32, f32, f32, f32, String)| {
            Rect::from_min_max(pos2(rect.left() + b.0 * rect.width(), rect.top() + b.1 * rect.height()),
                               pos2(rect.left() + b.2 * rect.width(), rect.top() + b.3 * rect.height()))
        };
        let painter = ui.painter().with_clip_rect(rect);
        match pv.mode {
            Mode::Scan => {
                // Scanlinie von oben nach unten, darüber ein leichter Schleier: hier wurde schon gelesen
                let k = ((t % 1.6) / 1.6) as f32;
                let y = rect.top() + rect.height() * (1.0 - (1.0 - k).powi(2));
                let band = 48.0;
                let steps = 12;
                for i in 0..steps {
                    let y0 = y - band * (i + 1) as f32 / steps as f32;
                    let a = (0.16 * (1.0 - i as f32 / steps as f32) * 255.0) as u8;
                    painter.rect_filled(Rect::from_min_max(pos2(rect.left(), y0), pos2(rect.right(), y0 + band / steps as f32)),
                                        CornerRadius::ZERO, Color32::from_rgba_unmultiplied(p.live.r(), p.live.g(), p.live.b(), a));
                }
                painter.hline(rect.x_range(), y, Stroke::new(2.0, p.live));
                // Regel-Funde tauchen auf, sobald die Linie sie beim ersten Durchlauf erreicht hat
                let first_pass = t < 1.6;
                for b in &pv.rules {
                    let r = px(b);
                    if first_pass && r.center().y > y {
                        continue;
                    }
                    finding_frame(&painter, p, r, 1.0);
                }
            }
            Mode::Found => {
                // Funde erscheinen nacheinander als grüne Rahmen, sie werden erst am Ende geschwärzt
                for b in &pv.rules {
                    finding_frame(&painter, p, px(b), 1.0);
                }
                let stagger = (0.9 / pv.boxes.len().max(1) as f64).min(0.08);
                for (i, b) in pv.boxes.iter().enumerate() {
                    let k = ((t - i as f64 * stagger) / 0.22).clamp(0.0, 1.0) as f32;
                    if k <= 0.0 {
                        continue;
                    }
                    finding_frame(&painter, p, px(b).expand(4.0 * (1.0 - k)), k);
                }
            }
            Mode::Final => {
                // Textmarker: ein Strich nach dem anderen, links nach rechts, genau so groß wie im fertigen PDF
                for (b, (start, dur)) in pv.boxes.iter().zip(wipe_schedule(&pv.boxes)) {
                    let k = ((t - start) / dur).clamp(0.0, 1.0) as f32;
                    if k <= 0.0 {
                        continue;
                    }
                    let eased = if k < 0.5 { 2.0 * k * k } else { 1.0 - (-2.0 * k + 2.0).powi(2) / 2.0 };
                    let full = px(b);
                    let x1 = full.left() + full.width() * eased;
                    painter.rect_filled(Rect::from_min_max(full.min, pos2(x1, full.bottom())), CornerRadius::same(1), p.redact);
                    if k < 1.0 {
                        // die Spitze des Stifts: ein schmaler, etwas hellerer Rand an der Vorderkante
                        let tip = Rect::from_min_max(pos2((x1 - 3.0).max(full.left()), full.top()), pos2(x1, full.bottom()));
                        painter.rect_filled(tip, CornerRadius::ZERO, Color32::from_gray(48));
                    }
                }
            }
        }
    }

    fn doc_panel(&mut self, ui: &mut Ui, p: &Palette, shown: &[PagePreview]) {
        let mode = shown[0].mode;
        let what = match mode {
            Mode::Scan => "Wird gelesen",
            Mode::Found => phase_label(&shown[0].phase),
            Mode::Final => "Geschwärzt",
        };
        ui.horizontal(|ui| {
            if mode != Mode::Final {
                dot(ui, p.live);
            }
            ui.label(RichText::new(what).font(strong(13.0)).color(p.text2));
        });
        ui.add_space(4.0);
        ui.label(RichText::new(&shown[0].doc).font(strong(17.0)).color(p.text1));
        if !self.model.running && mode == Mode::Final {
            let doc = shown[0].doc.clone();
            if link(ui, p, "Dieses Dokument bearbeiten").clicked() {
                self.open_editor(&doc);
            }
        }
        if let Some(r) = self.model.recent.iter().find(|r| r.doc == shown[0].doc) {
            ui.add_space(4.0);
            status_badge(ui, p, &r.status);
        }
        ui.add_space(20.0);
        let mut labels: BTreeMap<String, usize> = BTreeMap::new();
        for pv in shown {
            for b in pv.boxes.iter().chain(&pv.rules) {
                *labels.entry(b.4.clone()).or_default() += 1;
            }
        }
        let heading = match mode {
            Mode::Scan if labels.is_empty() => String::new(),
            Mode::Scan => format!("Feste Regeln: {} Stellen", labels.values().sum::<usize>()),
            Mode::Found if labels.is_empty() => "Hier nichts Neues gefunden".to_string(),
            Mode::Found => format!("{} Stellen gefunden", labels.values().sum::<usize>()),
            Mode::Final => format!("Ersetzt durch {} Platzhalter", labels.len()),
        };
        if !heading.is_empty() {
            ui.label(RichText::new(heading).font(strong(13.0)).color(p.text2));
            ui.add_space(6.0);
        }
        for (label, n) in labels {
            let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 24.0), Sense::hover());
            let text = if mode == Mode::Final { crate::model::placeholder_text(&label) } else { category_label(&label).to_string() };
            ui.painter().text(r.left_center(), egui::Align2::LEFT_CENTER, text, sans(13.0), p.text1);
            ui.painter().text(r.right_center(), egui::Align2::RIGHT_CENTER, format!("{n}×"), sans(13.0), p.text3);
        }
        if !self.model.recent.is_empty() {
            ui.add_space(24.0);
            ui.label(RichText::new("Zuletzt").font(strong(13.0)).color(p.text2));
            ui.add_space(6.0);
            let recent: Vec<_> = self.model.recent.iter().take(8).cloned().collect();
            for r in recent {
                ui.horizontal(|ui| {
                    dot(ui, status_color(p, &r.status));
                    ui.add(egui::Label::new(RichText::new(&r.doc).font(sans(14.0)).color(p.text2)).truncate());
                });
            }
        }
    }

    // ------------------------------------------------------------------ Rückfragen

    fn fragen(&mut self, ui: &mut Ui, p: &Palette) {
        ui.label(RichText::new(
            "Diese Stellen hat die KI nicht sicher erkannt und vorerst geschwärzt.").color(p.text2));
        ui.add_space(20.0);
        let questions = self.model.state.questions.clone();
        if questions.is_empty() {
            ui.label(RichText::new("Keine offenen Rückfragen").font(strong(17.0)).color(p.text1));
            return;
        }
        hline(ui, p);
        for q in questions {
            ui.add_space(12.0);
            ui.horizontal_top(|ui| {
                let w = ui.available_width() - 300.0;
                ui.vertical(|ui| {
                    ui.set_width(w);
                    ui.label(RichText::new(&q.text).font(strong(17.0)).color(p.text1));
                    let docs = if q.docs == 1 { "in 1 Dokument".to_string() } else { format!("in {} Dokumenten", thousands(q.docs)) };
                    ui.label(RichText::new(format!("{} · {}", category_label(&q.category), docs)).font(sans(13.0)).color(p.text3));
                    if !q.context.is_empty() {
                        ui.add_space(6.0);
                        ui.label(context_job(&q.context, p));
                    }
                });
                ui.with_layout(Layout::right_to_left(Align::Min), |ui| {
                    if secondary_icon(ui, p, icon!("eye"), "Nicht schwärzen").clicked() {
                        self.answer(&q.text, &q.category, "behalten");
                    }
                    if primary_icon(ui, p, icon!("eye-off"), "Schwärzen").clicked() {
                        self.answer(&q.text, &q.category, "schwaerzen");
                    }
                });
            });
            ui.add_space(12.0);
            hline(ui, p);
        }
    }

    fn answer(&mut self, text: &str, category: &str, decision: &str) {
        self.send(json!({"cmd": "answer", "text": text, "category": category, "decision": decision}));
        self.model.state.questions.retain(|q| q.text != text);
        self.answers_since_run += 1;
    }

    // ------------------------------------------------------------------ Begriffe

    fn begriffe(&mut self, ui: &mut Ui, p: &Palette) {
        ui.label(RichText::new("Findet jeden Begriff auch mit Tipp- und Lesefehlern.").color(p.text2));
        ui.add_space(16.0);
        ui.horizontal(|ui| {
            ui.spacing_mut().interact_size.y = 40.0;
            let edit = ui.add_sized(vec2(360.0, 40.0), egui::TextEdit::singleline(&mut self.new_term)
                .hint_text("z. B. Praxis am Markt").margin(Margin::symmetric(12, 10)));
            let label = KATEGORIEN.iter().find(|k| k.0 == self.new_category).map(|k| k.1).unwrap_or("Begriff");
            let combo = egui::ComboBox::from_id_salt("kategorie").selected_text(label).width(160.0).show_ui(ui, |ui| {
                for (key, name) in KATEGORIEN {
                    ui.selectable_value(&mut self.new_category, key, name);
                }
            });
            combo.response.widget_info(|| egui::WidgetInfo::labeled(egui::Role::ComboBox, true, "Kategorie"));
            let enter = edit.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter));
            if (primary_icon(ui, p, icon!("plus"), "Begriff hinzufügen").clicked() || enter) && !self.new_term.trim().is_empty() {
                let text = self.new_term.trim().to_string();
                self.send(json!({"cmd": "add_term", "text": text, "category": self.new_category}));
                self.model.state.terms.push(crate::model::TermEntry {
                    text, category: if self.new_category.is_empty() { "BEGRIFF".into() } else { self.new_category.into() } });
                self.new_term.clear();
            }
        });
        ui.add_space(24.0);
        let terms = self.model.state.terms.clone();
        section(ui, p, &format!("Immer schwärzen ({})", terms.len()));
        for t in terms {
            row(ui, p, |ui, p| {
                ui.label(RichText::new(&t.text).font(sans(15.0)).color(p.text1));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if editor_ui::icon_button(ui, p, icon!("trash-2"), "Entfernen", false, true).clicked() {
                        self.send(json!({"cmd": "remove_term", "text": t.text}));
                        self.model.state.terms.retain(|x| x.text != t.text);
                    }
                    ui.add_space(24.0);
                    ui.label(RichText::new(category_label(&t.category)).font(sans(13.0)).color(p.text3));
                });
            });
        }
        ui.add_space(32.0);
        let exceptions = self.model.state.exceptions.clone();
        section(ui, p, &format!("Nie schwärzen ({})", exceptions.len()));
        ui.label(RichText::new("Etwa Fachbegriffe aus Ihrem Gebiet.")
            .font(sans(13.0)).color(p.text3));
        ui.add_space(8.0);
        ui.horizontal(|ui| {
            ui.spacing_mut().interact_size.y = 40.0;
            let edit = ui.add_sized(vec2(360.0, 40.0), egui::TextEdit::singleline(&mut self.new_exception)
                .hint_text("z. B. Infektiologie").margin(Margin::symmetric(12, 10)));
            let enter = edit.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter));
            if (secondary_icon(ui, p, icon!("plus"), "Nie schwärzen hinzufügen").clicked() || enter) && !self.new_exception.trim().is_empty() {
                let text = self.new_exception.trim().to_string();
                self.send(json!({"cmd": "add_exception", "text": text}));
                self.model.state.exceptions.push(text);
                self.new_exception.clear();
            }
        });
        ui.add_space(8.0);
        for e in exceptions {
            row(ui, p, |ui, p| {
                ui.label(RichText::new(&e).font(sans(15.0)).color(p.text1));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if editor_ui::icon_button(ui, p, icon!("trash-2"), "Entfernen", false, true).clicked() {
                        self.send(json!({"cmd": "remove_exception", "text": e}));
                        self.model.state.exceptions.retain(|x| x != &e);
                    }
                });
            });
        }
        let builtin = self.model.state.fachwoerter.clone();
        if !builtin.is_empty() {
            ui.add_space(32.0);
            section(ui, p, &format!("Mitgeliefert: Fachwörter ({})", builtin.len()));
            ui.label(RichText::new("Fachrichtungen, Abteilungen und Funktionen. Dazu kommen rund 89.000 Diagnosen \
                aus dem amtlichen ICD-Verzeichnis (Alpha-ID-SE des BfArM). … steht für beliebige Buchstaben.")
                .font(sans(13.0)).color(p.text3));
            ui.add_space(8.0);
            chips(ui, p, &builtin.iter().map(|w| w.replace('*', "…")).collect::<Vec<_>>());
        }
    }

    // ------------------------------------------------------------------ Bearbeiten

    // ------------------------------------------------------------------ Prüfliste

    /// Die Dokumente in der Reihenfolge der Seite: zu prüfende zuerst, dann Fehler, dann der Rest; gefiltert.
    #[doc(hidden)]
    pub fn docs_all_for_test(&mut self) {
        self.docs_all = true;
    }

    fn listed_docs(&self) -> Vec<crate::model::DocEntry> {
        let review = self.model.review_docs().len();
        let show_all = self.docs_all || review == 0;
        let needle = self.docs_search.trim().to_lowercase();
        let rank = |d: &crate::model::DocEntry| match d.status.as_str() { "PRÜFEN" => 0, "FEHLER" => 1, _ => 2 };
        let mut docs: Vec<_> = self.model.state.documents.iter().filter(|d| show_all || d.status != "OK")
            .filter(|d| needle.is_empty() || d.doc.to_lowercase().contains(&needle)).cloned().collect();
        docs.sort_by_key(|d| rank(d));
        docs
    }

    /// Raster wie in einer Fotoverwaltung: Miniatur des geschwärzten Ergebnisses, Klick öffnet den Editor, der
    /// dann mit »Fertig, weiter« durch genau diese Liste führt. Gezeichnet und geladen wird nur, was zu sehen ist.
    fn pruefliste(&mut self, ui: &mut Ui, p: &Palette) {
        if self.model.state.documents.is_empty() {
            ui.label(RichText::new("Noch keine Ergebnisse").font(strong(17.0)).color(p.text1));
            ui.label(RichText::new("Nach dem ersten Schwärzen stehen hier alle Dokumente.").color(p.text2));
            return;
        }
        let review = self.model.review_docs().len();
        let total_all = self.model.state.documents.len();
        let show_all = self.docs_all || review == 0;
        ui.horizontal(|ui| {
            let current = if show_all { "alle" } else { "pruefen" };
            let a = format!("Zu prüfen  {review}");
            let b = format!("Alle  {}", thousands(total_all));
            if let Some(v) = segmented(ui, p, &[("pruefen", a.as_str()), ("alle", b.as_str())], current) {
                self.docs_all = v == "alle";
            }
            ui.add_space(16.0);
            let resp = ui.add(egui::TextEdit::singleline(&mut self.docs_search).hint_text("Dateiname suchen")
                .desired_width(280.0).margin(vec2(10.0, 8.0)));
            ui.ctx().accesskit_node_builder(resp.id, |n| n.set_label("Dateiname suchen"));
            let docs = self.listed_docs();
            if !docs.is_empty() {
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    let label = if show_all { "Alle der Reihe nach ansehen" } else { "Prüfen starten" };
                    if primary(ui, p, label).on_hover_text("Öffnet das erste Dokument. Mit „Fertig, weiter“ geht es zum nächsten.")
                        .clicked() {
                        let queue: Vec<String> = docs.iter().filter(|d| !d.out.is_empty()).map(|d| d.doc.clone()).collect();
                        if let Some(first) = queue.first().cloned() {
                            self.queue = queue;
                            self.open_editor(&first);
                        }
                    }
                });
            }
        });
        ui.add_space(12.0);
        let hint = if review == 0 {
            "Alles ist automatisch fertig geworden. Jedes Dokument lässt sich trotzdem anklicken und nachbearbeiten."
        } else if show_all {
            "Ein Klick öffnet das Dokument im Editor. Rechtsklick öffnet Original oder Ergebnis."
        } else {
            "Hier war sich Tacita nicht ganz sicher. Ein Blick genügt meist: Dokument öffnen, bei Bedarf korrigieren, \
             „Fertig, weiter“."
        };
        if self.queue_done {
            ui.horizontal(|ui| {
                ui.add(egui::Image::new(egui::include_image!("../assets/icons/check.svg")).tint(p.ok)
                    .fit_to_exact_size(Vec2::splat(18.0)));
                ui.label(RichText::new("Alle Dokumente der Reihe sind durchgesehen.").font(strong(15.0)).color(p.text1));
            });
            ui.add_space(4.0);
        }
        ui.label(RichText::new(hint).font(sans(14.0)).color(p.text2));
        ui.add_space(16.0);
        let docs = self.listed_docs();
        if docs.is_empty() {
            ui.label(RichText::new("Kein Dokument passt zur Suche").color(p.text3));
            return;
        }
        let card_w = 150.0;
        let gap = 20.0;
        let img_h = card_w * 1.414;
        let row_h = img_h + 80.0; // Name, Grund, bei Fehlern der Fehlercode
        let cols = (((ui.available_width() + gap) / (card_w + gap)).floor() as usize).max(1);
        let visible = ui.clip_rect().expand2(vec2(0.0, row_h * 2.0)); // zwei Reihen Vorlauf in beide Richtungen
        let mut wanted = vec![];
        for row in docs.chunks(cols) {
            let (row_rect, _) = ui.allocate_exact_size(vec2(ui.available_width(), row_h), Sense::hover());
            if !visible.intersects(row_rect) {
                continue; // nur Platz, nichts zeichnen, nichts laden
            }
            for (i, d) in row.iter().enumerate() {
                let rect = Rect::from_min_size(row_rect.min + vec2(i as f32 * (card_w + gap), 0.0), vec2(card_w, row_h - 16.0));
                if !self.model.doc_thumbs.contains_key(&d.doc) && self.thumbs_requested.insert(d.doc.clone()) {
                    wanted.push(d.doc.clone());
                }
                self.doc_card(ui, p, rect, img_h, d, &docs);
            }
        }
        if !wanted.is_empty() {
            self.send(json!({"cmd": "thumbs", "docs": wanted}));
        }
    }

    fn doc_card(&mut self, ui: &mut Ui, p: &Palette, rect: Rect, img_h: f32, d: &crate::model::DocEntry,
                docs: &[crate::model::DocEntry]) {
        let editable = !d.out.is_empty();
        let resp = ui.interact(rect, ui.scope_id().with(("karte", &d.doc)), Sense::click());
        let img_rect = Rect::from_min_size(rect.min, vec2(rect.width(), img_h));
        ui.painter().rect_filled(img_rect, CornerRadius::same(2), p.surface);
        let image = self.model.doc_thumbs.get(&d.doc).map(|t| t.image.clone());
        match image.as_deref() {
            Some(path) if !path.is_empty() => {
                if let Some(tex) = self.thumb(ui.ctx(), path) {
                    let sz = tex.size_vec2();
                    let k = (img_rect.width() / sz.x).min(img_h / sz.y);
                    let r = Rect::from_center_size(img_rect.center(), sz * k);
                    let r = r.translate(vec2(0.0, img_rect.top() - r.top()));
                    ui.painter().image(tex.id(), r, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
                }
            }
            Some(_) => {
                ui.painter().text(img_rect.center(), egui::Align2::CENTER_CENTER, "keine Vorschau", sans(12.0), p.text3);
            }
            None => {
                ui.put(Rect::from_center_size(img_rect.center(), Vec2::splat(16.0)),
                       egui::Spinner::new().size(16.0).color(p.text3));
            }
        }
        let hot = resp.hovered() && editable;
        ui.painter().rect_stroke(img_rect, CornerRadius::same(2), Stroke::new(if hot { 2.0 } else { 1.0 },
                                 if hot { p.ink } else { p.line }), egui::StrokeKind::Outside);
        ui.painter().circle(img_rect.right_top() + vec2(-10.0, 10.0), 4.5, status_color(p, &d.status),
                            Stroke::new(2.0, p.bg));
        let name = d.doc.rsplit('/').next().unwrap_or(&d.doc).to_string();
        let mut text_ui = ui.new_child(egui::UiBuilder::new()
            .max_rect(Rect::from_min_size(pos2(rect.left(), img_rect.bottom() + 8.0), vec2(rect.width(), 58.0))));
        text_ui.spacing_mut().item_spacing.y = 2.0;
        text_ui.add(egui::Label::new(RichText::new(&name).font(sans(13.0)).color(p.text1)).truncate());
        let sub = match d.status.as_str() {
            "OK" => "Fertig".to_string(),
            "FEHLER" => d.reasons.first().cloned().unwrap_or_else(|| "Fehler".into()),
            _ => d.reasons.first().cloned().unwrap_or_else(|| "Bitte ansehen".into()),
        };
        text_ui.add(egui::Label::new(RichText::new(sub).font(sans(12.0)).color(p.text3)).truncate());
        if d.status == "FEHLER" {
            self.error_code_line(&mut text_ui, p, &d.doc);
        }
        let tip = if editable { format!("{}\nKlicken zum Bearbeiten", d.doc) } else { d.doc.clone() };
        let resp = resp.on_hover_text(tip);
        resp.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Button, editable, &name));
        if hot {
            ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
        }
        if resp.clicked() && editable {
            self.queue = docs.iter().filter(|x| !x.out.is_empty()).map(|x| x.doc.clone()).collect();
            self.open_editor(&d.doc);
        }
        resp.context_menu(|ui| {
            if editable && ui.button("Bearbeiten").clicked() {
                self.queue = docs.iter().filter(|x| !x.out.is_empty()).map(|x| x.doc.clone()).collect();
                self.open_editor(&d.doc);
            }
            if ui.button("Original öffnen").clicked() {
                let _ = open::that(self.workspace.join("Eingang").join(&d.doc));
            }
            if editable && ui.button("Ergebnis öffnen").clicked() {
                let _ = open::that(self.workspace.join("Ausgang").join(format!("{}.pdf", d.out)));
            }
        });
    }

    // ------------------------------------------------------------------ Einstellungen

    fn option_str(&self, key: &str) -> String {
        match self.model.state.options.get(key) {
            Some(serde_json::Value::String(v)) => v.clone(),
            Some(serde_json::Value::Bool(v)) => v.to_string(),
            // Leere Einstellungen (etwa kein Zweitmodell) kommen als null, nicht als Text "null"
            Some(serde_json::Value::Null) | None => String::new(),
            Some(v) => v.to_string(),
        }
    }

    fn set_option(&mut self, key: &str, value: serde_json::Value) {
        self.send(json!({"cmd": "set_option", "key": key, "value": value}));
        self.model.state.options.insert(key.to_string(), value);
    }

    fn choice(&mut self, ui: &mut Ui, p: &Palette, key: &str, options: &[(&str, &str)]) {
        let current = self.option_str(key);
        if let Some(v) = segmented(ui, p, options, &current) {
            let value = match v {
                "true" => json!(true),
                "false" => json!(false),
                other => json!(other),
            };
            self.set_option(key, value);
        }
    }

    fn einstellungen(&mut self, ui: &mut Ui, p: &Palette) {
        section(ui, p, "Darstellung");
        setting_row(ui, p, "Erscheinungsbild", "", |ui| {
            let current = match self.theme {
                ThemeMode::Dunkel => "dunkel",
                ThemeMode::Hell => "hell",
                ThemeMode::System => "system",
            };
            if let Some(v) = segmented(ui, p, &[("dunkel", "Dunkel"), ("hell", "Hell"), ("system", "Wie System")], current) {
                self.theme = match v {
                    "hell" => ThemeMode::Hell,
                    "system" => ThemeMode::System,
                    _ => ThemeMode::Dunkel,
                };
                self.save_config();
            }
        });

        ui.add_space(32.0);
        section(ui, p, "Arbeitsordner");
        let path = self.workspace.display().to_string();
        let desc = sync_service(&self.workspace).map(sync_warning).unwrap_or_default();
        setting_row(ui, p, &path, &desc, |ui| {
            if secondary_icon(ui, p, icon!("folder-input"), "Ordner wechseln").clicked() {
                self.pick_workspace(ui.ctx());
            }
            if secondary_icon(ui, p, icon!("folder-open"), "Im Explorer öffnen").clicked() {
                let _ = open::that(&self.workspace);
            }
        });

        ui.add_space(32.0);
        let summary = self.summary_schwaerzen();
        if self.fold(ui, p, "schwaerzen", "Was geschwärzt wird", &summary) {
            self.schwaerzen_rows(ui, p);
        }
        ui.add_space(32.0);
        let summary = ["ki_erkennung", "pruefung", "gegenlesen"].iter()
            .zip(["KI", "Gegenprüfung", "Gegenlesen"])
            .map(|(k, name)| format!("{name} {}", if matches!(self.option_str(k).as_str(), "false" | "aus") { "aus" } else { "an" }))
            .collect::<Vec<_>>().join(" · ");
        if self.fold(ui, p, "erkennung", "Erkennung", &summary) {
            self.erkennung_rows(ui, p);
        }
        ui.add_space(32.0);
        self.leistung(ui, p);
        ui.add_space(32.0);
        self.experimentell(ui, p);

        ui.add_space(32.0);
        section(ui, p, "Über");
        let engine = self.model.version.clone().unwrap_or_else(|| "nicht verbunden".into());
        ui.horizontal(|ui| {
            ui.label(RichText::new(format!("Tacita {} · Engine {}", env!("CARGO_PKG_VERSION"), engine))
                .font(sans(14.0)).color(p.text2));
            ui.add_space(8.0);
            if link(ui, p, "Was ist neu").clicked() {
                self.news = crate::neu::since(&crate::neu::parse(crate::neu::NOTES), None, env!("CARGO_PKG_VERSION"));
            }
        });
        ui.label(RichText::new("Das Schwärzen läuft vollständig auf diesem Rechner.")
            .font(sans(14.0)).color(p.text3));
        let status = self.update.lock().unwrap().clone();
        let desc = match status {
            crate::updater::Status::Checking => "Sucht gerade nach einer neuen Version".to_string(),
            crate::updater::Status::Current => "Diese Version ist aktuell".to_string(),
            crate::updater::Status::Downloading(f) => format!("Lädt die neue Version ({:.0} %)", f * 100.0),
            crate::updater::Status::Ready { version, .. } => format!("Tacita {version} ist geladen und geprüft"),
            crate::updater::Status::Available { version } => format!("Tacita {version} ist erschienen"),
            crate::updater::Status::Error(e) => format!("Suche fehlgeschlagen: {e}"),
            crate::updater::Status::Idle => "Fragt einmal täglich bei GitHub nach einer neuen Version".to_string(),
        };
        setting_row(ui, p, "Automatisch aktualisieren", &desc, |ui| {
            let current = if self.auto_update { "true" } else { "false" };
            if let Some(v) = segmented(ui, p, &[("true", "An"), ("false", "Aus")], current) {
                self.auto_update = v == "true";
                self.save_config();
            }
        });
        ui.add_space(8.0);
        let busy = self.update_busy();
        if ui.add_enabled_ui(!busy, |ui| secondary_icon(ui, p, icon!("refresh-cw"), "Nach Updates suchen")).inner.clicked() && !busy {
            self.update_requested = true;
        }
        ui.add_space(12.0);
        let fraw = egui::Image::new(egui::include_image!("../assets/fraw.svg")).tint(p.text1)
            .fit_to_exact_size(vec2(50.0, 23.0)).alt_text("fraw");
        setting_row_with(ui, p, |ui| {
            ui.with_layout(Layout::left_to_right(Align::Center), |ui| {
                ui.label(RichText::new("Anonyme Fehlerberichte senden an").font(strong(15.0)).color(p.text1));
                ui.add_space(2.0);
                ui.add(fraw);
            });
        }, "Meldet Fehlerart, Programmschritt und Version", |ui| {
            let current = if self.error_reports { "true" } else { "false" };
            if let Some(v) = segmented(ui, p, &[("true", "An"), ("false", "Aus")], current) {
                self.error_reports = v == "true";
                self.save_config();
            }
        });
        let desc = if self.fraw_invalid { "Nur https-Adressen, z. B. https://fraw.tstieh.de" } else { "" };
        let mut commit = false;
        setting_row(ui, p, "fraw-Server", desc, |ui| {
            let r = ui.add_enabled(self.error_reports, egui::TextEdit::singleline(&mut self.fraw_input)
                .desired_width(280.0).margin(Margin::symmetric(10, 8)));
            r.widget_info(|| egui::WidgetInfo::labeled(egui::Role::TextInput, true, "fraw-Server"));
            commit = r.lost_focus();
        });
        if commit {
            match fraw_url(&self.fraw_input) {
                Some(url) => {
                    self.fraw_invalid = false;
                    self.fraw_input = url.clone();
                    self.fraw_url = url;
                    self.save_config();
                }
                None => self.fraw_invalid = true,
            }
        }
    }

    /// Einklappbarer Abschnitt: Überschrift mit Pfeil, zugeklappt rechts die Kurzfassung. Gibt zurück, ob offen.
    fn fold(&mut self, ui: &mut Ui, p: &Palette, id: &str, title: &str, summary: &str) -> bool {
        let open = self.open_sections.contains(id);
        let (rect, resp) = ui.allocate_exact_size(vec2(ui.available_width(), 30.0), Sense::click());
        let hot = resp.hovered();
        let c = rect.left_center() + vec2(5.0, 0.0);
        let tri = if open {
            vec![c + vec2(-4.0, -2.5), c + vec2(4.0, -2.5), c + vec2(0.0, 3.0)]
        } else {
            vec![c + vec2(-2.5, -4.0), c + vec2(3.0, 0.0), c + vec2(-2.5, 4.0)]
        };
        ui.painter().add(egui::Shape::convex_polygon(tri, if hot { p.text1 } else { p.text2 }, Stroke::NONE));
        ui.painter().text(rect.left_center() + vec2(18.0, 0.0), egui::Align2::LEFT_CENTER, title, strong(15.0),
                          if hot { p.text1 } else { p.text2 });
        if !open && !summary.is_empty() {
            let galley = ui.painter().layout(summary.to_string(), sans(13.0), p.text3, rect.width() * 0.6);
            ui.painter().galley(pos2(rect.right() - galley.size().x, rect.center().y - galley.size().y / 2.0),
                                galley, p.text3);
        }
        resp.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Button, true, title));
        if resp.clicked() {
            if open {
                self.open_sections.remove(id);
            } else {
                self.open_sections.insert(id.to_string());
            }
        }
        hline(ui, p);
        open
    }

    fn summary_schwaerzen(&self) -> String {
        let mut parts = vec![match self.option_str("modus").as_str() {
            "zurueckhaltend" => "Zurückhaltend",
            "aggressiv" => "Aggressiv",
            _ => "Normal",
        }.to_string()];
        let kept: Vec<&str> = [("schwaerzen.personen", "Namen"), ("schwaerzen.adressen", "Adressen"),
                               ("schwaerzen.kontakt", "Kontaktdaten"), ("schwaerzen.nummern", "Kennnummern")]
            .iter().filter(|(k, _)| self.option_str(k) == "false").map(|(_, n)| *n).collect();
        let mut kept: Vec<String> = kept.into_iter().map(String::from).collect();
        if self.option_str("aerzte") == "behalten" {
            kept.push("Ärzte".into());
        }
        if self.option_str("organisationen") == "behalten" {
            kept.push("Kliniken".into());
        }
        if self.option_str("unterschriften") == "behalten" {
            kept.push("Unterschriften".into());
        }
        if self.option_str("codes") == "behalten" {
            kept.push("QR- und Strichcodes".into());
        }
        if self.option_str("datumsangaben") != "schwaerzen" {
            kept.push("Datumsangaben".into());
        }
        if !kept.is_empty() {
            parts.push(format!("bleiben: {}", kept.join(", ")));
        }
        match self.option_str("geburtsdatum").as_str() {
            "tag" => parts.push("Geburtsdatum nur Tag".into()),
            "tag_monat" => parts.push("Geburtsdatum Tag und Monat".into()),
            "aus" => parts.push("Geburtsdatum bleibt".into()),
            _ => {}
        }
        if self.option_str("telefon") == "vorwahl" {
            parts.push("Telefon mit Vorwahl".into());
        }
        parts.join(" · ")
    }

    fn schwaerzen_rows(&mut self, ui: &mut Ui, p: &Palette) {
        ui.add_space(8.0);
        ui.label(RichText::new("Änderungen gelten ab dem nächsten Lauf.").font(sans(14.0)).color(p.text3));
        setting_row(ui, p, "Modus",
                    "Wie bereitwillig unsichere KI-Funde geschwärzt werden", |ui| {
            self.choice(ui, p, "modus", &[("zurueckhaltend", "Zurückhaltend"), ("normal", "Normal"),
                                          ("aggressiv", "Aggressiv")]);
        });
        setting_row(ui, p, "Namen von Personen", "Patienten, Angehörige, Ärztinnen und Ärzte, Personal", |ui| {
            self.choice(ui, p, "schwaerzen.personen", &[("true", "Schwärzen"), ("false", "Behalten")]);
        });
        setting_row(ui, p, "Adressen und Orte", "Straßen, Postleitzahlen, Städte", |ui| {
            self.choice(ui, p, "schwaerzen.adressen", &[("true", "Schwärzen"), ("false", "Behalten")]);
        });
        setting_row(ui, p, "Kontaktdaten", "Telefon, Fax, E-Mail und Internetadressen", |ui| {
            self.choice(ui, p, "schwaerzen.kontakt", &[("true", "Schwärzen"), ("false", "Behalten")]);
        });
        if self.option_str("schwaerzen.kontakt") != "false" {
            setting_row(ui, p, "Telefonnummern", "Mit sichtbarer Vorwahl bleibt erkennbar, aus welcher Gegend sie stammt",
                        |ui| {
                self.choice(ui, p, "telefon", &[("ganz", "Ganz"), ("vorwahl", "Vorwahl behalten")]);
            });
        }
        setting_row(ui, p, "Kennnummern", "Versicherten-, Patienten-, Fall- und Rechnungsnummern, Bankverbindungen", |ui| {
            self.choice(ui, p, "schwaerzen.nummern", &[("true", "Schwärzen"), ("false", "Behalten")]);
        });
        setting_row(ui, p, "Geburtsdatum",
                    "Nur den Tag zu schwärzen lässt das Alter ablesbar, etwa TT.06.1957", |ui| {
            self.choice(ui, p, "geburtsdatum", &[("ganz", "Ganz"), ("tag", "Nur Tag"), ("tag_monat", "Tag und Monat"),
                                                 ("aus", "Behalten")]);
        });
        setting_row(ui, p, "Datumsangaben", "Behandlungs- und Befunddaten", |ui| {
            self.choice(ui, p, "datumsangaben", &[("schwaerzen", "Schwärzen"), ("behalten", "Behalten")]);
        });
        setting_row(ui, p, "Ärztinnen und Ärzte", "Mit Titel oder Rolle wie Dr. oder Oberärztin. Patienten bleiben geschwärzt", |ui| {
            self.choice(ui, p, "aerzte", &[("schwaerzen", "Schwärzen"), ("behalten", "Behalten")]);
        });
        setting_row(ui, p, "Kliniken und Praxen", "Namen von Krankenhäusern, Praxen und Laboren", |ui| {
            self.choice(ui, p, "organisationen", &[("schwaerzen", "Schwärzen"), ("behalten", "Behalten")]);
        });
        setting_row(ui, p, "Unterschriften", "Handschrift und Stempel unter dem Gruß oder neben einem Namen", |ui| {
            self.choice(ui, p, "unterschriften", &[("schwaerzen", "Schwärzen"), ("behalten", "Behalten")]);
        });
        setting_row(ui, p, "QR- und Strichcodes", "Etiketten, Medikationsplan, Überweisungen, mit der Nummer darunter", |ui| {
            self.choice(ui, p, "codes", &[("schwaerzen", "Schwärzen"), ("behalten", "Behalten")]);
        });
        setting_row(ui, p, "Seltene Erkrankungen",
                    "Diagnosen, die so selten sind, dass sie allein auf einen Menschen schließen lassen (Orphanet)", |ui| {
            self.choice(ui, p, "seltene_erkrankungen",
                        &[("sehr_selten", "Unter 1 : 1 Mio."), ("selten", "Unter 1 : 100.000"), ("aus", "Aus")]);
        });
        setting_row(ui, p, "Metadaten",
                    "Autor, Programm, Datum, versteckter Text, Kommentare, Anhänge und Foto-Daten (GPS) verschwinden aus \
                     jeder Ausgabe. Jede Seite wird neu als Bild aufgebaut.", |ui| {
            ui.horizontal(|ui| {
                ui.add(egui::Image::new(egui::include_image!("../assets/icons/check.svg")).tint(p.ok)
                    .fit_to_exact_size(Vec2::splat(16.0)));
                ui.label(RichText::new("Immer entfernt").font(sans(14.0)).color(p.text2));
            });
        });
    }

    fn erkennung_rows(&mut self, ui: &mut Ui, p: &Palette) {
        setting_row(ui, p, "KI-Erkennung", "Findet Namen und Einrichtungen, die keine Regel kennt", |ui| {
            self.choice(ui, p, "ki_erkennung", &[("true", "An"), ("false", "Aus")]);
        });
        setting_row(ui, p, "Gegenprüfung", "Liest jedes fertige Dokument noch einmal und schwärzt Reste nach", |ui| {
            self.choice(ui, p, "pruefung", &[("voll", "An"), ("aus", "Aus")]);
        });
        setting_row(ui, p, "Gegenlesen",
                    "Ein Sprachmodell prüft zweifelhafte KI-Funde im Satz", |ui| {
            self.choice(ui, p, "gegenlesen", &[("true", "An"), ("false", "Aus")]);
        });
    }

    fn leistung(&mut self, ui: &mut Ui, p: &Palette) {
        let hw_line = self.model.hardware.as_ref()
            .and_then(|h| h.get("hardware")).and_then(|h| h["summary"].as_str()).unwrap_or("").to_string();
        let turbo = if self.option_str("turbo") == "true" { "Turbo an · " } else { "" };
        if !self.fold(ui, p, "leistung", "Leistung und Modelle", &format!("{turbo}{hw_line}")) {
            return;
        }
        if !self.hardware_requested {
            self.hardware_requested = true;
            self.send(json!({"cmd": "hardware"}));
        }
        let Some(hw) = self.model.hardware.clone() else {
            ui.add_space(12.0);
            ui.label(RichText::new("Hardware wird erkannt …").font(sans(14.0)).color(p.text3));
            return;
        };
        let summary = hw.get("hardware").and_then(|h| h["summary"].as_str()).unwrap_or("").to_string();
        setting_row(ui, p, "Dieser Rechner", &summary, |ui| {
            if link(ui, p, "Hardware neu erkennen").clicked() {
                self.send(json!({"cmd": "hardware"}));
            }
        });
        ui.add_space(16.0);

        // Drei Profile nebeneinander, das empfohlene zuerst markiert, das aktive erkennbar
        let recommended = hw.get("recommended").and_then(|v| v.as_str()).unwrap_or("").to_string();
        let profiles = hw.get("profiles").and_then(|v| v.as_array()).cloned().unwrap_or_default();
        let gap = 16.0;
        // Rahmen (2 px) und Innenabstand (40 px) zählen zur Breite, sonst läuft die dritte Karte über den Rand
        let w = ((ui.available_width() - gap * 2.0) / 3.0).floor().max(200.0);
        // Höhe nach Inhalt: Grundzeilen plus Hinweise der Karte mit den meisten, Beschreibung bis zwei Zeilen
        let hints = profiles.iter().map(|p| p["hints"].as_array().map_or(0, Vec::len)).max().unwrap_or(0);
        let card_h = 212.0 + 18.0 * hints as f32;
        ui.horizontal_top(|ui| {
            ui.spacing_mut().item_spacing.x = gap;
            for prof in &profiles {
                let name = prof["name"].as_str().unwrap_or("");
                let opts = prof["options"].as_object().cloned().unwrap_or_default();
                let active = opts.iter().all(|(k, v)| self.model.state.options.get(k) == Some(v)
                    || (k == "sprachmodell.modell" && opts.get("sprachmodell.aktiv") == Some(&json!(false))));
                // Feste Kartenhöhe, Aktion in einem festen Streifen unten: alle Buttons stehen auf einer Linie
                let (card, _) = ui.allocate_exact_size(vec2(w, card_h), Sense::hover());
                ui.painter().rect(card, CornerRadius::same(6), p.surface,
                                  Stroke::new(1.0, if active { p.text2 } else { p.line }), egui::StrokeKind::Inside);
                let inner = card.shrink(20.0);
                let mut top = ui.new_child(egui::UiBuilder::new()
                    .max_rect(Rect::from_min_max(inner.min, pos2(inner.max.x, inner.max.y - 52.0)))
                    .layout(Layout::top_down(Align::Min)));
                {
                    let ui = &mut top;
                    // Die Zeile gibt es in jeder Karte, damit alle Titel auf einer Höhe stehen
                    let tag = if name == recommended { "Empfohlen für diesen Rechner" } else { " " };
                    ui.label(RichText::new(tag).font(strong(12.0)).color(p.text2));
                    ui.add_space(4.0);
                    ui.label(RichText::new(prof["title"].as_str().unwrap_or("")).font(strong(17.0)).color(p.text1));
                    ui.add_space(4.0);
                    ui.add(egui::Label::new(RichText::new(prof["description"].as_str().unwrap_or(""))
                        .font(sans(13.0)).color(p.text2)).wrap());
                    ui.add_space(8.0);
                    let n = opts.get("prozesse").and_then(|v| v.as_i64()).unwrap_or(0);
                    let llm = if opts.get("sprachmodell.aktiv") == Some(&json!(true)) {
                        format!("Sprachmodell {}", opts.get("sprachmodell.modell").and_then(|v| v.as_str()).unwrap_or(""))
                    } else {
                        "ohne Sprachmodell".into()
                    };
                    ui.label(RichText::new(format!("{n} Prozesse · {llm}")).font(sans(13.0)).color(p.text3));
                    for h in prof["hints"].as_array().into_iter().flatten() {
                        ui.add(egui::Label::new(RichText::new(h.as_str().unwrap_or("")).font(sans(13.0))
                            .color(p.text3)).wrap());
                    }
                }
                let mut bottom = ui.new_child(egui::UiBuilder::new()
                    .max_rect(Rect::from_min_max(pos2(inner.min.x, inner.max.y - 40.0), inner.max))
                    .layout(Layout::left_to_right(Align::Center)));
                {
                    let ui = &mut bottom;
                    if active {
                        dot(ui, p.ok);
                        ui.label(RichText::new("Aktiv").font(sans(14.0)).color(p.text2));
                    } else {
                        let clicked = if name == recommended {
                            primary_icon(ui, p, icon!("check"), "Profil übernehmen").clicked()
                        } else {
                            secondary_icon(ui, p, icon!("check"), "Profil übernehmen").clicked()
                        };
                        if clicked {
                            self.send(json!({"cmd": "apply_profile", "name": name}));
                            for (k, v) in &opts {
                                self.model.state.options.insert(k.clone(), v.clone());
                            }
                        }
                    }
                }
            }
        });
        ui.add_space(8.0);

        if self.option_str("turbo") == "true" {
            setting_row(ui, p, "Turbo ist an",
                        "Überschreibt Kerne, Klinik-Sprachmodell und Vollprüfung durch das Sprachmodell", |ui| {
                if secondary_icon(ui, p, icon!("zap-off"), "Turbo ausschalten").clicked() {
                    self.set_option("turbo", json!(false));
                }
            });
        }
        // KI-Erkennung: Regler von schnell nach gründlich
        self.ki_ladder(ui, p, &hw);
        self.ki_gpu(ui, p, &hw);

        // Sprachmodell
        setting_row(ui, p, "Lokales Sprachmodell",
                    "Versteht den Satzzusammenhang und findet, was Regeln und KI übersehen", |ui| {
            self.choice(ui, p, "sprachmodell.aktiv", &[("true", "An"), ("false", "Aus")]);
        });
        if self.option_str("sprachmodell.aktiv") == "true" {
            setting_row(ui, p, "Quelle", "Eigener Server für ein schon vorhandenes Ollama oder LM Studio", |ui| {
                self.choice(ui, p, "sprachmodell.quelle", &[("tacita", "In Tacita"), ("extern", "Eigener Server")]);
            });
            if self.option_str("sprachmodell.quelle") == "extern" {
                self.extern_llm(ui, p);
            } else {
                setting_row(ui, p, "Große Modelle mit Arbeitsspeicher",
                            "Lagert Teile großer MoE-Modelle in den Arbeitsspeicher aus. So laufen auch auf Karten mit \
                             8 oder 12 GB deutlich klügere Modelle, dafür langsamer", |ui| {
                    self.choice(ui, p, "sprachmodell.auslagern", &[("true", "An"), ("false", "Aus")]);
                });
                self.llm_ladder(ui, p, &hw);
            }
        }

        let cores = hw.get("hardware").and_then(|h| h["cores_logical"].as_i64()).unwrap_or(16).max(1);
        setting_row(ui, p, "Prozessorkerne", "Wie viele Dokumente gleichzeitig gelesen werden", |ui| {
            let mut n = self.model.state.options.get("prozesse").and_then(|v| v.as_i64()).unwrap_or(0).clamp(0, cores);
            let text = if n == 0 { "Automatisch".to_string() } else { format!("{n} von {cores}") };
            ui.label(RichText::new(text).font(sans(14.0)).color(p.text2));
            ui.spacing_mut().slider_width = 260.0;
            let r = ui.add(egui::Slider::new(&mut n, 0..=cores).show_value(false));
            r.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Slider, true, "Prozessorkerne"));
            if r.changed() {
                self.model.state.options.insert("prozesse".into(), json!(n));
            }
            if r.drag_stopped() || (r.changed() && !r.dragged()) {
                self.set_option("prozesse", json!(n));
            }
        });
    }

    /// Ein oder zwei KI-Modelle, als Auswahl mit Erklärung. Fehlt ein Modell, steht der Download darunter.
    fn ki_ladder(&mut self, ui: &mut Ui, p: &Palette, hw: &serde_json::Map<String, serde_json::Value>) {
        let steps: Vec<serde_json::Value> = hw.get("ki_stufen").and_then(|v| v.as_array()).cloned().unwrap_or_default();
        if steps.is_empty() {
            return;
        }
        let opt = |k: &str| self.option_str(k);
        let (modell, zweit) = (opt("ki_modell"), opt("ki_zweitmodell"));
        let matches = |s: &serde_json::Value| {
            s["options"]["ki_modell"].as_str() == Some(modell.as_str())
                && s["options"]["ki_zweitmodell"].as_str().unwrap_or("") == zweit
        };
        let found = steps.iter().position(matches);
        let idx = found.unwrap_or(steps.len() - 1);
        let step = steps[idx].clone();
        let names = step["modelle"].as_array().into_iter().flatten().filter_map(|m| m.as_str())
            .map(model_name).collect::<Vec<_>>().join(" und ");
        let desc = if found.is_none() {
            format!("Eigene Auswahl ({modell})")
        } else {
            format!("{names} · {}", step["beschreibung"].as_str().unwrap_or(""))
        };
        let labels: Vec<(String, String)> = steps.iter().map(|s| {
            let n = s["modelle"].as_array().map(|m| m.len()).unwrap_or(1);
            (s["id"].as_str().unwrap_or("").to_string(), if n > 1 { "Zwei Modelle".into() } else { "Ein Modell".into() })
        }).collect();
        let current = if found.is_some() { labels[idx].0.clone() } else { String::new() };
        setting_row(ui, p, "KI-Modelle", &desc, |ui| {
            let opts: Vec<(&str, &str)> = labels.iter().map(|(a, b)| (a.as_str(), b.as_str())).collect();
            if let Some(v) = segmented(ui, p, &opts, &current) {
                if let Some(s) = steps.iter().find(|s| s["id"] == v) {
                    let o = &s["options"];
                    self.set_option("ki_modell", o["ki_modell"].clone());
                    self.set_option("ki_zweitmodell", o["ki_zweitmodell"].clone());
                }
            }
        });
        let step = steps[idx].clone();
        if step["installed"] != json!(true) {
            let ids = |s: &serde_json::Value| -> Vec<String> {
                s["modelle"].as_array().cloned().unwrap_or_default().iter()
                    .filter_map(|m| m.as_str().map(String::from)).collect()
            };
            // Die Engine sagt, was fehlt (ältere Engines nicht: dann alles aus noch nicht geladenen Stufen)
            let missing: Vec<String> = match step["fehlt"].as_array() {
                Some(f) => f.iter().filter_map(|m| m.as_str().map(String::from)).collect(),
                None => {
                    let have: Vec<String> = steps.iter().filter(|s| s["installed"] == json!(true)).flat_map(ids).collect();
                    ids(&step).into_iter().filter(|m| !have.contains(m)).collect()
                }
            };
            let names = missing.iter().map(|m| model_name(m)).collect::<Vec<_>>();
            let what = names.join(" und ");
            let info = if names.len() > 1 { "Modelle sind noch nicht heruntergeladen und installiert." }
                       else { "Modell ist noch nicht heruntergeladen und installiert." };
            let loading = missing.iter().any(|m| self.model.downloads.get(m).map(String::as_str) == Some("läuft"));
            setting_row(ui, p, &what, info, |ui| {
                if loading {
                    ui.add(egui::Spinner::new());
                    ui.label(RichText::new("Wird heruntergeladen").font(sans(14.0)).color(p.text2));
                } else {
                    let mb = step["fehlt_mb"].as_f64().or_else(|| step["size_mb"].as_f64()).unwrap_or(0.0);
                    if secondary_icon(ui, p, icon!("download"), &format!("{what} herunterladen ({})", size_label(mb))).clicked() {
                        for m in missing {
                            self.send(json!({"cmd": "download_model", "model": m}));
                            self.model.downloads.insert(m, "läuft".into());
                        }
                    }
                }
            });
        }
    }

    /// torch austauschen: erst eine frische Engine, in der torch sicher nicht geladen ist (Windows sperrt DLLs).
    fn swap_torch(&mut self, cmd: serde_json::Value) {
        if self.engine.is_some() {
            self.pending_after_restart = Some(cmd);
            self.restart_engine = true;
        } else {
            self.send(cmd); // ohne Engine (Tests): direkt
        }
        self.model.downloads.insert("ki_gpu".into(), "läuft".into());
    }

    /// GLiNER und Klinik-Modell auf der NVIDIA-Karte. Ohne NVIDIA keine Zeile.
    fn ki_gpu(&mut self, ui: &mut Ui, p: &Palette, hw: &serde_json::Map<String, serde_json::Value>) {
        let Some(g) = hw.get("ki_gpu").cloned() else { return };
        if g["nvidia"] != json!(true) {
            return;
        }
        let status = self.model.downloads.get("ki_gpu").cloned().unwrap_or_default();
        if status == "läuft" {
            setting_row(ui, p, "KI auf der NVIDIA-Grafikkarte", "Wird heruntergeladen und installiert", |ui| {
                ui.add(egui::Spinner::new());
            });
            return;
        }
        if g["paket"] != json!(true) {
            setting_row(ui, p, "KI auf der NVIDIA-Grafikkarte", "Noch nicht heruntergeladen und installiert.", |ui| {
                if secondary_icon(ui, p, icon!("download"), "NVIDIA-Unterstützung herunterladen (≈ 2 GB)").clicked() {
                    self.swap_torch(json!({"cmd": "install_ki_gpu"}));
                }
            });
            return;
        }
        let desc = if self.option_str("ki_gpu") != "true" {
            ""
        } else if g["geraet"] == json!("cuda") {
            "Läuft auf der Grafikkarte"
        } else {
            "Bleibt beim nächsten Lauf auf dem Prozessor: das Sprachmodell braucht den Grafikspeicher"
        };
        setting_row(ui, p, "KI auf der NVIDIA-Grafikkarte", desc, |ui| {
            if link(ui, p, "NVIDIA-Unterstützung entfernen").clicked() {
                self.swap_torch(json!({"cmd": "remove_ki_gpu"}));
            }
            ui.add_space(16.0);
            self.choice(ui, p, "ki_gpu", &[("true", "An"), ("false", "Aus")]);
        });
    }

    /// Jedes Sprachmodell, das hier läuft, als eigene Zeile: was es kann, wie schnell es hier ist, ob es geladen
    /// ist. Ganz oben »Automatisch«: das beste Modell für diese Grafikkarte.
    fn llm_ladder(&mut self, ui: &mut Ui, p: &Palette, hw: &serde_json::Map<String, serde_json::Value>) {
        let current = self.option_str("sprachmodell.stufe");
        let current = if current.is_empty() || current == "null" { "auto".to_string() } else { current };
        // Das eingestellte Modell steht immer in der Liste, auch wenn es eigentlich nicht passt. Sonst zeigte die
        // Liste ein anderes Modell, als die Engine benutzt, und der Download lud das falsche.
        let steps: Vec<serde_json::Value> = hw.get("sprachstufen").and_then(|v| v.as_array()).cloned()
            .unwrap_or_default().into_iter()
            .filter(|s| s["passt"] == json!(true) || s["id"] == current.as_str() || s["installiert"] == json!(true))
            .collect();
        let recommended = hw.get("sprach_empfehlung").and_then(|v| v.as_str()).unwrap_or("").to_string();
        if steps.is_empty() {
            setting_row(ui, p, "Modell", "Für ein eingebautes Sprachmodell fehlt auf diesem Rechner der Speicher", |_| {});
            return;
        }
        let best = steps.iter().find(|s| s["id"] == recommended.as_str())
            .and_then(|s| s["name"].as_str()).map(String::from);
        let auto_desc = match &best {
            Some(n) => format!("Nimmt das beste Modell für diese Grafikkarte, hier {n}"),
            None => "Ohne passende Grafikkarte das kleinste Modell. Auf dem Prozessor dauert jede Seite lange.".into(),
        };
        setting_row(ui, p, "Automatisch wählen", &auto_desc, |ui| self.pick_llm(ui, p, "auto", &current));
        for step in &steps {
            let id = step["id"].as_str().unwrap_or("").to_string();
            let name = step["name"].as_str().unwrap_or("").to_string();
            let mut facts = vec![format!("{} GB", de_num(step["gb"].as_f64().unwrap_or(0.0)))];
            match (step["tempo"].as_str(), step["sekunden_pro_seite"].as_f64()) {
                (Some(t), Some(sek)) => facts.push(format!("läuft hier {t}, etwa {} s je Seite", seconds_label(sek))),
                (Some(t), None) => facts.push(format!("läuft hier {t}")),
                _ => facts.push("zu groß für diesen Rechner".into()),
            }
            if step["ausgelagert"] == json!(true) {
                facts.push("teils im Arbeitsspeicher".into());
            }
            if id == recommended {
                facts.push("empfohlen für diesen Rechner".into());
            }
            let mut desc = facts.join(" · ");
            if let Some(w) = step["warum"].as_str() {
                desc = format!("{desc}\n{w}");
            }
            setting_row(ui, p, &name, &desc, |ui| {
                self.pick_llm(ui, p, &id, &current);
                ui.add_space(12.0);
                self.llm_download(ui, p, step);
            });
        }
    }

    fn pick_llm(&mut self, ui: &mut Ui, p: &Palette, id: &str, current: &str) {
        if id == current {
            ui.label(RichText::new("Ausgewählt").font(strong(14.0)).color(p.text1));
        } else if secondary(ui, p, "Verwenden").clicked() {
            self.set_option("sprachmodell.stufe", json!(id));
        }
    }

    fn llm_download(&mut self, ui: &mut Ui, p: &Palette, step: &serde_json::Value) {
        let id = step["id"].as_str().unwrap_or("").to_string();
        let short = step["name"].as_str().unwrap_or("").split(" (").next().unwrap_or("").to_string();
        let status = self.model.downloads.get(&id).cloned().unwrap_or_default();
        if status == "läuft" {
            let (done, total, what) = self.model.download_progress.get(&id).cloned().unwrap_or((0, 0, String::new()));
            let frac = if total > 0 { done as f32 / total as f32 } else { 0.0 };
            ui.label(RichText::new(format!("{what} {:.0} %", frac * 100.0)).font(sans(13.0)).color(p.text2));
            ui.add(egui::ProgressBar::new(frac).desired_width(140.0).desired_height(6.0).fill(p.live));
        } else if step["installiert"] == json!(true) {
            if link(ui, p, &format!("{short} löschen")).clicked() {
                self.send(json!({"cmd": "remove_llm", "model": id}));
            }
        } else {
            let gb = step["gb"].as_f64().unwrap_or(0.0);
            if secondary_icon(ui, p, icon!("download"), &format!("{short} herunterladen ({} GB)", de_num(gb))).clicked() {
                self.send(json!({"cmd": "install_llm", "model": id}));
                self.model.downloads.insert(id.clone(), "läuft".into());
            }
        }
    }

    /// Experimentelle Funktionen: ein Hauptschalter, darunter jede Funktion einzeln, mit Kosten und Downloads.
    fn experimentell(&mut self, ui: &mut Ui, p: &Palette) {
        let an = self.option_str("experimentell.aktiv") == "true";
        let n = EXPERIMENTE.iter().filter(|(k, ..)| self.option_str(&format!("experimentell.{k}")) == "true").count();
        let summary = if an { format!("{n} von {} an", EXPERIMENTE.len()) } else { "aus".into() };
        if !self.fold(ui, p, "experimentell", "Experimentell", &summary) {
            return;
        }
        setting_row(ui, p, "Experimentelle Funktionen aktivieren",
                    "Neue Prüfungen, die mehr finden sollen, aber noch nicht lange erprobt sind. Sie kosten Zeit \
                     und schwärzen eher mehr als weniger", |ui| {
            self.choice(ui, p, "experimentell.aktiv", &[("true", "An"), ("false", "Aus")]);
        });
        if !an {
            return;
        }
        let zusatz = self.model.hardware.as_ref().and_then(|h| h.get("zusatz")).cloned().unwrap_or_default();
        let eigenes = self.option_str("sprachmodell.quelle") != "extern";
        for &(key, title, desc) in EXPERIMENTE {
            let opt = format!("experimentell.{key}");
            let mut desc = desc.to_string();
            if eigenes && key == "seitenbild" && zusatz.get("sehen").is_some_and(|v| v.is_null()) {
                desc += ". Das gewählte Sprachmodell kann keine Bilder sehen";
            }
            if eigenes && key == "entwurf" && zusatz.get("entwurf").is_some_and(|v| v.is_null()) {
                desc += ". Für das gewählte Sprachmodell gibt es kein Entwurfsmodell";
            }
            if eigenes && key == "konsens" && zusatz.get("zweites").is_some_and(|v| v.is_null()) {
                desc += ". Auf diesem Rechner passt kein zweites Modell einer anderen Familie";
            }
            setting_row(ui, p, title, &desc, |ui| {
                self.choice(ui, p, &opt, &[("true", "An"), ("false", "Aus")]);
            });
            if !eigenes || self.option_str(&opt) != "true" {
                continue;
            }
            match key {
                "seitenbild" => self.zusatz_download(ui, p, &zusatz["sehen"], "Bild-Projektor"),
                "entwurf" => self.zusatz_download(ui, p, &zusatz["entwurf"], "Entwurfsmodell"),
                "konsens" if zusatz["zweites"].is_object() => {
                    let step = zusatz["zweites"].clone();
                    if step["installiert"] != json!(true) {
                        ui.horizontal(|ui| self.llm_download(ui, p, &step));
                    }
                }
                _ => {}
            }
        }
    }

    /// Zusatzdatei eines Experiments (Bild-Projektor, Entwurfsmodell) laden, solange sie fehlt.
    fn zusatz_download(&mut self, ui: &mut Ui, p: &Palette, z: &serde_json::Value, name: &str) {
        let Some(key) = z["key"].as_str() else { return };
        if z["da"] == json!(true) {
            return;
        }
        let step = json!({"id": key, "name": name, "gb": z["gb"], "installiert": false});
        ui.horizontal(|ui| self.llm_download(ui, p, &step));
    }

    fn extern_llm(&mut self, ui: &mut Ui, p: &Palette) {
        for (key, label) in [("sprachmodell.adresse", "Adresse"), ("sprachmodell.modell", "Modell")] {
            let mut value = self.option_str(key);
            let before = value.clone();
            let mut commit = false;
            setting_row(ui, p, label, "", |ui| {
                let r = ui.add_sized(vec2(280.0, 36.0), egui::TextEdit::singleline(&mut value).margin(Margin::symmetric(10, 8)));
                r.widget_info(|| egui::WidgetInfo::labeled(egui::Role::TextInput, true, label));
                commit = r.lost_focus();
            });
            if value != before {
                self.model.state.options.insert(key.into(), json!(value.clone()));
            }
            if commit {
                self.send(json!({"cmd": "set_option", "key": key, "value": value}));
            }
        }
    }

    fn thumb(&mut self, ctx: &egui::Context, path: &str) -> Option<TextureHandle> {
        if path.is_empty() {
            return None;
        }
        if let Some(t) = self.thumbs.get(path) {
            return Some(t.clone());
        }
        let full = if Path::new(path).is_absolute() { PathBuf::from(path) } else { self.image_base.join(path) };
        let img = image::open(&full).ok()?.to_rgba8();
        let color = egui::ColorImage::from_rgba_unmultiplied([img.width() as usize, img.height() as usize],
                                                             img.as_raw());
        let tex = ctx.load_texture(format!("thumb:{path}"), color, egui::TextureOptions::LINEAR);
        if self.thumbs.len() > 400 {
            self.thumbs.clear();
        }
        self.thumbs.insert(path.to_string(), tex.clone());
        Some(tex)
    }

    fn texture(&mut self, ctx: &egui::Context, path: &str) -> Option<TextureHandle> {
        if let Some(t) = self.textures.get(path) {
            return Some(t.clone());
        }
        let full = if Path::new(path).is_absolute() { PathBuf::from(path) } else { self.image_base.join(path) };
        let img = image::open(&full).ok()?.to_rgba8();
        let color = egui::ColorImage::from_rgba_unmultiplied([img.width() as usize, img.height() as usize],
                                                             img.as_raw());
        let tex = ctx.load_texture(path, color, egui::TextureOptions::LINEAR);
        if self.textures.len() > 16 {
            self.textures.clear(); // Vorschauen sind kurzlebig
        }
        self.textures.insert(path.to_string(), tex.clone());
        Some(tex)
    }
}

impl eframe::App for TacitaApp {
    fn ui(&mut self, ui: &mut Ui, _frame: &mut eframe::Frame) {
        self.show(ui);
    }
}

// ---------------------------------------------------------------------- Bausteine

fn primary(ui: &mut Ui, p: &Palette, text: &str) -> egui::Response {
    centered(ui, egui::Button::new(RichText::new(text).font(strong(14.0)).color(p.on_ink)).fill(p.ink)
        .stroke(Stroke::NONE).corner_radius(6).min_size(vec2(0.0, 40.0)))
}

fn secondary(ui: &mut Ui, p: &Palette, text: &str) -> egui::Response {
    centered(ui, egui::Button::new(RichText::new(text).font(strong(14.0)).color(p.text1)).fill(p.surface)
        .stroke(Stroke::new(1.0, p.field_border)).corner_radius(6).min_size(vec2(0.0, 40.0)))
}

fn primary_icon(ui: &mut Ui, p: &Palette, icon: egui::ImageSource<'static>, text: &str) -> egui::Response {
    let img = egui::Image::new(icon).tint(p.on_ink).fit_to_exact_size(vec2(16.0, 16.0));
    centered(ui, egui::Button::image_and_text(img, RichText::new(text).font(strong(14.0)).color(p.on_ink)).fill(p.ink)
        .stroke(Stroke::NONE).corner_radius(6).min_size(vec2(0.0, 40.0)))
}

fn secondary_icon(ui: &mut Ui, p: &Palette, icon: egui::ImageSource<'static>, text: &str) -> egui::Response {
    let img = egui::Image::new(icon).tint(p.text2).fit_to_exact_size(vec2(16.0, 16.0));
    centered(ui, egui::Button::image_and_text(img, RichText::new(text).font(strong(14.0)).color(p.text1)).fill(p.surface)
        .stroke(Stroke::new(1.0, p.field_border)).corner_radius(6).min_size(vec2(0.0, 40.0)))
}

/// egui setzt die Beschriftung nach der Querausrichtung des Layouts. In oben bündigen Zeilen rutschte sie sonst
/// an die Oberkante des Knopfs.
fn centered(ui: &mut Ui, button: egui::Button) -> egui::Response {
    if !ui.layout().is_horizontal() {
        return ui.add(button);  // untereinander: Querausrichtung ist horizontal, der Knopf bliebe nicht links
    }
    let layout = ui.layout().with_cross_align(Align::Center);
    ui.allocate_ui_with_layout(vec2(ui.available_width(), 40.0), layout, |ui| ui.add(button)).inner
}

fn link(ui: &mut Ui, p: &Palette, text: &str) -> egui::Response {
    ui.add(egui::Button::new(RichText::new(text).font(strong(14.0)).color(p.text1).underline()).frame(false))
}

/// Ortszeit in Minuten seit Mitternacht, für »fertig gegen 14:35«
fn local_minutes() -> u32 {
    use chrono::Timelike;
    let t = chrono::Local::now();
    t.hour() * 60 + t.minute()
}

/// 6.5 -> "6,5", 42.0 -> "42"
fn seconds_label(sek: f64) -> String {
    if sek < 10.0 { de_num(sek) } else { format!("{}", sek.round() as i64) }
}

/// Wörter als Kästchen, zeilenweise umbrochen. Selbst gemessen: verschachtelte Frames in horizontal_wrapped
/// brechen nicht um, sondern quetschen den Text senkrecht.
fn chips(ui: &mut Ui, p: &Palette, words: &[String]) {
    let font = sans(13.0);
    let (pad_x, h, gap) = (8.0, 26.0, 8.0);
    let width = ui.available_width();
    let mut rows: Vec<Vec<(String, f32)>> = vec![vec![]];
    let mut x = 0.0;
    for w in words {
        let tw = ui.fonts_mut(|f| f.layout_no_wrap(w.clone(), font.clone(), p.text2).size().x) + 2.0 * pad_x;
        if x > 0.0 && x + tw > width {
            rows.push(vec![]);
            x = 0.0;
        }
        rows.last_mut().unwrap().push((w.clone(), tw));
        x += tw + gap;
    }
    for row in rows {
        let (rect, _) = ui.allocate_exact_size(vec2(width, h), Sense::hover());
        let mut x = rect.left();
        for (w, tw) in row {
            let r = Rect::from_min_size(pos2(x, rect.top()), vec2(tw, h));
            ui.painter().rect_filled(r, CornerRadius::same(4), p.surface);
            ui.painter().rect_stroke(r, CornerRadius::same(4), Stroke::new(1.0, p.line), egui::StrokeKind::Inside);
            ui.painter().text(r.center(), egui::Align2::CENTER_CENTER, &w, font.clone(), p.text2);
            x += tw + gap;
        }
        ui.add_space(gap);
    }
}

/// Grüner Rahmen um eine Stelle, die geschwärzt wird. k blendet ein (0 bis 1).
fn finding_frame(painter: &egui::Painter, p: &Palette, r: Rect, k: f32) {
    let r = r.expand(2.0);
    let a = (k * 255.0) as u8;
    painter.rect_filled(r, CornerRadius::same(2), Color32::from_rgba_unmultiplied(p.live.r(), p.live.g(), p.live.b(), a / 6));
    painter.rect_stroke(r, CornerRadius::same(2),
                        Stroke::new(1.5, Color32::from_rgba_unmultiplied(p.live.r(), p.live.g(), p.live.b(), a)),
                        egui::StrokeKind::Outside);
}

fn hline(ui: &mut Ui, p: &Palette) {
    let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 1.0), Sense::hover());
    ui.painter().hline(r.x_range(), r.center().y, Stroke::new(1.0, p.line));
}

/// Schlüssel, Titel und Erklärung (mit Kosten) jeder experimentellen Funktion, wie in config.EXPERIMENTE
const EXPERIMENTE: &[(&str, &str, &str)] = &[
    ("angriff", "Angriff auf die Schwärzung",
     "Das Sprachmodell versucht nach dem Schwärzen, die Person im fertigen Text wiederzuerkennen. Was es findet, \
      kommt zur Prüfung. Kostet einen weiteren Durchgang"),
    ("seitenbild", "Seitenbild ansehen",
     "Das Sprachmodell sieht jede Seite auch als Bild und findet Handschrift, Stempel und Fotos. Etwa doppelt so lang"),
    ("konsens", "Zweites Sprachmodell",
     "Ein Modell einer anderen Familie liest jede Seite noch einmal. Was nur eines nennt, wird geschwärzt und im \
      Editor gelb markiert. Etwa doppelt so lang"),
    ("entwurf", "Entwurfsmodell",
     "Ein kleines Modell schlägt Wörter vor, das große prüft sie nur noch. Gleiches Ergebnis, oft schneller, \
      braucht etwas mehr Grafikspeicher"),
    ("unsicherheit", "Zögern zeigen",
     "Wo das Sprachmodell beim Schreiben eines Namens gezögert hat, markiert der Editor den Fund gelb"),
    ("fein_auslagern", "Feines Auslagern",
     "Legt beim Auslagern nur so viele Experten in den Arbeitsspeicher wie nötig, der Rest bleibt auf der Karte. \
      Schneller als ganzes Auslagern"),
];

fn section(ui: &mut Ui, p: &Palette, title: &str) {
    ui.label(RichText::new(title).font(strong(13.0)).color(p.text2));
    ui.add_space(6.0);
    hline(ui, p);
}

fn row(ui: &mut Ui, p: &Palette, content: impl FnOnce(&mut Ui, &Palette)) {
    ui.allocate_ui_with_layout(vec2(ui.available_width(), 44.0), Layout::left_to_right(Align::Center),
                               |ui| content(ui, p));
    hline(ui, p);
}

/// Einstellungszeile: Titel und Erklärung links, Bedienelement rechts, Haarlinie darunter.
/// »440 MB« bzw. »1,6 GB«: unter einem GB in MB, sonst wäre »0,4 GB« ungenau.
fn size_label(mb: f64) -> String {
    if mb < 1000.0 { format!("{} MB", mb.round() as i64) } else { format!("{} GB", de_num(mb / 1000.0)) }
}

/// Kurzname eines KI-Modells für Beschriftungen.
fn model_name(id: &str) -> String {
    let l = id.to_lowercase();
    if l.contains("deid") || l.contains("clinical") {
        "Klinik-Sprachmodell".into()
    } else if l.contains("gliner") {
        "GLiNER".into()
    } else {
        id.rsplit('/').next().unwrap_or(id).to_string()
    }
}

fn setting_row(ui: &mut Ui, p: &Palette, title: &str, desc: &str, control: impl FnOnce(&mut Ui)) {
    setting_row_with(ui, p, |ui| {
        ui.add(egui::Label::new(RichText::new(title).font(strong(15.0)).color(p.text1)).wrap());
    }, desc, control);
}

/// Wie setting_row, der Titel darf aber mehr als Text sein (etwa ein Logo).
fn setting_row_with(ui: &mut Ui, p: &Palette, title: impl FnOnce(&mut Ui), desc: &str,
                    control: impl FnOnce(&mut Ui)) {
    ui.add_space(12.0);
    ui.horizontal(|ui| {
        ui.vertical(|ui| {
            ui.set_width((ui.available_width() - 420.0).max(240.0));
            title(ui);
            if !desc.is_empty() {
                ui.add(egui::Label::new(RichText::new(desc).font(sans(13.0)).color(p.text3)).wrap());
            }
        });
        ui.with_layout(Layout::right_to_left(Align::Center), |ui| control(ui));
    });
    ui.add_space(12.0);
    hline(ui, p);
}

/// Segmentierte Auswahl, sichtbar von links nach rechts in der übergebenen Reihenfolge. Überall gilt dieselbe
/// Ordnung: Schwärzen links, Behalten rechts, An links, Aus rechts.
fn segmented<'a>(ui: &mut Ui, p: &Palette, options: &[(&'a str, &str)], current: &str) -> Option<&'a str> {
    let mut picked = None;
    let n = options.len() - 1;
    let rtl = ui.layout().prefer_right_to_left();
    ui.spacing_mut().item_spacing.x = 0.0;
    // In rechtsbündigen Zeilen legt egui von rechts nach links an, deshalb dort rückwärts zeichnen
    let order: Vec<usize> = if rtl { (0..=n).rev().collect() } else { (0..=n).collect() };
    for i in order {
        let (value, label) = options[i];
        let selected = value == current;
        let radius = CornerRadius {
            nw: if i == 0 { 6 } else { 0 }, sw: if i == 0 { 6 } else { 0 },
            ne: if i == n { 6 } else { 0 }, se: if i == n { 6 } else { 0 },
        };
        let text = RichText::new(label).font(if selected { strong(14.0) } else { sans(14.0) })
            .color(if selected { p.on_ink } else { p.text1 });
        let resp = ui.add(egui::Button::new(text).fill(if selected { p.ink } else { p.surface })
            .stroke(Stroke::new(1.0, if selected { p.ink } else { p.field_border }))
            .corner_radius(radius).min_size(vec2(0.0, 36.0)).selected(selected));
        if resp.clicked() && !selected {
            picked = Some(value);
        }
    }
    picked
}

/// 14.4 -> "14,4"
fn de_num(v: f64) -> String {
    format!("{v:.1}").replace('.', ",")
}

fn dot(ui: &mut Ui, color: Color32) {
    let (r, _) = ui.allocate_exact_size(Vec2::splat(8.0), Sense::hover());
    ui.painter().circle_filled(r.center(), 4.0, color);
}

/// Inhalt der Zwischenablage in den Eingang, Ergebnis als Satz für die Meldung.
fn paste(eingang: &std::path::Path, formats: &[String], clip: crate::einlegen::Clip) -> String {
    use crate::einlegen::{Clip, import, save_image, summary};
    match clip {
        Clip::Image(img) => summary(&save_image(eingang, &img)),
        Clip::Files(files) => summary(&import(eingang, &files, formats)),
        Clip::Nothing => "In der Zwischenablage ist kein Bild und keine Datei. Bildschirmfoto machen oder Dateien \
                          im Explorer kopieren, dann noch einmal.".into(),
    }
}

fn live_dot(ui: &mut Ui, p: &Palette, text: &str) {
    ui.label(RichText::new(text).font(sans(14.0)).color(p.text2));
    dot(ui, p.live);
}

fn status_color(p: &Palette, status: &str) -> Color32 {
    match status {
        "OK" => p.ok,
        "PRÜFEN" => p.warn,
        _ => p.err,
    }
}

fn status_badge(ui: &mut Ui, p: &Palette, status: &str) {
    let text = match status {
        "OK" => "Fertig",
        "PRÜFEN" => "Bitte ansehen",
        "FEHLER" => "Fehler",
        other => other,
    };
    ui.horizontal(|ui| {
        dot(ui, status_color(p, status));
        ui.label(RichText::new(text).font(sans(13.0)).color(p.text2));
    });
}

fn category_label(cat: &str) -> &str {
    match cat {
        "PERSON" => "Person",
        "ORGANISATION" => "Organisation",
        "ADRESSE" => "Adresse",
        "ORT" => "Ort",
        "KENNUMMER" => "Kennnummer",
        "TELEFON" => "Telefon",
        "EMAIL" => "E-Mail",
        "GEBURTSDATUM" => "Geburtsdatum",
        "SELTENE_ERKRANKUNG" => "Seltene Erkrankung",
        "DATUM" => "Datum",
        "IBAN" => "Bankverbindung",
        "NUMMER" => "Nummer",
        "URL" => "Internetadresse",
        _ => "Begriff",
    }
}

/// »Begriff« im Kontext wird hervorgehoben.
fn context_job(context: &str, p: &Palette) -> LayoutJob {
    let mut job = LayoutJob::default();
    let normal = TextFormat { font_id: sans(14.0), color: p.text2, ..Default::default() };
    let marked = TextFormat { font_id: strong(14.0), color: p.text1, background: p.surface2, ..Default::default() };
    let mut rest = context;
    while let Some(a) = rest.find('»') {
        job.append(&rest[..a], 0.0, normal.clone());
        let after = &rest[a + '»'.len_utf8()..];
        let b = after.find('«').unwrap_or(after.len());
        job.append(&after[..b], 0.0, marked.clone());
        rest = after.get(b + '«'.len_utf8()..).unwrap_or("");
    }
    job.append(rest, 0.0, normal);
    job.wrap.max_width = f32::INFINITY;
    job
}

#[allow(dead_code)]
fn short_path(p: &Path) -> String {
    let s = p.display().to_string();
    if let Some(home) = dirs::home_dir()
        && let Ok(rest) = p.strip_prefix(&home) {
            return format!("~{}{}", std::path::MAIN_SEPARATOR, rest.display());
        }
    s
}

fn config_path() -> Option<PathBuf> {
    dirs::config_dir().map(|d| d.join("Tacita").join("app.json"))
}

fn load_config() -> Config {
    config_path().and_then(|p| std::fs::read_to_string(p).ok())
        .and_then(|s| serde_json::from_str(&s).ok()).unwrap_or_default()
}

/// Cloud-Ordner, in dem der Pfad liegt. Getrennt wird an / und \\, damit Windows-Pfade auch im Test gehen.
pub fn sync_service(path: &Path) -> Option<&'static str> {
    let text = path.to_string_lossy().to_lowercase();
    text.split(['/', '\\']).find_map(|part| match part {
        p if p == "onedrive" || p.starts_with("onedrive -") || p.starts_with("onedrive-") => Some("OneDrive"),
        p if p == "dropbox" || p.starts_with("dropbox (") => Some("Dropbox"),
        "google drive" | "googledrive" | "my drive" | "meine ablage" => Some("Google Drive"),
        "iclouddrive" | "icloud drive" => Some("iCloud"),
        _ => None,
    })
}

fn sync_warning(service: &str) -> String {
    format!("Der Arbeitsordner liegt in {service}. Originale und Zwischenstände mit Patientendaten werden so \
             in die Cloud hochgeladen. Ein Ordner außerhalb von {service} ist sicherer.")
}

fn default_workspace() -> PathBuf {
    dirs::document_dir().or_else(dirs::home_dir).unwrap_or_default().join("Tacita")
}

#[cfg(test)]
mod fraw_tests {
    use super::fraw_url;

    #[test]
    fn only_encrypted_report_addresses_are_accepted() {
        assert_eq!(fraw_url(" https://fraw.tstieh.de/ "), Some("https://fraw.tstieh.de".to_string()));
        assert_eq!(fraw_url("https://fehler.praxis.example:8443"), Some("https://fehler.praxis.example:8443".into()));
        assert_eq!(fraw_url("http://localhost:8080"), Some("http://localhost:8080".into()), "lokal zum Testen");
        assert_eq!(fraw_url("http://fraw.tstieh.de"), None, "unverschlüsselt ins Netz");
        assert_eq!(fraw_url("fraw.tstieh.de"), None);
        assert_eq!(fraw_url("https://"), None);
        assert_eq!(fraw_url("https://a b.de"), None);
    }
}

