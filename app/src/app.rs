//! Oberfläche: Live, Rückfragen, Begriffe, Prüfliste.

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
use crate::model::{Event, Model, PagePreview, duration_label, phase_label, thousands};
use crate::theme::{Palette, mono, palette, sans, strong};

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Page {
    Live,
    Fragen,
    Begriffe,
    Pruefliste,
}

#[derive(Serialize, Deserialize, Default)]
struct Config {
    workspace: Option<PathBuf>,
    light: bool,
}

const KATEGORIEN: [(&str, &str); 6] = [
    ("", "Begriff"), ("PERSON", "Person"), ("ORGANISATION", "Organisation"), ("ADRESSE", "Adresse"),
    ("ORT", "Ort"), ("KENNUMMER", "Kennnummer"),
];

pub struct TarnkappeApp {
    pub model: Model,
    pub page: Page,
    pub dark: bool,
    pub workspace: PathBuf,
    /// Gesendete Befehle (für Tests sichtbar)
    pub outbox: Vec<serde_json::Value>,
    engine: Option<Engine>,
    engine_error: Option<String>,
    textures: HashMap<String, TextureHandle>,
    image_base: PathBuf,
    new_term: String,
    new_category: &'static str,
    answers_since_run: usize,
    preview_page: usize,
    persist: bool,
    fonts_ready: bool,
}

impl TarnkappeApp {
    /// Echte App: Konfiguration laden und Engine starten.
    pub fn new(ctx: &egui::Context) -> Self {
        let cfg = load_config();
        let workspace = cfg.workspace.clone().unwrap_or_else(default_workspace);
        let mut app = Self::detached(workspace, !cfg.light);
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
            workspace,
            outbox: vec![],
            engine: None,
            engine_error: None,
            textures: HashMap::new(),
            image_base: PathBuf::new(),
            new_term: String::new(),
            new_category: "",
            answers_since_run: 0,
            preview_page: 0,
            persist: false,
            fonts_ready: false,
        }
    }

    pub fn with_image_base(mut self, base: PathBuf) -> Self {
        self.image_base = base;
        self
    }

    fn connect(&mut self, ctx: &egui::Context) {
        self.engine = None;
        self.model = Model::default();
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
        let refresh = matches!(ev, Event::Ready { .. } | Event::Done { .. } | Event::Stopped);
        self.model.apply(ev, now);
        if refresh {
            self.send(json!({"cmd": "state"}));
        }
    }

    fn save_config(&self) {
        if !self.persist {
            return;
        }
        if let Some(path) = config_path() {
            let _ = std::fs::create_dir_all(path.parent().unwrap());
            let cfg = Config { workspace: Some(self.workspace.clone()), light: !self.dark };
            let _ = std::fs::write(path, serde_json::to_string_pretty(&cfg).unwrap_or_default());
        }
    }

    pub fn show(&mut self, ui: &mut Ui) {
        let ctx = ui.ctx().clone();
        if !self.fonts_ready {
            // Schriften wirken erst ab dem nächsten Frame, bis dahin nichts zeichnen
            crate::theme::install_fonts(&ctx);
            crate::theme::apply(&ctx, self.dark);
            self.fonts_ready = true;
            ctx.request_repaint();
            return;
        }
        let now = ctx.input(|i| i.time);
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
        let before = self.model.shown_since;
        self.model.promote(now);
        if self.model.shown_since != before {
            self.preview_page = 0;
        }
        if self.model.running || now - self.model.shown_since < 3.0 || !self.model.pending.is_empty() {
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
                self.topbar(ui, &p);
                self.banner(ui, &p);
                egui::ScrollArea::vertical().auto_shrink([false, false]).show(ui, |ui| {
                    ui.add_space(24.0);
                    match self.page {
                        Page::Live => self.live(ui, &p, now),
                        Page::Fragen => self.fragen(ui, &p),
                        Page::Begriffe => self.begriffe(ui, &p),
                        Page::Pruefliste => self.pruefliste(ui, &p),
                    }
                    ui.add_space(32.0);
                });
            });
    }

    // ------------------------------------------------------------------ Seitenleiste

    fn sidebar(&mut self, ui: &mut Ui, p: &Palette) {
        ui.horizontal(|ui| {
            let (r, _) = ui.allocate_exact_size(vec2(18.0, 8.0), Sense::hover());
            ui.painter().rect_filled(r, CornerRadius::same(1), p.text1);
            ui.add_space(2.0);
            ui.label(RichText::new("Tarnkappe").font(strong(18.0)).color(p.text1));
        });
        ui.add_space(28.0);
        let fragen = self.model.open_questions();
        let pruef = self.model.review_docs().len();
        let items = [
            (Page::Live, "Live", None),
            (Page::Fragen, "Rückfragen", Some(fragen)),
            (Page::Begriffe, "Begriffe", None),
            (Page::Pruefliste, "Prüfliste", Some(pruef)),
        ];
        for (page, label, count) in items {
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
            ui.painter().text(rect.left_center() + vec2(8.0, 0.0), egui::Align2::LEFT_CENTER, label, font, color);
            if let Some(n) = count.filter(|n| *n > 0) {
                ui.painter().text(rect.right_center() - vec2(8.0, 0.0), egui::Align2::RIGHT_CENTER, thousands(n),
                                  mono(13.0), p.text3);
            }
            resp.widget_info(|| egui::WidgetInfo::selected(egui::WidgetType::Tab, true, active, label));
            if resp.clicked() {
                self.page = page;
            }
            ui.add_space(2.0);
        }

        ui.with_layout(Layout::bottom_up(Align::Min), |ui| {
            ui.horizontal(|ui| {
                for (dark, label) in [(true, "Dunkel"), (false, "Hell")] {
                    let selected = self.dark == dark;
                    let text = RichText::new(label).font(if selected { strong(13.0) } else { sans(13.0) })
                        .color(if selected { p.text1 } else { p.text3 });
                    if ui.add(egui::Button::new(text).frame(false)).clicked() && !selected {
                        self.dark = dark;
                        crate::theme::apply(ui.ctx(), dark);
                        self.save_config();
                    }
                }
            });
            ui.add_space(12.0);
            if ui.add(egui::Button::new(RichText::new("Ordner wechseln").font(strong(13.0)).color(p.text1)
                .underline()).frame(false)).clicked() {
                if let Some(dir) = rfd::FileDialog::new().set_directory(&self.workspace).pick_folder() {
                    self.workspace = dir;
                    self.save_config();
                    let ctx = ui.ctx().clone();
                    self.connect(&ctx);
                }
            }
            ui.add(egui::Label::new(RichText::new(short_path(&self.workspace)).font(mono(12.0)).color(p.text2))
                .truncate());
            ui.label(RichText::new("Arbeitsordner").font(sans(13.0)).color(p.text3));
        });
    }

    // ------------------------------------------------------------------ Kopfzeile

    fn topbar(&mut self, ui: &mut Ui, p: &Palette) {
        let title = match self.page {
            Page::Live => "Live",
            Page::Fragen => "Rückfragen",
            Page::Begriffe => "Begriffe",
            Page::Pruefliste => "Prüfliste",
        };
        let (rect, _) = ui.allocate_exact_size(vec2(ui.available_width(), 64.0), Sense::hover());
        ui.painter().text(rect.left_center(), egui::Align2::LEFT_CENTER, title, strong(24.0), p.text1);
        ui.painter().hline(rect.x_range(), rect.bottom(), Stroke::new(1.0, p.line));
        let mut child = ui.new_child(egui::UiBuilder::new().max_rect(rect).layout(Layout::right_to_left(Align::Center)));
        if self.model.running {
            if secondary(&mut child, p, "Anhalten").clicked() {
                self.send(json!({"cmd": "stop"}));
            }
            child.add_space(12.0);
            live_dot(&mut child, p, "läuft");
        } else {
            let label = if self.answers_since_run > 0 { "Antworten anwenden" } else { "Schwärzen starten" };
            if primary(&mut child, p, label).clicked() {
                self.send(json!({"cmd": "start"}));
                self.page = Page::Live;
            }
        }
    }

    fn banner(&mut self, ui: &mut Ui, p: &Palette) {
        let msg = self.engine_error.clone().or_else(|| self.model.error.clone());
        let Some(msg) = msg else { return };
        ui.add_space(16.0);
        Frame::NONE.fill(p.surface).stroke(Stroke::new(1.0, p.line)).corner_radius(6)
            .inner_margin(Margin::symmetric(16, 12)).show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.horizontal(|ui| {
                    let (r, _) = ui.allocate_exact_size(vec2(3.0, 20.0), Sense::hover());
                    ui.painter().rect_filled(r, CornerRadius::ZERO, p.err);
                    ui.label(RichText::new(msg).color(p.text1));
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if secondary(ui, p, "Erneut verbinden").clicked() {
                            let ctx = ui.ctx().clone();
                            self.connect(&ctx);
                        }
                    });
                });
            });
    }

    // ------------------------------------------------------------------ Live

    fn live(&mut self, ui: &mut Ui, p: &Palette, now: f64) {
        if self.model.running {
            self.progress(ui, p, now);
            ui.add_space(24.0);
        } else if let Some(s) = self.model.summary.clone() {
            self.summary(ui, p, &s);
            ui.add_space(24.0);
        } else if self.model.shown.is_empty() {
            self.empty_live(ui, p);
            return;
        }
        if self.model.shown.is_empty() {
            return;
        }
        let shown = self.model.shown.clone();
        let avail = ui.available_width();
        let side = 300.0_f32.min(avail * 0.35);
        ui.horizontal_top(|ui| {
            ui.vertical(|ui| {
                ui.set_width(avail - side - 32.0);
                let idx = self.preview_page.min(shown.len() - 1);
                self.page_view(ui, p, &shown[idx], now);
                if shown.len() > 1 {
                    ui.add_space(8.0);
                    ui.horizontal(|ui| {
                        for (i, _) in shown.iter().enumerate() {
                            let sel = i == idx;
                            let t = RichText::new(format!("Seite {}", i + 1)).font(if sel { strong(13.0) } else { sans(13.0) })
                                .color(if sel { p.text1 } else { p.text3 });
                            if ui.add(egui::Button::new(t).frame(false)).clicked() {
                                self.preview_page = i;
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
            "Tarnkappe liest jedes Dokument, schwärzt Namen, Adressen, Nummern und sehr seltene Erkrankungen \
             und liest das Ergebnis zur Kontrolle noch einmal. Unsichere Stellen werden vorsorglich geschwärzt \
             und unter Rückfragen gesammelt.").font(sans(16.0)).color(p.text2));
        ui.add_space(8.0);
        ui.label(RichText::new(format!("Dokumente liegen in {}", self.workspace.join("Eingang").display()))
            .font(mono(13.0)).color(p.text3));
    }

    fn progress(&mut self, ui: &mut Ui, p: &Palette, now: f64) {
        let m = &self.model;
        let label = phase_label(m.phase.as_deref().unwrap_or(""));
        let mut right = format!("{} von {}", thousands(m.done), thousands(m.total));
        if let Some(eta) = m.eta_seconds(now) {
            right.push_str(&format!(" · noch {}", duration_label(eta)));
        }
        ui.horizontal(|ui| {
            ui.label(RichText::new(label).font(strong(15.0)).color(p.text1));
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                ui.label(RichText::new(right).font(mono(13.0)).color(p.text2));
            });
        });
        ui.add_space(8.0);
        let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 4.0), Sense::hover());
        ui.painter().rect_filled(r, CornerRadius::same(2), p.surface2);
        let frac = if m.total > 0 { m.done as f32 / m.total as f32 } else { 0.0 };
        ui.painter().rect_filled(Rect::from_min_size(r.min, vec2(r.width() * frac, 4.0)), CornerRadius::same(2), p.live);
        ui.add_space(6.0);
        ui.label(RichText::new(&m.current_doc).font(mono(12.0)).color(p.text3));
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
        ui.add_space(16.0);
        ui.horizontal(|ui| {
            if fragen > 0 && primary(ui, p, "Rückfragen beantworten").clicked() {
                self.page = Page::Fragen;
            }
            if s.pruefen + s.fehler > 0 && secondary(ui, p, "Prüfliste öffnen").clicked() {
                self.page = Page::Pruefliste;
            }
        });
    }

    /// Der Moment: die Seite des aktuellen Dokuments, die Balken werden in Lesereihenfolge gezogen.
    fn page_view(&mut self, ui: &mut Ui, p: &Palette, pv: &PagePreview, now: f64) {
        let Some(tex) = self.texture(ui.ctx(), &pv.image) else {
            ui.label(RichText::new("Vorschau nicht verfügbar").color(p.text3));
            return;
        };
        let size = tex.size_vec2();
        let max_w = ui.available_width();
        let max_h = (ui.ctx().content_rect().height() - 220.0).max(360.0);
        let scale = (max_w / size.x).min(max_h / size.y);
        let (rect, _) = ui.allocate_exact_size(size * scale, Sense::hover());
        ui.painter().image(tex.id(), rect, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
        ui.painter().rect_stroke(rect, CornerRadius::ZERO, Stroke::new(1.0, p.line), egui::StrokeKind::Outside);

        let mut boxes = pv.boxes.clone();
        boxes.sort_by(|a, b| (a.1, a.0).partial_cmp(&(b.1, b.0)).unwrap_or(std::cmp::Ordering::Equal));
        let stagger = (1.0 / boxes.len().max(1) as f64).min(0.06);
        for (i, b) in boxes.iter().enumerate() {
            let t = ((now - self.model.shown_since - i as f64 * stagger) / 0.18).clamp(0.0, 1.0);
            if t <= 0.0 {
                continue;
            }
            let eased = 1.0 - (1.0 - t as f32).powi(3);
            let x0 = rect.left() + b.0 * rect.width();
            let x1 = rect.left() + b.2 * rect.width();
            let r = Rect::from_min_max(pos2(x0, rect.top() + b.1 * rect.height()),
                                       pos2(x0 + (x1 - x0) * eased, rect.top() + b.3 * rect.height()));
            ui.painter().rect_filled(r, CornerRadius::ZERO, p.redact);
        }
    }

    fn doc_panel(&mut self, ui: &mut Ui, p: &Palette, shown: &[PagePreview]) {
        ui.label(RichText::new("Dokument").font(strong(13.0)).color(p.text2));
        ui.add_space(4.0);
        ui.label(RichText::new(&shown[0].doc).font(strong(17.0)).color(p.text1));
        if let Some(r) = self.model.recent.iter().find(|r| r.doc == shown[0].doc) {
            ui.add_space(4.0);
            status_badge(ui, p, &r.status);
        }
        ui.add_space(20.0);
        let mut labels: BTreeMap<String, usize> = BTreeMap::new();
        for pv in shown {
            for b in &pv.boxes {
                *labels.entry(b.4.clone()).or_default() += 1;
            }
        }
        ui.label(RichText::new(format!("Ersetzt durch {} Platzhalter", labels.len())).font(strong(13.0)).color(p.text2));
        ui.add_space(6.0);
        for (label, n) in labels {
            let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 24.0), Sense::hover());
            ui.painter().text(r.left_center(), egui::Align2::LEFT_CENTER, format!("[{label}]"), mono(13.0), p.text1);
            ui.painter().text(r.right_center(), egui::Align2::RIGHT_CENTER, format!("{n}×"), mono(13.0), p.text3);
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
            "Diese Stellen hat die KI nicht sicher erkannt. Sie sind vorerst geschwärzt. \
             Jede Antwort gilt für alle Dokumente und wird beim nächsten Lauf angewendet.").color(p.text2));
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
                    if secondary(ui, p, "Nicht schwärzen").clicked() {
                        self.answer(&q.text, &q.category, "behalten");
                    }
                    if primary(ui, p, "Schwärzen").clicked() {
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
        ui.label(RichText::new("Wird in allen Dokumenten geschwärzt, auch mit Tipp- und Lesefehlern.").color(p.text2));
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
            combo.response.widget_info(|| egui::WidgetInfo::labeled(egui::WidgetType::ComboBox, true, "Kategorie"));
            let enter = edit.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter));
            if (primary(ui, p, "Begriff hinzufügen").clicked() || enter) && !self.new_term.trim().is_empty() {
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
                    if link(ui, p, "Entfernen").clicked() {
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
        for e in exceptions {
            row(ui, p, |ui, p| {
                ui.label(RichText::new(&e).font(sans(15.0)).color(p.text1));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    if link(ui, p, "Entfernen").clicked() {
                        self.send(json!({"cmd": "remove_exception", "text": e}));
                        self.model.state.exceptions.retain(|x| x != &e);
                    }
                });
            });
        }
    }

    // ------------------------------------------------------------------ Prüfliste

    fn pruefliste(&mut self, ui: &mut Ui, p: &Palette) {
        let docs: Vec<_> = self.model.review_docs().into_iter().cloned().collect();
        if docs.is_empty() {
            ui.label(RichText::new("Alle Dokumente sind automatisch fertig geworden").font(strong(17.0)).color(p.text1));
            return;
        }
        ui.label(RichText::new("Hier konnte Tarnkappe nicht alles sicher lesen. Bitte das Ergebnis ansehen und \
            fehlende Stellen als Begriff ergänzen.").color(p.text2));
        ui.add_space(16.0);
        hline(ui, p);
        for d in docs {
            ui.add_space(10.0);
            ui.horizontal_top(|ui| {
                ui.vertical(|ui| {
                    ui.set_width(ui.available_width() - 300.0);
                    ui.horizontal(|ui| {
                        if d.status == "FEHLER" {
                            status_badge(ui, p, &d.status);
                        }
                        ui.label(RichText::new(&d.doc).font(strong(15.0)).color(p.text1));
                    });
                    for r in &d.reasons {
                        ui.label(RichText::new(r).font(sans(14.0)).color(p.text2));
                    }
                });
                ui.with_layout(Layout::right_to_left(Align::Min), |ui| {
                    if !d.out.is_empty() && secondary(ui, p, "Ergebnis öffnen").clicked() {
                        let _ = open::that(self.workspace.join("Ausgang").join(format!("{}.pdf", d.out)));
                    }
                    if secondary(ui, p, "Original öffnen").clicked() {
                        let _ = open::that(self.workspace.join("Eingang").join(&d.doc));
                    }
                });
            });
            ui.add_space(10.0);
            hline(ui, p);
        }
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

impl eframe::App for TarnkappeApp {
    fn ui(&mut self, ui: &mut Ui, _frame: &mut eframe::Frame) {
        self.show(ui);
    }
}

// ---------------------------------------------------------------------- Bausteine

fn primary(ui: &mut Ui, p: &Palette, text: &str) -> egui::Response {
    ui.add(egui::Button::new(RichText::new(text).font(strong(14.0)).color(p.on_ink)).fill(p.ink)
        .stroke(Stroke::NONE).corner_radius(6).min_size(vec2(0.0, 40.0)))
}

fn secondary(ui: &mut Ui, p: &Palette, text: &str) -> egui::Response {
    ui.add(egui::Button::new(RichText::new(text).font(strong(14.0)).color(p.text1)).fill(p.surface)
        .stroke(Stroke::new(1.0, p.field_border)).corner_radius(6).min_size(vec2(0.0, 40.0)))
}

fn link(ui: &mut Ui, p: &Palette, text: &str) -> egui::Response {
    ui.add(egui::Button::new(RichText::new(text).font(strong(14.0)).color(p.text1).underline()).frame(false))
}

fn hline(ui: &mut Ui, p: &Palette) {
    let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 1.0), Sense::hover());
    ui.painter().hline(r.x_range(), r.center().y, Stroke::new(1.0, p.line));
}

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

fn dot(ui: &mut Ui, color: Color32) {
    let (r, _) = ui.allocate_exact_size(Vec2::splat(8.0), Sense::hover());
    ui.painter().circle_filled(r.center(), 4.0, color);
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

fn short_path(p: &Path) -> String {
    let s = p.display().to_string();
    if let Some(home) = dirs::home_dir() {
        if let Ok(rest) = p.strip_prefix(&home) {
            return format!("~{}{}", std::path::MAIN_SEPARATOR, rest.display());
        }
    }
    s
}

fn config_path() -> Option<PathBuf> {
    dirs::config_dir().map(|d| d.join("Tarnkappe").join("app.json"))
}

fn load_config() -> Config {
    config_path().and_then(|p| std::fs::read_to_string(p).ok())
        .and_then(|s| serde_json::from_str(&s).ok()).unwrap_or_default()
}

fn default_workspace() -> PathBuf {
    dirs::document_dir().or_else(dirs::home_dir).unwrap_or_default().join("Tarnkappe")
}
