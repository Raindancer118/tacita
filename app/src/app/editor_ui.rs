//! Editor-Oberfläche: Werkzeugleiste, Seitenleiste mit Miniaturen, Zeichenfläche mit Zoom, Suche und Überblick.
//! Der Zustand (Balken, Freigaben, Rückgängig) liegt in crate::editor, hier nur Ansicht und Eingabe.

use std::collections::HashMap;

use egui::{Align, Color32, CornerRadius, CursorIcon, Key, Layout, Pos2, Rect, RichText, Sense, Stroke, TextureHandle,
           Ui, Vec2, pos2, vec2};
use egui::Widget;
use serde_json::json;

use super::{Page, TacitaApp, link, primary, secondary};
use crate::editor::{Editor, Handle, R, Tool};
use crate::theme::{Palette, sans, strong};

const THUMBS_W: f32 = 120.0;
const PANEL_W: f32 = 300.0;
const GAP: f32 = 16.0;
const SEARCH_ID: &str = "editor_suche";
/// Markierungen auf der Seite: das Papier ist in beiden Themen weiß, Theme-Farben wie die helle Tinte gingen unter
const PAPER_INK: Color32 = Color32::from_rgb(0x18, 0x1b, 0x1f);

/// Was gerade gezogen wird
#[derive(Debug, Clone, Copy, PartialEq, Default)]
enum Drag {
    #[default]
    None,
    /// neues Rechteck ab diesem Punkt (Seitenkoordinaten 0..1)
    Rect { from: (f32, f32) },
    /// Textmarker: erstes und aktuelles Wort
    Marker { anchor: usize, current: usize },
    /// eigener Balken: Anfasser, Startpunkt, Rechteck zu Beginn
    Box { i: usize, handle: Handle, from: (f32, f32), orig: R },
    Pan,
    Erase,
}

/// Ansicht des Editors: Zoom, Verschiebung, laufendes Ziehen. Gehört nicht zum Rückgängig-Stapel.
#[derive(Default)]
pub struct View {
    doc: String,
    /// 1 = Seite füllt die Breite der Zeichenfläche
    zoom: f32,
    zoom_target: f32,
    /// Lage der Seite relativ zur oberen linken Ecke der Zeichenfläche
    offset: Vec2,
    fitted_for: Option<(usize, u32)>,
    drag: Drag,
    discard_armed: Option<f64>,
    notice: Option<(String, f64)>,
    textures: HashMap<String, TextureHandle>,
    shortcuts: bool,
    /// Dokument, das gerade im Hintergrund gespeichert wird
    saving: Option<(String, f64)>,
    saved: Option<Saved>,
    /// Werkstatt-Szene beim Speichern: läuft nur, solange man auf diesem Dokument bleibt
    werk: Option<Werk>,
}

struct Werk {
    doc: String,
    start: f64,
    /// Ergebnis da, Sekunden nach dem Start
    ready: Option<f64>,
    ok: bool,
}

#[derive(Clone)]
struct Saved {
    doc: String,
    status: String,
    reasons: Vec<String>,
    out: String,
}

impl View {
    fn reset(&mut self, doc: &str) {
        // Speichern läuft im Hintergrund weiter, sein Ergebnis gilt auch nach erneutem Öffnen
        let (saving, saved) = (self.saving.take(), self.saved.take());
        let werk = self.werk.take().filter(|w| w.doc == doc);
        *self = View { doc: doc.to_string(), zoom: 1.0, zoom_target: 1.0, saving, saved, werk, ..Default::default() };
    }

    fn notify(&mut self, text: impl Into<String>, now: f64) {
        self.notice = Some((text.into(), now));
    }
}

/// Anzeigenamen der Fundarten
fn category_name(c: &str) -> String {
    match c {
        "PERSON" => "Namen",
        "ORGANISATION" => "Kliniken und Praxen",
        "ADRESSE" => "Adressen",
        "ORT" => "Orte",
        "KENNUMMER" => "Kennnummern",
        "TELEFON" => "Telefonnummern",
        "EMAIL" => "E-Mail-Adressen",
        "DATUM" => "Daten",
        "GEBURTSDATUM" => "Geburtsdaten",
        "BEGRIFF" => "Eigene Begriffe",
        "UNTERSCHRIFT" => "Unterschriften",
        "SELTEN" | "SELTENE_ERKRANKUNG" => "Seltene Erkrankungen",
        other => return other.chars().next().map_or(String::new(), |f| {
            f.to_string() + &other[f.len_utf8()..].to_lowercase()
        }),
    }.to_string()
}

impl TacitaApp {
    pub fn open_editor(&mut self, doc: &str) {
        self.queue_done = false;
        // Ungespeicherte Änderungen am selben Dokument bleiben erhalten. Ein anderes Dokument mit Änderungen wird
        // vorher still gespeichert, so geht nie etwas verloren und es gibt keine Rückfrage.
        let keep = self.model.editor.as_ref().is_some_and(|e| e.doc == doc && e.dirty());
        if !keep && self.model.editor.as_ref().is_some_and(|e| e.dirty()) && !self.model.running {
            let now = self.repaint.as_ref().map_or(0.0, |c| c.input(|i| i.time));
            self.save_editor(now, false);
        }
        if !keep {
            self.model.editor = None;
            self.editor_view.reset(doc);
            self.send(json!({"cmd": "doc_detail", "doc": doc}));
        }
        self.page = Page::Bearbeiten;
    }

    /// Kopfzeile: zurück, Stelle in der Warteschlange, Dokument, Seite | Status, Speichern, Fertig, weiter
    pub(super) fn editor_header(&mut self, ui: &mut Ui, p: &Palette, now: f64) {
        let (rect, _) = ui.allocate_exact_size(vec2(ui.available_width(), 64.0), Sense::hover());
        ui.painter().hline(rect.x_range(), rect.bottom(), Stroke::new(1.0, p.line));
        let mut left = ui.new_child(egui::UiBuilder::new().max_rect(rect).layout(Layout::left_to_right(Align::Center)));
        if link(&mut left, p, "← Dokumente").clicked() {
            self.page = Page::Pruefliste;
        }
        let Some(e) = self.model.editor.clone() else { return };
        let pos = self.queue.iter().position(|d| *d == e.doc);
        let (alt_left, alt_right) = ui.input(|i| (i.modifiers.alt && i.key_pressed(Key::ArrowLeft),
                                                  i.modifiers.alt && i.key_pressed(Key::ArrowRight)));
        left.add_space(12.0);
        left.spacing_mut().item_spacing.x = 2.0;
        if let Some(i) = pos.filter(|_| self.queue.len() > 1) {
            let n = self.queue.len();
            if icon_button(&mut left, p, egui::include_image!("../../assets/icons/chevron-left.svg"),
                           "Voriges Dokument  Alt+←", false, i > 0).clicked() || (alt_left && i > 0) {
                self.goto_doc(self.queue[i - 1].clone(), now);
                return;
            }
            left.label(RichText::new(format!("{} von {}", i + 1, n)).font(sans(14.0)).color(p.text2));
            if icon_button(&mut left, p, egui::include_image!("../../assets/icons/chevron-right.svg"),
                           "Nächstes Dokument  Alt+→", false, i + 1 < n).clicked() || (alt_right && i + 1 < n) {
                self.goto_doc(self.queue[i + 1].clone(), now);
                return;
            }
            left.add_space(12.0);
        }
        let name = e.doc.rsplit('/').next().unwrap_or(&e.doc).to_string();
        left.scope(|ui| {
            ui.set_max_width(320.0);
            ui.add(egui::Label::new(RichText::new(&name).font(strong(17.0)).color(p.text1)).truncate()).on_hover_text(&e.doc);
        });
        if e.pages.len() > 1 {
            left.add_space(12.0);
            let cur = e.current();
            if icon_button(&mut left, p, egui::include_image!("../../assets/icons/chevron-up.svg"), "Vorige Seite  Bild ↑",
                           false, cur > 0).clicked() {
                self.editor_mut().page = cur - 1;
            }
            left.label(RichText::new(format!("Seite {} von {}", cur + 1, e.pages.len())).font(sans(14.0)).color(p.text2));
            if icon_button(&mut left, p, egui::include_image!("../../assets/icons/chevron-down.svg"), "Nächste Seite  Bild ↓",
                           false, cur + 1 < e.pages.len()).clicked() {
                self.editor_mut().page = cur + 1;
            }
        }

        let mut right = ui.new_child(egui::UiBuilder::new().max_rect(rect).layout(Layout::right_to_left(Align::Center)));
        let running = self.model.running;
        let has_next = pos.is_some_and(|i| i + 1 < self.queue.len());
        let label = if has_next { "Fertig, weiter" } else { "Fertig" };
        let done = right.add_enabled_ui(!running, |ui| primary(ui, p, label)).inner;
        let done = if running {
            done.on_disabled_hover_text("Erst wenn der laufende Durchgang fertig ist")
        } else {
            done.on_hover_text("Speichert, merkt das Dokument als von Ihnen geprüft und öffnet das nächste  Strg+Enter")
        };
        let (ctrl_enter, ctrl_s) = ui.input(|i| (i.modifiers.command && i.key_pressed(Key::Enter),
                                                 i.modifiers.command && i.key_pressed(Key::S)));
        if !running && (done.clicked() || ctrl_enter) {
            self.finish_and_next(now);
            return;
        }
        if e.dirty() {
            right.add_space(8.0);
            let save = right.add_enabled_ui(!running, |ui| secondary(ui, p, "Speichern")).inner
                .on_hover_text("Schreibt die geschwärzte Datei mit Ihren Änderungen  Strg+S");
            if !running && (save.clicked() || ctrl_s) {
                self.save_editor(now, false);
                return;
            }
            right.add_space(12.0);
            let armed = self.editor_view.discard_armed.is_some_and(|t| now - t < 4.0);
            let label = if armed { "Wirklich verwerfen?" } else { "Verwerfen" };
            if link(&mut right, p, label).on_hover_text("Alle Änderungen seit dem letzten Speichern verwerfen").clicked() {
                if armed {
                    self.editor_view.discard_armed = None;
                    self.model.editor = None;
                    let doc = e.doc.clone();
                    self.open_editor(&doc);
                } else {
                    self.editor_view.discard_armed = Some(now);
                }
            }
            right.add_space(12.0);
            right.label(RichText::new("Geändert").font(sans(13.0)).color(p.text3));
            let (r, _) = right.allocate_exact_size(vec2(8.0, 8.0), Sense::hover());
            right.painter().circle_filled(r.center(), 3.5, p.warn);
        } else if ctrl_s && !running {
            self.save_editor(now, false);
        }
        if self.editor_view.saving.is_some() {
            right.add_space(12.0);
            right.label(RichText::new("Wird gespeichert").font(sans(13.0)).color(p.text3));
            right.add(egui::Spinner::new().size(14.0).color(p.text3));
        } else if let Some(sv) = self.editor_view.saved.clone().filter(|sv| sv.doc == e.doc && !e.dirty()) {
            right.add_space(12.0);
            if !sv.out.is_empty() && link(&mut right, p, "Ergebnis öffnen").clicked() {
                let _ = open::that(self.workspace.join("Ausgang").join(format!("{}.pdf", sv.out)));
            }
            right.add_space(8.0);
            let (text, color, tip) = if sv.status == "OK" {
                ("Gespeichert", p.ok, String::new())
            } else {
                ("Gespeichert, bitte prüfen", p.warn,
                 if sv.reasons.is_empty() { "Bitte das Ergebnis ansehen".to_string() } else { sv.reasons.join("\n") })
            };
            let l = right.label(RichText::new(text).font(sans(13.0)).color(p.text2));
            if !tip.is_empty() {
                l.on_hover_text(tip);
            }
            let (r, _) = right.allocate_exact_size(vec2(8.0, 8.0), Sense::hover());
            right.painter().circle_filled(r.center(), 3.5, color);
        }
    }

    /// Speichern schreibt nur dieses Dokument neu (Funde des letzten Laufs plus Entscheidungen, mit Gegenprüfung).
    /// Hat sich das Original seitdem geändert, startet die Engine von selbst einen vollen Lauf.
    fn save_editor(&mut self, now: f64, checked: bool) {
        if let Some(e) = self.model.editor.as_mut() {
            let mut cmd = e.command();
            cmd["apply"] = json!(true);
            if checked {
                cmd["geprueft"] = json!(true);
            }
            e.mark_saved();
            self.editor_view.saving = Some((e.doc.clone(), now));
            self.editor_view.werk = Some(Werk { doc: e.doc.clone(), start: now, ready: None, ok: true });
            self.editor_view.saved = None;
            self.send(cmd);
        }
    }

    /// Wie »Auto Advance« in Lightroom: Entscheidung und nächster Schritt in einem. Gespeichert wird im Hintergrund.
    fn finish_and_next(&mut self, now: f64) {
        let Some(doc) = self.model.editor.as_ref().map(|e| e.doc.clone()) else { return };
        self.save_editor(now, true);
        let next = self.queue.iter().position(|d| *d == doc).and_then(|i| self.queue.get(i + 1)).cloned();
        match next {
            Some(n) => self.open_editor(&n),
            None => {
                self.model.editor = None;
                self.queue_done = true;
                self.page = Page::Pruefliste;
            }
        }
    }

    /// Blättern speichert Geändertes still mit, statt nachzufragen
    fn goto_doc(&mut self, doc: String, _now: f64) {
        self.open_editor(&doc); // speichert Geändertes selbst
    }

    pub(super) fn editor_event(&mut self, ev: &crate::model::Event) {
        use crate::model::Event;
        match ev {
            Event::ManualApplied { doc, status, reasons, out } => {
                if self.editor_view.saving.as_ref().is_some_and(|(d, _)| d == doc) {
                    self.editor_view.saving = None;
                }
                self.editor_view.saved = Some(Saved { doc: doc.clone(), status: status.clone(), reasons: reasons.clone(),
                                                      out: out.clone() });
                let now = self.repaint.as_ref().map_or(0.0, |c| c.input(|i| i.time));
                if let Some(w) = self.editor_view.werk.as_mut().filter(|w| &w.doc == doc && w.ready.is_none()) {
                    w.ready = Some((now - w.start).max(0.0));
                    w.ok = status == "OK";
                }
            }
            Event::Phase { .. } => {
                // Original geändert: die Engine schwärzt im vollen Lauf neu. Zur Live-Seite nur, wenn man noch
                // auf genau diesem Dokument ist, sonst würde sie einen mitten aus dem nächsten reißen.
                self.editor_view.werk = None;
                if let Some((d, _)) = self.editor_view.saving.take()
                    && self.page == Page::Bearbeiten && self.model.editor.as_ref().is_some_and(|e| e.doc == d) {
                    self.page = Page::Live;
                }
            }
            Event::Error { .. } => {
                self.editor_view.saving = None;
                self.editor_view.werk = None;
            }
            _ => {}
        }
    }

    /// Der Editor füllt den ganzen Inhaltsbereich, ohne äußeres Scrollen
    pub(super) fn bearbeiten(&mut self, ui: &mut Ui, p: &Palette, now: f64) {
        let Some(doc) = self.model.editor.as_ref().map(|e| e.doc.clone()) else {
            ui.add_space(24.0);
            ui.horizontal(|ui| {
                ui.add(egui::Spinner::new().size(16.0).color(p.live));
                ui.label(RichText::new("Dokument wird geladen").font(sans(15.0)).color(p.text2));
            });
            return;
        };
        if self.editor_view.doc != doc {
            self.editor_view.reset(&doc);
        }
        if self.model.editor.as_ref().is_some_and(|e| e.pages.is_empty()) {
            ui.label(RichText::new("Das Dokument hat keine Seiten").color(p.text3));
            return;
        }
        self.editor_keys(ui, now);

        ui.add_space(8.0);
        self.toolbar(ui, p);
        ui.add_space(8.0);
        let area = ui.available_rect_before_wrap();
        let thumbs = Rect::from_min_size(area.min, vec2(THUMBS_W, area.height()));
        let panel = Rect::from_min_max(pos2(area.right() - PANEL_W, area.top()), area.max);
        let canvas = Rect::from_min_max(pos2(thumbs.right() + GAP, area.top()), pos2(panel.left() - GAP, area.bottom() - 12.0));
        self.thumbnails(ui, p, thumbs);
        self.canvas(ui, p, canvas, now);
        self.side_panel(ui, p, panel, now);
        ui.allocate_rect(area, Sense::hover());
    }

    fn editor_mut(&mut self) -> &mut Editor {
        self.model.editor.as_mut().expect("Editor offen")
    }

    // ------------------------------------------------------------------ Tastatur

    fn editor_keys(&mut self, ui: &mut Ui, now: f64) {
        let typing = ui.ctx().memory(|m| m.focused().is_some()) && ui.ctx().egui_wants_keyboard_input();
        let (cmd, shift) = ui.input(|i| (i.modifiers.command, i.modifiers.shift));
        let pressed = |k: Key| ui.input(|i| i.key_pressed(k));
        if cmd && pressed(Key::F) {
            ui.ctx().memory_mut(|m| m.request_focus(egui::Id::unique(SEARCH_ID)));
            return;
        }
        if typing {
            if pressed(Key::Escape) {
                ui.ctx().memory_mut(|m| m.surrender_focus(egui::Id::unique(SEARCH_ID)));
            }
            return;
        }
        let e = self.editor_mut();
        if cmd && (pressed(Key::Z) && shift || pressed(Key::Y)) {
            e.redo();
        } else if cmd && pressed(Key::Z) {
            e.undo();
        } else if !cmd {
            for (k, t) in [(Key::R, Tool::Rechteck), (Key::T, Tool::Textmarker), (Key::V, Tool::Auswahl),
                           (Key::E, Tool::Radierer)] {
                if pressed(k) {
                    e.tool = t;
                }
            }
            if pressed(Key::O) {
                e.ergebnis = !e.ergebnis;
            }
            if pressed(Key::N) {
                e.next_finding(false, shift);
            }
            if pressed(Key::U) {
                e.next_finding(true, shift);
            }
            if pressed(Key::PageDown) && e.current() + 1 < e.pages.len() {
                e.page = e.current() + 1;
            }
            if pressed(Key::PageUp) {
                e.page = e.current().saturating_sub(1);
            }
            if pressed(Key::Home) {
                e.page = 0;
            }
            if pressed(Key::End) {
                e.page = e.pages.len() - 1;
            }
            if let Some(i) = e.selected {
                if pressed(Key::Delete) || pressed(Key::Backspace) {
                    e.remove_box(i);
                } else {
                    let step = if shift { 0.01 } else { 0.002 };
                    let d = [(Key::ArrowLeft, -step, 0.0), (Key::ArrowRight, step, 0.0), (Key::ArrowUp, 0.0, -step),
                             (Key::ArrowDown, 0.0, step)];
                    for (k, dx, dy) in d {
                        if pressed(k) {
                            let r = Editor::dragged(e.hinzu[i].1, Handle::Move, dx, dy);
                            e.checkpoint();
                            e.set_box(i, r);
                        }
                    }
                }
            }
            if pressed(Key::Escape) {
                e.selected = None;
                self.editor_view.drag = Drag::None;
            }
            let zoom_in = ui.input(|i| i.key_pressed(Key::Plus) || i.key_pressed(Key::Equals));
            if zoom_in {
                self.editor_view.zoom_target = (self.editor_view.zoom_target * 1.25).min(6.0);
            }
            if pressed(Key::Minus) {
                self.editor_view.zoom_target = (self.editor_view.zoom_target / 1.25).max(0.3);
            }
            if pressed(Key::Num0) {
                self.editor_view.fitted_for = None;
            }
        }
        let _ = now;
    }

    // ------------------------------------------------------------------ Werkzeugleiste

    /// Icon-Gruppen wie in Acrobat oder Figma: Werkzeuge, Verlauf, Seite | Zoom, Ansicht. Name und Kürzel im Tooltip.
    fn toolbar(&mut self, ui: &mut Ui, p: &Palette) {
        let e = self.model.editor.clone().expect("Editor offen");
        let (bar, _) = ui.allocate_exact_size(vec2(ui.available_width(), 44.0), Sense::hover());
        ui.painter().rect_filled(bar, CornerRadius::same(8), p.surface);
        ui.painter().rect_stroke(bar, CornerRadius::same(8), Stroke::new(1.0, p.line), egui::StrokeKind::Inside);
        let inner = bar.shrink2(vec2(6.0, 4.0));
        let mut left = ui.new_child(egui::UiBuilder::new().max_rect(inner).layout(Layout::left_to_right(Align::Center)));
        left.spacing_mut().item_spacing.x = 2.0;
        let tools = [
            (Tool::Rechteck, egui::include_image!("../../assets/icons/rectangle-horizontal.svg"), "Rechteck schwärzen  R"),
            (Tool::Textmarker, egui::include_image!("../../assets/icons/highlighter.svg"), "Textmarker: Wörter überstreichen  T"),
            (Tool::Auswahl, egui::include_image!("../../assets/icons/hand.svg"), "Verschieben: Balken und Seite  V"),
            (Tool::Radierer, egui::include_image!("../../assets/icons/eraser.svg"), "Radierer: Balken entfernen, Funde freigeben  E"),
        ];
        for (tool, icon, tip) in tools {
            if icon_button(&mut left, p, icon, tip, e.tool == tool, true).clicked() {
                self.editor_mut().tool = tool;
            }
        }
        separator(&mut left, p);
        if icon_button(&mut left, p, egui::include_image!("../../assets/icons/undo-2.svg"), "Rückgängig  Strg+Z", false,
                       e.can_undo()).clicked() {
            self.editor_mut().undo();
        }
        if icon_button(&mut left, p, egui::include_image!("../../assets/icons/redo-2.svg"), "Wiederholen  Strg+Umschalt+Z",
                       false, e.can_redo()).clicked() {
            self.editor_mut().redo();
        }
        separator(&mut left, p);
        if text_icon_button(&mut left, p, egui::include_image!("../../assets/icons/file.svg"), "Ganze Seite",
                            "Die ganze Seite schwärzen").clicked() {
            self.editor_mut().whole_page();
        }

        let mut right = ui.new_child(egui::UiBuilder::new().max_rect(inner).layout(Layout::right_to_left(Align::Center)));
        right.spacing_mut().item_spacing.x = 2.0;
        let views = [(true, egui::include_image!("../../assets/icons/eye.svg"), "Ergebnis", "So wird es ausgegeben  O"),
                     (false, egui::include_image!("../../assets/icons/pencil.svg"), "Bearbeiten", "Funde und Balken bearbeiten")];
        for (result, icon, label, tip) in views {
            if text_toggle(&mut right, p, icon, label, tip, e.ergebnis == result).clicked() {
                self.editor_mut().ergebnis = result;
            }
        }
        separator(&mut right, p);
        if icon_button(&mut right, p, egui::include_image!("../../assets/icons/move-horizontal.svg"), "Seitenbreite  0", false, true)
            .clicked() {
            self.editor_view.fitted_for = None;
        }
        if icon_button(&mut right, p, egui::include_image!("../../assets/icons/zoom-in.svg"), "Vergrößern  + oder Strg+Mausrad",
                       false, self.editor_view.zoom_target < 6.0).clicked() {
            self.editor_view.zoom_target = (self.editor_view.zoom_target * 1.25).min(6.0);
        }
        let (r, _) = right.allocate_exact_size(vec2(48.0, 32.0), Sense::hover());
        right.painter().text(r.center(), egui::Align2::CENTER_CENTER, format!("{:.0} %", self.editor_view.zoom * 100.0),
                             sans(13.0), p.text2);
        if icon_button(&mut right, p, egui::include_image!("../../assets/icons/zoom-out.svg"), "Verkleinern  −", false,
                       self.editor_view.zoom_target > 0.3).clicked() {
            self.editor_view.zoom_target = (self.editor_view.zoom_target / 1.25).max(0.3);
        }
    }

    // ------------------------------------------------------------------ Miniaturen

    fn thumbnails(&mut self, ui: &mut Ui, p: &Palette, rect: Rect) {
        let e = self.model.editor.clone().expect("Editor offen");
        let mut child = ui.new_child(egui::UiBuilder::new().max_rect(rect).layout(Layout::top_down(Align::Min)));
        egui::ScrollArea::vertical().id_salt("editor_miniaturen").auto_shrink([false, false]).show(&mut child, |ui| {
            for (i, pg) in e.pages.iter().enumerate() {
                let Some(tex) = self.editor_texture(ui.ctx(), &pg.image) else { continue };
                let w = rect.width() - 16.0;
                let size = vec2(w, w * tex.size_vec2().y / tex.size_vec2().x);
                let (r, resp) = ui.allocate_exact_size(size, Sense::click());
                let painter = ui.painter().with_clip_rect(r);
                painter.image(tex.id(), r, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
                let to = |b: &R| Rect::from_min_max(pos2(r.left() + b[0] * r.width(), r.top() + b[1] * r.height()),
                                                    pos2(r.left() + b[2] * r.width(), r.top() + b[3] * r.height()));
                for b in pg.boxes.iter().filter(|b| !e.frei.contains(&b.key)) {
                    painter.rect_filled(to(&b.rect), CornerRadius::ZERO, p.redact);
                }
                for (_, h) in e.hinzu.iter().filter(|(q, _)| *q == pg.page) {
                    painter.rect_filled(to(h), CornerRadius::ZERO, p.redact);
                }
                let sel = i == e.current();
                ui.painter().rect_stroke(r, CornerRadius::ZERO, Stroke::new(if sel { 2.0 } else { 1.0 },
                    if sel { p.ink } else if resp.hovered() { p.line_strong } else { p.line }), egui::StrokeKind::Outside);
                if resp.clicked() {
                    self.editor_mut().page = i;
                    self.editor_view.fitted_for = None;
                }
                ui.label(RichText::new(format!("{}", pg.page + 1)).font(if sel { strong(12.0) } else { sans(12.0) })
                    .color(if sel { p.text1 } else { p.text3 }));
                ui.add_space(8.0);
            }
        });
    }

    fn editor_texture(&mut self, ctx: &egui::Context, path: &str) -> Option<TextureHandle> {
        if let Some(t) = self.editor_view.textures.get(path) {
            return Some(t.clone());
        }
        let full = if std::path::Path::new(path).is_absolute() { path.into() } else { self.image_base.join(path) };
        let img = image::open(&full).ok()?.to_rgba8();
        let color = egui::ColorImage::from_rgba_unmultiplied([img.width() as usize, img.height() as usize], img.as_raw());
        let tex = ctx.load_texture(format!("editor:{path}"), color, egui::TextureOptions::LINEAR);
        self.editor_view.textures.insert(path.to_string(), tex.clone());
        Some(tex)
    }

    // ------------------------------------------------------------------ Zeichenfläche

    /// Speichern als kurze Szene über der Seite: Balken brennen ein, Metadaten gehen durch den Schredder, Haken.
    #[allow(clippy::too_many_arguments)]
    fn werkstatt(&mut self, ui: &Ui, p: &Palette, e: &crate::editor::Editor, painter: &egui::Painter, page_rect: Rect,
                 canvas: Rect, now: f64, to_screen: &dyn Fn(&[f32; 4]) -> Rect) {
        use crate::werkstatt as w;
        let Some(werk) = self.editor_view.werk.as_ref().filter(|w| w.doc == e.doc) else { return };
        let f = w::frame(now - werk.start, werk.ready, true, w::reduced_motion(ui.ctx()));
        if f.done {
            self.editor_view.werk = None;
            return;
        }
        let pg = &e.pages[e.current()];
        let mut bars: Vec<Rect> = pg.boxes.iter().filter(|b| !e.frei.contains(&b.key))
            .map(|b| to_screen(&b.rect).expand(1.0)).collect();
        bars.extend(e.hinzu.iter().filter(|(q, _)| *q == pg.page).map(|(_, h)| to_screen(h)));
        let visible = page_rect.intersect(canvas);
        w::burn(painter, visible, &bars, &f, p); // nur was man sieht, sonst ist die Linie meist unterhalb
        let slot = w::card_slot(visible);
        if let Some(k) = f.shred {
            w::shredder(&painter.with_clip_rect(visible), slot, k, p, f.alpha);
        }
        if let Some(k) = f.check {
            w::check(&painter.with_clip_rect(visible), slot.center(), k, werk.ok, p, f.alpha);
        }
        ui.ctx().request_repaint();
    }

    fn canvas(&mut self, ui: &mut Ui, p: &Palette, canvas: Rect, now: f64) {
        let e = self.model.editor.clone().expect("Editor offen");
        let pg = e.pages[e.current()].clone();
        ui.painter().rect_filled(canvas, CornerRadius::same(6), p.surface2);
        let Some(tex) = self.editor_texture(ui.ctx(), &pg.image) else {
            ui.painter().text(canvas.center(), egui::Align2::CENTER_CENTER, "Seite nicht verfügbar", sans(14.0), p.text3);
            return;
        };
        let img = tex.size_vec2();
        let base = (canvas.width() - 48.0).max(100.0) / img.x;
        let v = &mut self.editor_view;
        // Einpassen bei neuer Seite oder auf Wunsch: ganze Breite, oben bündig
        if v.fitted_for != Some((e.current(), canvas.width() as u32)) {
            v.fitted_for = Some((e.current(), canvas.width() as u32));
            v.zoom = 1.0;
            v.zoom_target = 1.0;
            v.offset = vec2((canvas.width() - img.x * base) / 2.0, 24.0);
        }
        let resp = ui.interact(canvas, egui::Id::unique("editor_flaeche"), Sense::click_and_drag());
        let hover = resp.hover_pos();

        // Zoom: Strg+Mausrad, Trackpad-Spreizen oder Tasten. Weich gedämpft und jederzeit umlenkbar, der Punkt
        // unter dem Zeiger bleibt stehen.
        if resp.hovered() {
            let (zd, scroll) = ui.input(|i| (i.zoom_delta(), i.smooth_scroll_delta));
            if zd != 1.0 {
                v.zoom_target = (v.zoom_target * zd).clamp(0.3, 6.0);
            } else if scroll != Vec2::ZERO {
                v.offset += scroll;
            }
        }
        let dt = ui.input(|i| i.stable_dt).min(0.05);
        if (v.zoom - v.zoom_target).abs() > 1e-4 {
            let z0 = v.zoom;
            let z1 = z0 + (v.zoom_target - z0) * (1.0 - (-dt * 18.0).exp());
            let z1 = if (z1 - v.zoom_target).abs() < 1e-3 { v.zoom_target } else { z1 };
            let pivot = hover.unwrap_or(canvas.center()) - canvas.min;
            v.offset = pivot - (pivot - v.offset) * (z1 / z0);
            v.zoom = z1;
            ui.ctx().request_repaint();
        }
        let scale = base * v.zoom;
        let size = img * scale;
        // Seite nie ganz aus dem Blick schieben
        v.offset.x = v.offset.x.clamp(-size.x + 80.0, canvas.width() - 80.0);
        v.offset.y = v.offset.y.clamp(-size.y + 80.0, canvas.height() - 80.0);
        let page_rect = Rect::from_min_size(canvas.min + v.offset, size);
        let to_page = |pos: Pos2| ((pos.x - page_rect.left()) / page_rect.width(), (pos.y - page_rect.top()) / page_rect.height());
        let to_screen = |r: &R| Rect::from_min_max(pos2(page_rect.left() + r[0] * page_rect.width(), page_rect.top() + r[1] * page_rect.height()),
                                                   pos2(page_rect.left() + r[2] * page_rect.width(), page_rect.top() + r[3] * page_rect.height()));
        // Ecken treffen sich mit 8 Pixeln Spielraum, egal wie groß gezoomt ist
        let tol = (8.0 / page_rect.width(), 8.0 / page_rect.height());

        // ---- Eingabe
        let (space, middle, shift) = ui.input(|i| (i.key_down(Key::Space), i.pointer.middle_down(), i.modifiers.shift));
        let page_no = pg.page;
        if resp.drag_started() {
            let start = resp.interact_pointer_pos().map(to_page).unwrap_or((0.0, 0.0));
            let own = e.own_at(page_no, start.0, start.1, tol);
            v.drag = if space || middle || (e.tool == Tool::Auswahl && own.is_none()) || e.ergebnis {
                Drag::Pan
            } else if e.tool == Tool::Radierer {
                Drag::Erase
            } else if let Some((i, handle)) = own {
                Drag::Box { i, handle, from: start, orig: e.hinzu[i].1 }
            } else if e.tool == Tool::Textmarker {
                match e.word_at(start.0, start.1) {
                    Some(w) => Drag::Marker { anchor: w, current: w },
                    None => Drag::Rect { from: start },
                }
            } else {
                Drag::Rect { from: start }
            };
            if let Drag::Box { i, .. } = v.drag {
                let ed = self.editor_mut();
                ed.checkpoint();
                ed.selected = Some(i);
            }
        }
        let v = &mut self.editor_view;
        let pointer = resp.interact_pointer_pos().or(hover);
        let mut preview: Vec<R> = vec![];
        match v.drag {
            Drag::Pan if resp.dragged() => v.offset += resp.drag_delta(),
            Drag::Rect { from } => {
                if let Some(pt) = pointer {
                    let to = to_page(pt);
                    preview.push(crate::editor::norm([from.0, from.1, to.0, to.1]));
                }
            }
            Drag::Marker { anchor, .. } => {
                if let Some(w) = pointer.and_then(|pt| { let q = to_page(pt); e.word_at(q.0, q.1) }) {
                    v.drag = Drag::Marker { anchor, current: w };
                }
                if let Drag::Marker { anchor, current } = v.drag {
                    preview = e.word_rects(anchor, current);
                }
            }
            Drag::Box { i, handle, from, orig } => {
                if let Some(pt) = pointer {
                    let q = to_page(pt);
                    let r = Editor::dragged(orig, handle, q.0 - from.0, q.1 - from.1);
                    self.model.editor.as_mut().unwrap().set_box(i, r);
                }
            }
            Drag::Erase => {
                if let Some(pt) = pointer {
                    let q = to_page(pt);
                    self.model.editor.as_mut().unwrap().erase_at(q.0, q.1);
                }
            }
            _ => {}
        }
        if resp.drag_stopped() {
            let drag = std::mem::take(&mut self.editor_view.drag);
            let ed = self.editor_mut();
            match drag {
                Drag::Rect { .. } => {
                    if let Some(r) = preview.first() {
                        ed.add_box(page_no, *r);
                    }
                }
                Drag::Marker { anchor, current } => {
                    let rects: Vec<(usize, R)> = ed.word_rects(anchor, current).into_iter().map(|r| (page_no, r)).collect();
                    ed.add_boxes(&rects);
                }
                _ => {}
            }
        }
        if resp.clicked() && !e.ergebnis
            && let Some(pt) = resp.interact_pointer_pos() {
                let q = to_page(pt);
                let ed = self.editor_mut();
                if ed.tool == Tool::Radierer {
                    ed.erase_at(q.0, q.1);
                } else if let Some((i, _)) = ed.own_at(page_no, q.0, q.1, tol) {
                    ed.selected = Some(i);
                } else if let Some(k) = ed.finding_at(q.0, q.1) {
                    ed.toggle(&k);
                    ed.selected = None;
                } else if ed.tool == Tool::Textmarker {
                    if let Some(w) = ed.word_at(q.0, q.1) {
                        let rects: Vec<(usize, R)> = ed.word_rects(w, w).into_iter().map(|r| (page_no, r)).collect();
                        ed.add_boxes(&rects);
                    }
                } else {
                    ed.selected = None;
                }
            }
        // Sprung zu einem Fund: ins Bild holen
        let e = self.model.editor.clone().expect("Editor offen");
        if let Some((pi, key)) = &e.focus
            && *pi == e.current()
                && let Some(b) = pg.boxes.iter().find(|b| &b.key == key) {
                    let r = to_screen(&b.rect);
                    if !canvas.shrink(24.0).contains_rect(r) && self.editor_view.drag == Drag::None
                        && !resp.dragged() && !ui.input(|i| i.pointer.any_pressed()) {
                        let want = canvas.center() - r.center();
                        let step = want * (1.0 - (-dt * 14.0).exp());
                        self.editor_view.offset += if want.length() < 1.0 { want } else { step };
                        ui.ctx().request_repaint();
                    }
                }

        // ---- Zeichnen
        let painter = ui.painter().with_clip_rect(canvas);
        painter.image(tex.id(), page_rect, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
        painter.rect_stroke(page_rect, CornerRadius::ZERO, Stroke::new(1.0, p.line), egui::StrokeKind::Outside);
        let hover_page = hover.map(to_page);
        let mut hovered_finding = None;
        for b in &pg.boxes {
            let r = to_screen(&b.rect).expand(1.0);
            let free = e.frei.contains(&b.key);
            if e.ergebnis {
                if !free {
                    painter.rect_filled(r, CornerRadius::ZERO, p.redact);
                }
                continue;
            }
            let hot = hover_page.is_some_and(|(x, y)| x >= b.rect[0] && x <= b.rect[2] && y >= b.rect[1] && y <= b.rect[3]);
            if hot {
                hovered_finding = Some(b.clone());
            }
            if free {
                painter.rect_stroke(r, CornerRadius::same(1), Stroke::new(if hot { 2.0 } else { 1.5 }, p.live),
                                    egui::StrokeKind::Outside);
            } else {
                painter.rect_filled(r, CornerRadius::same(1), Color32::from_black_alpha(if hot { 140 } else { 205 }));
                if b.unsicher {
                    painter.rect_stroke(r, CornerRadius::same(1), Stroke::new(1.5, p.warn), egui::StrokeKind::Outside);
                }
            }
            if e.focus.as_ref().is_some_and(|(pi, k)| *pi == e.current() && k == &b.key) {
                painter.rect_stroke(r.expand(4.0), CornerRadius::same(3), Stroke::new(2.0, PAPER_INK), egui::StrokeKind::Outside);
            }
        }
        let mut hovered_own = None;
        for (i, (q, h)) in e.hinzu.iter().enumerate() {
            if *q != page_no {
                continue;
            }
            let r = to_screen(h);
            if e.ergebnis {
                painter.rect_filled(r, CornerRadius::ZERO, p.redact);
                continue;
            }
            let hot = hover_page.is_some_and(|(x, y)| x >= h[0] && x <= h[2] && y >= h[1] && y <= h[3]);
            if hot {
                hovered_own = Some(i);
            }
            painter.rect_filled(r, CornerRadius::same(1), Color32::from_black_alpha(if hot { 150 } else { 205 }));
            let sel = e.selected == Some(i);
            painter.rect_stroke(r, CornerRadius::same(1), Stroke::new(if sel { 2.0 } else { 1.0 }, if sel { p.live } else { p.ink }),
                                egui::StrokeKind::Outside);
            if sel {
                for c in [r.left_top(), r.right_top(), r.left_bottom(), r.right_bottom()] {
                    let hr = Rect::from_center_size(c, Vec2::splat(9.0));
                    painter.rect_filled(hr, CornerRadius::same(2), p.surface);
                    painter.rect_stroke(hr, CornerRadius::same(2), Stroke::new(1.5, p.live), egui::StrokeKind::Inside);
                }
            }
        }
        self.werkstatt(ui, p, &e, &painter, page_rect, canvas, now, &to_screen);
        if !e.ergebnis {
            for (pi, a, b) in e.hits() {
                if pi != e.current() {
                    continue;
                }
                for r in e.word_rects(a, b) {
                    let sr = to_screen(&r).expand(2.0);
                    painter.rect_filled(sr, CornerRadius::same(2), PAPER_INK.gamma_multiply(0.12));
                    painter.rect_stroke(sr, CornerRadius::same(2), Stroke::new(2.0, PAPER_INK), egui::StrokeKind::Outside);
                }
            }
        }
        for r in &preview {
            let sr = to_screen(r);
            painter.rect_filled(sr, CornerRadius::same(1), Color32::from_black_alpha(150));
            painter.rect_stroke(sr, CornerRadius::same(1), Stroke::new(1.5, p.live), egui::StrokeKind::Outside);
        }

        // ---- Zeiger und Erklärung am Zeiger
        if let Some((x, y)) = hover_page.filter(|_| resp.hovered()) {
            let over_own = e.own_at(page_no, x, y, tol);
            let icon = match (self.editor_view.drag, e.tool, over_own) {
                (Drag::Pan, ..) => CursorIcon::Grabbing,
                _ if space || e.ergebnis => CursorIcon::Grab,
                (_, Tool::Radierer, _) => CursorIcon::PointingHand,
                (_, _, Some((_, Handle::TopLeft | Handle::BottomRight))) => CursorIcon::ResizeNwSe,
                (_, _, Some((_, Handle::TopRight | Handle::BottomLeft))) => CursorIcon::ResizeNeSw,
                (_, _, Some((_, Handle::Move))) => CursorIcon::Move,
                (_, Tool::Auswahl, None) => CursorIcon::Grab,
                (_, Tool::Textmarker, None) if e.word_at(x, y).is_some() => CursorIcon::Text,
                _ if hovered_finding.is_some() => CursorIcon::PointingHand,
                _ => CursorIcon::Crosshair,
            };
            ui.ctx().set_cursor_icon(icon);
            if self.editor_view.drag == Drag::None && !e.ergebnis {
                let tip = if let Some(b) = &hovered_finding {
                    let free = e.frei.contains(&b.key);
                    let what = if b.text.is_empty() { category_name(&b.category) } else {
                        format!("{} · {}", category_name(&b.category), b.text) };
                    let action = match (e.tool, free) {
                        (Tool::Radierer, false) => "Klick gibt frei",
                        (Tool::Radierer, true) => "freigegeben",
                        (_, false) => "Klick gibt frei",
                        (_, true) => "Klick schwärzt wieder",
                    };
                    Some(format!("{what}{}\n{action}", if b.unsicher { " · unsicher" } else { "" }))
                } else if hovered_own.is_some() {
                    Some(match e.tool {
                        Tool::Radierer => "Eigener Balken · Klick löscht".to_string(),
                        _ => "Eigener Balken · ziehen verschiebt, Entf löscht".to_string(),
                    })
                } else {
                    None
                };
                if let Some(t) = tip {
                    resp.clone().on_hover_ui_at_pointer(|ui| {
                        ui.label(RichText::new(t).font(sans(13.0)));
                    });
                }
            }
        }
        let _ = (shift, now);
    }

    // ------------------------------------------------------------------ rechte Spalte

    fn side_panel(&mut self, ui: &mut Ui, p: &Palette, rect: Rect, now: f64) {
        let mut child = ui.new_child(egui::UiBuilder::new().max_rect(rect).layout(Layout::top_down(Align::Min)));
        egui::ScrollArea::vertical().id_salt("editor_spalte").auto_shrink([false, false]).show(&mut child, |ui| {
            ui.set_max_width(rect.width());
            ui.spacing_mut().item_spacing.y = 8.0;

            let title = panel_title(ui, p, "Suchen und schwärzen");
            let mut search = self.model.editor.as_ref().map(|e| e.search.clone()).unwrap_or_default();
            let edit = ui.add(egui::TextEdit::singleline(&mut search).id(egui::Id::unique(SEARCH_ID))
                .hint_text("Name oder Begriff").desired_width(rect.width() - 4.0)
                .margin(egui::Margin { left: 34, right: 10, top: 8, bottom: 8 }))
                .labelled_by(title.id);
            egui::Image::new(egui::include_image!("../../assets/icons/search.svg")).tint(p.text3)
                .paint_at(ui, Rect::from_center_size(pos2(edit.rect.left() + 18.0, edit.rect.center().y), Vec2::splat(16.0)));
            if edit.changed() {
                self.editor_mut().search = search.clone();
            }
            let e = self.model.editor.clone().expect("Editor offen");
            let hits = e.hits();
            if !search.trim().is_empty() {
                let pages: std::collections::BTreeSet<usize> = hits.iter().map(|h| h.0).collect();
                let info = match (hits.len(), pages.len()) {
                    (0, _) => "Keine Treffer in diesem Dokument".to_string(),
                    (1, _) => "1 Treffer".to_string(),
                    (n, 1) => format!("{n} Treffer"),
                    (n, k) => format!("{n} Treffer auf {k} Seiten"),
                };
                ui.label(RichText::new(info).font(sans(13.0)).color(p.text3));
                let enter = edit.lost_focus() && ui.input(|i| i.key_pressed(Key::Enter));
                if !hits.is_empty() {
                    let label = if hits.len() == 1 { "Treffer schwärzen".to_string() } else { format!("{} Treffer schwärzen", hits.len()) };
                    if primary(ui, p, &label).clicked() || enter {
                        let n = self.editor_mut().redact_hits();
                        self.editor_view.notify(format!("{n} Stellen geschwärzt. Rückgängig mit Strg+Z."), now);
                    }
                }
                if link(ui, p, "In allen Dokumenten schwärzen").on_hover_text(
                    "Kommt in die Begriffe und gilt ab dem nächsten Lauf für den ganzen Bestand, auch mit Tipp- und Lesefehlern").clicked() {
                    let text = search.trim().to_string();
                    self.send(json!({"cmd": "add_term", "text": text}));
                    let n = self.editor_mut().redact_hits();
                    self.editor_view.notify(format!("»{text}« steht jetzt in den Begriffen. Hier {n} Stellen geschwärzt."), now);
                }
            }
            if let Some((t, at)) = &self.editor_view.notice
                && now - at < 5.0 {
                    ui.label(RichText::new(t).font(sans(13.0)).color(p.text2));
                    ui.ctx().request_repaint_after(std::time::Duration::from_millis(500));
                }

            ui.add_space(20.0);
            panel_title(ui, p, "Funde");
            let unsure = e.unsure_count();
            let focus_text = e.focus.as_ref().and_then(|(pi, k)| e.pages.get(*pi)?.boxes.iter().find(|b| &b.key == k).cloned());
            ui.horizontal(|ui| {
                ui.spacing_mut().item_spacing.x = 6.0;
                if unsure > 0 {
                    egui::Image::new(egui::include_image!("../../assets/icons/circle-alert.svg")).tint(p.warn)
                        .fit_to_exact_size(Vec2::splat(16.0)).ui(ui);
                }
                ui.label(RichText::new(if unsure == 0 { "Keine unsicheren Funde".to_string() }
                                       else { format!("{unsure} unsicher") }).font(sans(14.0)).color(p.text2));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    ui.spacing_mut().item_spacing.x = 2.0;
                    let what = if unsure > 0 { "unsicherer Fund" } else { "Fund" };
                    if icon_button(ui, p, egui::include_image!("../../assets/icons/chevron-down.svg"),
                                   &format!("Nächster {what}  {}", if unsure > 0 { "U" } else { "N" }), false, true).clicked() {
                        self.editor_mut().next_finding(unsure > 0, false);
                    }
                    if icon_button(ui, p, egui::include_image!("../../assets/icons/chevron-up.svg"),
                                   &format!("Voriger {what}  Umschalt+{}", if unsure > 0 { "U" } else { "N" }), false, true).clicked() {
                        self.editor_mut().next_finding(unsure > 0, true);
                    }
                });
            });
            if let Some(b) = focus_text {
                let free = e.frei.contains(&b.key);
                egui::Frame::NONE.fill(p.surface).stroke(Stroke::new(1.0, p.line)).corner_radius(6)
                    .inner_margin(12).show(ui, |ui| {
                        ui.set_width(rect.width() - 26.0);
                        ui.label(RichText::new(category_name(&b.category)).font(sans(12.0)).color(p.text3));
                        ui.label(RichText::new(if b.text.is_empty() { "—" } else { &b.text }).font(strong(15.0)).color(p.text1));
                        if b.unsicher {
                            ui.label(RichText::new("Die KI ist sich hier nicht sicher").font(sans(13.0)).color(p.text3));
                        }
                        let label = if free { "Wieder schwärzen" } else { "Freigeben" };
                        if secondary(ui, p, label).clicked() {
                            self.editor_mut().toggle(&b.key);
                        }
                    });
            }
            ui.add_space(4.0);
            for (cat, (n, free)) in e.counts() {
                ui.horizontal(|ui| {
                    ui.label(RichText::new(category_name(&cat)).font(sans(14.0)).color(p.text1));
                    let count = if free > 0 { format!("{n} · {free} frei") } else { n.to_string() };
                    ui.label(RichText::new(count).font(sans(13.0)).color(p.text3));
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        let all_free = free == n;
                        let label = if all_free { "Alle schwärzen" } else { "Alle freigeben" };
                        if ui.add(egui::Button::new(RichText::new(label).font(sans(13.0)).color(p.text2).underline())
                            .frame(false)).on_hover_text(category_name(&cat)).clicked() {
                            self.editor_mut().set_category(&cat, !all_free);
                        }
                    });
                });
            }
            let own = e.hinzu.len();
            if own > 0 {
                ui.label(RichText::new(if own == 1 { "1 eigener Balken".into() } else { format!("{own} eigene Balken") })
                    .font(sans(14.0)).color(p.text1));
            }

            ui.add_space(20.0);
            let open = self.editor_view.shortcuts;
            if text_toggle(ui, p, egui::include_image!("../../assets/icons/keyboard.svg"), "Tastenkürzel",
                           if open { "Ausblenden" } else { "Alle Kürzel zeigen" }, open).clicked() {
                self.editor_view.shortcuts = !open;
            }
            if open {
                egui::Grid::new("editor_kuerzel").num_columns(2).spacing(vec2(12.0, 6.0)).show(ui, |ui| {
                    for (k, what) in [("R T V E", "Rechteck, Textmarker, Verschieben, Radierer"),
                                      ("Strg+Z", "Rückgängig, mit Umschalt wiederholen"), ("Entf", "Balken löschen"),
                                      ("Pfeile", "Balken verschieben, mit Umschalt weiter"),
                                      ("N  U", "Nächster Fund, nächster unsicherer"), ("O", "Ergebnis zeigen"),
                                      ("Leertaste", "halten und ziehen bewegt die Seite"), ("Strg+Rad", "Zoomen"),
                                      ("Bild ↑ ↓", "Seite wechseln"), ("Strg+F", "Suchen"), ("Strg+S", "Speichern"), ("Strg+Enter", "Fertig, nächstes Dokument"),
                                      ("Alt+← →", "Voriges, nächstes Dokument")] {
                        ui.label(RichText::new(k).font(strong(12.0)).color(p.text2));
                        ui.add(egui::Label::new(RichText::new(what).font(sans(12.0)).color(p.text3)).wrap());
                        ui.end_row();
                    }
                });
            }
        });
    }
}

fn panel_title(ui: &mut Ui, p: &Palette, text: &str) -> egui::Response {
    ui.label(RichText::new(text).font(strong(15.0)).color(p.text1))
}

/// Quadratischer Icon-Knopf, 36 pt Trefferfläche. Gewählt: Tintenfläche wie die übrigen Umschalter der App.
fn icon_button(ui: &mut Ui, p: &Palette, icon: egui::ImageSource<'static>, tip: &str, selected: bool, enabled: bool)
               -> egui::Response {
    let (rect, resp) = ui.allocate_exact_size(vec2(36.0, 36.0), if enabled { Sense::click() } else { Sense::hover() });
    let hot = enabled && resp.hovered();
    if selected {
        ui.painter().rect_filled(rect, CornerRadius::same(6), p.ink);
    } else if hot {
        ui.painter().rect_filled(rect, CornerRadius::same(6), p.surface2);
    }
    let tint = if selected { p.on_ink } else if !enabled { p.line_strong } else if hot { p.text1 } else { p.text2 };
    egui::Image::new(icon).tint(tint).paint_at(ui, Rect::from_center_size(rect.center(), Vec2::splat(18.0)));
    let name = tip.split("  ").next().unwrap_or(tip).to_string();
    resp.widget_info(|| egui::WidgetInfo::selected(egui::Role::Button, enabled, selected, &name));
    if enabled { resp.on_hover_text(tip) } else { resp }
}

/// Icon mit Beschriftung, für Befehle, deren Icon allein nicht eindeutig ist
fn text_icon_button(ui: &mut Ui, p: &Palette, icon: egui::ImageSource<'static>, label: &str, tip: &str) -> egui::Response {
    text_toggle(ui, p, icon, label, tip, false)
}

fn text_toggle(ui: &mut Ui, p: &Palette, icon: egui::ImageSource<'static>, label: &str, tip: &str, selected: bool)
               -> egui::Response {
    let galley = ui.painter().layout_no_wrap(label.to_string(), sans(13.0), p.text1);
    let (rect, resp) = ui.allocate_exact_size(vec2(36.0 + galley.size().x + 4.0, 36.0), Sense::click());
    let hot = resp.hovered();
    if selected {
        ui.painter().rect_filled(rect, CornerRadius::same(6), p.ink);
    } else if hot {
        ui.painter().rect_filled(rect, CornerRadius::same(6), p.surface2);
    }
    let color = if selected { p.on_ink } else if hot { p.text1 } else { p.text2 };
    egui::Image::new(icon).tint(color)
        .paint_at(ui, Rect::from_center_size(pos2(rect.left() + 18.0, rect.center().y), Vec2::splat(16.0)));
    ui.painter().text(pos2(rect.left() + 32.0, rect.center().y), egui::Align2::LEFT_CENTER, label, sans(13.0), color);
    resp.widget_info(|| egui::WidgetInfo::selected(egui::Role::Button, true, selected, label));
    resp.on_hover_text(tip)
}

fn separator(ui: &mut Ui, p: &Palette) {
    let (r, _) = ui.allocate_exact_size(vec2(13.0, 24.0), Sense::hover());
    ui.painter().vline(r.center().x, r.y_range(), Stroke::new(1.0, p.line));
}

