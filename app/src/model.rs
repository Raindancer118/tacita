//! App-Zustand als Funktion der Engine-Ereignisse. Ohne Oberfläche testbar.

use std::collections::VecDeque;

use serde::Deserialize;

#[derive(Debug, Clone, Deserialize, PartialEq)]
#[serde(tag = "event", rename_all = "snake_case")]
pub enum Event {
    Ready {
        version: String,
        /// Dateiendungen, die die Engine lesen kann (».pdf«)
        #[serde(default)]
        formats: Vec<String>,
    },
    Phase { name: String, total: usize },
    /// seiten: Seiten des gerade fertigen Dokuments, für »Sekunden je Seite«
    Progress { phase: String, done: usize, total: usize, doc: String, #[serde(default)] seiten: usize },
    Preview { doc: String, page: usize, pages: usize, image: String, boxes: Vec<(f32, f32, f32, f32, String)> },
    /// Live-Ansicht vor dem Schwärzen: die Seite beim Lesen und mit den Funden der KI-Phasen
    Focus { phase: String, doc: String, pages: Vec<FocusPage> },
    /// Was gerade im Hintergrund passiert, etwa ein Modell laden. Leer: nichts Besonderes
    Detail { text: String },
    /// Woran die Engine gerade arbeitet (»Texterkennung Seite 3 von 7 · a.pdf«). Leer: nichts
    Activity { text: String },
    /// Ein Dokument zum Bearbeiten: Seiten, Funde des letzten Laufs, eigene Balken
    DocDetail { doc: String, pages: Vec<EditPage> },
    /// Miniaturen der ersten Seiten im Eingang
    Inbox { docs: Vec<InboxDoc>, #[serde(default)] total: usize, #[serde(default)] more: usize },
    DocDone { doc: String, status: String, #[serde(default)] reasons: Vec<String>, #[serde(default)] out: String,
              /// Bereinigter Fehlerbericht für fraw (nur bei FEHLER)
              #[serde(default)] bericht: Option<serde_json::Value> },
    /// Miniaturen der geschwärzten Ergebnisse, nur für angefragte Dokumente (Dokumente-Seite)
    Thumbs { items: Vec<InboxDoc> },
    /// »Speichern« im Editor: die Ausgabe dieses Dokuments ist neu geschrieben, ohne vollen Lauf
    ManualApplied { doc: String, status: String, #[serde(default)] reasons: Vec<String>, #[serde(default)] out: String },
    Done { summary: Summary },
    Stopped,
    State(Box<StateEv>),
    Error { message: String, #[serde(default)] bericht: Option<serde_json::Value> },
    Hardware(serde_json::Map<String, serde_json::Value>),
    Download {
        model: String,
        status: String,
        #[serde(default)]
        message: String,
        #[serde(default)]
        was: String,
        #[serde(default)]
        erledigt: u64,
        #[serde(default)]
        gesamt: u64,
    },
    #[serde(other)]
    Unknown,
}

#[derive(Debug, Clone, Deserialize, PartialEq)]
pub struct FocusPage {
    pub page: usize,
    pub image: String,
    #[serde(default)]
    pub boxes: Vec<(f32, f32, f32, f32, String)>,
    /// Was die festen Regeln schwärzen (Telefon, Nummern, Daten …), steht schon nach dem Lesen fest
    #[serde(default)]
    pub rules: Vec<(f32, f32, f32, f32, String)>,
}

#[derive(Debug, Clone, Deserialize, PartialEq)]
pub struct EditBox {
    pub key: String,
    pub rect: [f32; 4],
    #[serde(default)]
    pub label: String,
    #[serde(default)]
    pub category: String,
    #[serde(default)]
    pub text: String,
    #[serde(default)]
    pub frei: bool,
    /// Modell- oder Hinweiswort-Fund mit mäßiger Sicherheit: der Editor zeigt ihn zuerst
    #[serde(default)]
    pub unsicher: bool,
}

#[derive(Debug, Clone, Deserialize, PartialEq)]
pub struct EditPage {
    pub page: usize,
    pub image: String,
    #[serde(default)]
    pub boxes: Vec<EditBox>,
    #[serde(default)]
    pub manuell: Vec<[f32; 4]>,
    /// Gelesene Wörter in Lesereihenfolge: Text und Lage relativ zur aufrechten Seite (Textmarker, Suche)
    #[serde(default)]
    pub words: Vec<(String, f32, f32, f32, f32)>,
}

pub use crate::editor::Editor;

#[derive(Debug, Clone, Deserialize, PartialEq)]
pub struct InboxDoc {
    pub doc: String,
    pub image: String,
    #[serde(default)]
    pub pages: usize,
}

#[derive(Debug, Clone, Default, Deserialize, PartialEq)]
pub struct Summary {
    pub ok: usize,
    pub pruefen: usize,
    pub fehler: usize,
    #[serde(default)]
    pub fragen: usize,
    /// Was im Lauf fehlte, etwa ein nicht heruntergeladenes Sprachmodell
    #[serde(default)]
    pub hinweise: Vec<String>,
}

#[derive(Debug, Clone, Deserialize, PartialEq)]
pub struct StateEv {
    pub workspace: String,
    pub running: bool,
    pub inbox: usize,
    #[serde(default)]
    pub persons: Vec<String>,
    pub terms: Vec<TermEntry>,
    pub exceptions: Vec<String>,
    pub questions: Vec<Question>,
    pub documents: Vec<DocEntry>,
    #[serde(default)]
    pub options: std::collections::HashMap<String, serde_json::Value>,
    /// Ist das eingestellte KI-Modell schon geladen? Sonst zeigt die App die Ersteinrichtung.
    #[serde(default = "ja")]
    pub ki_ready: bool,
    #[serde(default)]
    pub ki_missing: Vec<String>,
    #[serde(default)]
    pub ki_missing_mb: u64,
    /// Mitgelieferte Fachwortliste, schützt vor Vermutungen der KI (* = beliebige Buchstaben)
    #[serde(default)]
    pub fachwoerter: Vec<String>,
}

fn ja() -> bool {
    true
}

impl Default for StateEv {
    fn default() -> Self {
        Self {
            workspace: String::new(), running: false, inbox: 0, persons: vec![], terms: vec![], exceptions: vec![],
            questions: vec![], documents: vec![], options: Default::default(), ki_ready: true, ki_missing: vec![], ki_missing_mb: 0,
            fachwoerter: vec![],
        }
    }
}

#[derive(Debug, Clone, Deserialize, PartialEq)]
pub struct TermEntry {
    pub text: String,
    pub category: String,
}

#[derive(Debug, Clone, Deserialize, PartialEq)]
pub struct Question {
    pub text: String,
    pub category: String,
    pub docs: usize,
    #[serde(default)]
    pub doc: String,
    #[serde(default)]
    pub context: String,
}

#[derive(Debug, Clone, Deserialize, PartialEq)]
pub struct DocEntry {
    pub doc: String,
    pub out: String,
    pub status: String,
    #[serde(default)]
    pub reasons: Vec<String>,
}

/// Was die Seite in der Live-Ansicht gerade zeigt.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum Mode {
    /// Lesen und Texterkennung: eine Scanlinie läuft über die Seite
    Scan,
    /// KI-Phasen: gefundene Stellen werden markiert, noch nicht geschwärzt
    Found,
    /// Fertig geschwärzt: die Balken werden wie mit einem Textmarker gezogen
    #[default]
    Final,
}

#[derive(Debug, Clone, PartialEq)]
pub struct PagePreview {
    pub doc: String,
    pub page: usize,
    pub pages: usize,
    pub image: String,
    pub boxes: Vec<(f32, f32, f32, f32, String)>,
    pub rules: Vec<(f32, f32, f32, f32, String)>,
    pub mode: Mode,
    pub phase: String,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Lane {
    pub name: String,
    pub done: usize,
    pub total: usize,
    pub started: f64,
}

impl Lane {
    pub fn eta_seconds(&self, now: f64) -> Option<f64> {
        if self.done < 3 || self.done >= self.total {
            return None;
        }
        let rate = self.done as f64 / (now - self.started).max(0.001);
        Some((self.total - self.done) as f64 / rate)
    }
}

/// Phasen, die parallel laufen können
pub fn parallel_phase(name: &str) -> bool {
    matches!(name, "ki" | "deid" | "sprachmodell" | "sprachmodell2")
}

#[derive(Debug, Clone, PartialEq)]
pub struct Recent {
    pub doc: String,
    pub status: String,
}

/// Die Live-Ansicht zeigt jedes Dokument mindestens so lange, bis seine Balken gezogen sind. Bei tausenden
/// Dokumenten wird nur das jeweils neueste nachgezogen, der Rest fließt in Fortschritt und Liste.
pub const HOLD_SECONDS: f64 = 1.6;
/// Längste Textmarker-Animation je Seite, egal wie viele Balken
pub const WIPE_MAX_SECONDS: f64 = 4.0;
/// Pause nach dem letzten Strich einer Seite, bevor die nächste Seite oder das nächste Dokument kommt
pub const PAGE_PAUSE: f64 = 1.4;
/// So lange bleibt eine Seite mit markierten KI-Funden stehen
pub const FOUND_HOLD: f64 = 2.0;

/// Start und Dauer je Balken (in Lesereihenfolge): ein Strich nach dem anderen, breite Balken dauern länger,
/// der nächste setzt kurz vor dem Ende des vorigen an. Viele Balken werden gemeinsam schneller.
pub fn wipe_schedule(boxes: &[(f32, f32, f32, f32, String)]) -> Vec<(f64, f64)> {
    let mut out = Vec::with_capacity(boxes.len());
    let mut t = 0.0;
    for b in boxes {
        let d = 0.22 + 0.7 * (b.2 - b.0).clamp(0.0, 1.0) as f64;
        out.push((t, d));
        t += d * 0.85;
    }
    let total = out.last().map_or(0.0, |(s, d)| s + d);
    if total > WIPE_MAX_SECONDS {
        let k = WIPE_MAX_SECONDS / total;
        out.iter_mut().for_each(|(s, d)| {
            *s *= k;
            *d *= k;
        });
    }
    out
}

/// Balken in Lesereihenfolge: Zeile für Zeile, in der Zeile von links nach rechts.
pub fn reading_order(boxes: &mut [(f32, f32, f32, f32, String)]) {
    // Zeilenraster statt »fast gleiche Höhe«: der Vergleich muss eine echte Ordnung sein
    let key = |x: &(f32, f32, f32, f32, String)| ((((x.1 + x.3) / 2.0) / 0.012).round() as i64, (x.0 * 10000.0) as i64);
    boxes.sort_by_key(key);
}

#[derive(Debug, Default)]
pub struct Model {
    pub version: Option<String>,
    pub formats: Vec<String>,
    pub state: StateEv,
    pub running: bool,
    pub phase: Option<String>,
    pub phase_started: f64,
    pub done: usize,
    pub total: usize,
    pub current_doc: String,
    pub shown: Vec<PagePreview>,
    pub shown_since: f64,
    /// So lange bleibt die gezeigte Seite mindestens stehen (länger bei vielen Balken)
    pub shown_hold: f64,
    /// Gleichzeitig laufende Modell-Phasen (KI auf der CPU, Sprachmodell auf der GPU)
    pub lanes: Vec<Lane>,
    /// Seiten je Phase, die in diesem Lauf schon fertig sind (für »Sekunden je Seite«)
    pub pages_done: std::collections::HashMap<String, usize>,
    pub detail: String,
    /// Seit wann die aktuelle Meldung steht (für »· 1:42«)
    pub detail_since: f64,
    pub activity: String,
    pub activity_since: f64,
    pub inbox: Vec<InboxDoc>,
    /// Ergebnis-Miniaturen je Dokument; fehlt ein Eintrag, ist er noch nicht angefragt oder unterwegs
    pub doc_thumbs: std::collections::HashMap<String, InboxDoc>,
    pub inbox_total: usize,
    pub inbox_more: usize,
    pub editor: Option<Editor>,
    pub pending: Vec<PagePreview>,
    pub recent: VecDeque<Recent>,
    pub summary: Option<Summary>,
    pub error: Option<String>,
    pub stopped: bool,
    /// Anhalten ist angefordert, die Engine beendet noch die laufenden Dokumente
    pub stopping: bool,
    pub hardware: Option<serde_json::Map<String, serde_json::Value>>,
    /// Modell -> Status des Downloads ("läuft", "fertig", "fehler")
    pub downloads: std::collections::HashMap<String, String>,
    /// Modell -> (erledigt, gesamt, was gerade lädt)
    pub download_progress: std::collections::HashMap<String, (u64, u64, String)>,
}

impl Model {
    /// Zeile am Spinner: eine Wartemeldung (Modell laden) hat Vorrang, sonst die aktuelle Arbeit, mit Startzeit.
    pub fn status_line(&self) -> Option<(&str, f64)> {
        if !self.detail.is_empty() {
            Some((&self.detail, self.detail_since))
        } else if !self.activity.is_empty() {
            Some((&self.activity, self.activity_since))
        } else {
            None
        }
    }

    pub fn apply(&mut self, ev: Event, now: f64) {
        match ev {
            Event::Ready { version, formats } => {
                self.version = Some(version);
                self.formats = formats;
            }
            Event::Phase { name, total } => {
                self.pages_done.insert(name.clone(), 0);
                if parallel_phase(&name) {
                    // Läuft noch das Lesen, wenn die KI dazukommt, bekommt es eine eigene Zeile
                    if let Some(cur) = self.phase.clone().filter(|c| !parallel_phase(c) && self.done < self.total)
                        && !self.lanes.iter().any(|l| l.name == cur) {
                            self.lanes.push(Lane { name: cur, done: self.done, total: self.total,
                                                   started: self.phase_started });
                        }
                    self.lanes.retain(|l| l.name != name && l.done < l.total);
                    self.lanes.push(Lane { name: name.clone(), done: 0, total, started: now });
                } else {
                    self.lanes.clear();
                }
                if !self.running {
                    self.recent.clear();
                    self.stopping = false;
                }
                self.running = true;
                self.summary = None;
                self.stopped = false;
                self.phase = Some(name);
                self.phase_started = now;
                self.done = 0;
                self.total = total;
            }
            Event::Progress { phase, done, total, doc, seiten } => {
                *self.pages_done.entry(phase.clone()).or_default() += seiten;
                if let Some(l) = self.lanes.iter_mut().find(|l| l.name == phase) {
                    l.done = done;
                    l.total = total;
                }
                self.phase = Some(phase);
                self.done = done;
                self.total = total;
                self.current_doc = doc;
            }
            Event::Preview { doc, page, pages, image, boxes } => {
                let mut boxes = boxes;
                reading_order(&mut boxes);
                let p = PagePreview { doc, page, pages, image, boxes, rules: vec![], mode: Mode::Final,
                                     phase: "schwaerzen".into() };
                if self.pending.first().is_some_and(|x| x.doc != p.doc || x.mode != Mode::Final) {
                    self.pending.clear(); // ein neueres Dokument ersetzt das wartende
                }
                self.pending.push(p);
                self.promote(now);
            }
            Event::Focus { phase, doc, pages } => {
                let mode = if phase == "lesen" { Mode::Scan } else { Mode::Found };
                let n = pages.len();
                self.pending = pages
                    .into_iter()
                    .map(|fp| {
                        let mut boxes = fp.boxes;
                        reading_order(&mut boxes);
                        PagePreview { doc: doc.clone(), page: fp.page, pages: n, image: fp.image, boxes,
                                      rules: fp.rules, mode, phase: phase.clone() }
                    })
                    .collect();
                self.promote(now);
            }
            Event::DocDetail { doc, pages } => self.editor = Some(Editor::from_detail(doc, pages)),
            Event::Detail { text } => {
                if text != self.detail {
                    self.detail_since = now;
                }
                self.detail = text;
            }
            Event::Activity { text } => {
                if text != self.activity {
                    self.activity_since = now;
                }
                self.activity = text;
            }
            Event::Thumbs { items } => {
                for d in items {
                    self.doc_thumbs.insert(d.doc.clone(), d);
                }
            }
            Event::Inbox { docs, total, more } => {
                self.inbox = docs;
                self.inbox_total = total;
                self.inbox_more = more;
            }
            Event::DocDone { doc, status, .. } | Event::ManualApplied { doc, status, .. } => {
                self.doc_thumbs.remove(&doc);
                self.recent.push_front(Recent { doc, status });
                self.recent.truncate(12);
            }
            Event::Done { summary } => {
                self.detail.clear();
                self.activity.clear();
                self.lanes.clear();
                self.running = false;
                self.stopping = false;
                self.phase = None;
                self.summary = Some(summary);
            }
            Event::Stopped => {
                self.detail.clear();
                self.activity.clear();
                self.lanes.clear();
                self.running = false;
                self.stopping = false;
                self.phase = None;
                self.stopped = true;
            }
            Event::State(s) => {
                self.running = s.running || self.running && self.phase.is_some();
                self.state = *s;
            }
            Event::Error { message, .. } => {
                self.stopping = false;
                self.error = Some(message);
            }
            Event::Hardware(h) => self.hardware = Some(h),
            Event::Download { model, status, message, was, erledigt, gesamt } => {
                if gesamt > 0 {
                    self.download_progress.insert(model.clone(), (erledigt, gesamt, was));
                }
                if status == "fehler" {
                    self.error = Some(format!("Download von {model} fehlgeschlagen: {}", error_line(&message)));
                }
                self.downloads.insert(model, status);
            }
            Event::Unknown => {}
        }
    }

    /// Wartende Vorschau übernehmen, wenn die aktuelle lange genug zu sehen war.
    pub fn promote(&mut self, now: f64) {
        if self.pending.is_empty() {
            return;
        }
        let pending_complete = self.pending.len() >= self.pending[0].pages.max(1);
        if (self.shown.is_empty() || now - self.shown_since >= self.shown_hold) && pending_complete {
            self.shown = std::mem::take(&mut self.pending);
            self.shown_since = now;
            // Alle Seiten nacheinander zeigen, fertige erst nach dem letzten Strich plus einer Pause
            self.shown_hold = HOLD_SECONDS.max(self.page_durations().iter().sum());
        }
    }

    /// Wie lange jede gezeigte Seite stehen bleibt, bevor automatisch weitergeblättert wird.
    pub fn page_durations(&self) -> Vec<f64> {
        self.shown
            .iter()
            .map(|pv| match pv.mode {
                Mode::Final => wipe_schedule(&pv.boxes).last().map_or(0.0, |(s, d)| s + d) + PAGE_PAUSE,
                Mode::Found => FOUND_HOLD,
                Mode::Scan => HOLD_SECONDS,
            })
            .collect()
    }

    /// Seite, die gerade automatisch gezeigt wird, und seit wann (absolute Zeit).
    pub fn auto_page(&self, now: f64) -> (usize, f64) {
        let mut start = self.shown_since;
        let durations = self.page_durations();
        for (i, d) in durations.iter().enumerate() {
            if now < start + d || i + 1 == durations.len() {
                return (i, start);
            }
            start += d;
        }
        (0, self.shown_since)
    }

    /// Restzeit der laufenden Phase aus der bisherigen Geschwindigkeit.
    pub fn eta_seconds(&self, now: f64) -> Option<f64> {
        if self.done < 3 || self.done >= self.total {
            return None;
        }
        let rate = self.done as f64 / (now - self.phase_started).max(0.001);
        Some((self.total - self.done) as f64 / rate)
    }

    /// Die Phase, die die Kopfzeile zeigt: name, erledigt, gesamt, Restzeit, Beginn. Laufen Phasen parallel, zählt
    /// die langsamste, sie bestimmt, wann der Lauf weitergeht.
    fn headline_phase(&self, now: f64) -> Option<(&str, usize, usize, Option<f64>, f64)> {
        let frac = |done: usize, total: usize| if total > 0 { done as f32 / total as f32 } else { 0.0 };
        let slowest = self.lanes.iter().filter(|l| l.done < l.total)
            .min_by(|a, b| frac(a.done, a.total).total_cmp(&frac(b.done, b.total)));
        Some(match slowest {
            Some(l) if self.lanes.iter().filter(|l| l.done < l.total).count() > 1 =>
                (l.name.as_str(), l.done, l.total, l.eta_seconds(now), l.started),
            _ => (self.phase.as_deref()?, self.done, self.total, self.eta_seconds(now), self.phase_started),
        })
    }

    /// Durchschnitt dieser Phase im laufenden Lauf, ab drei Seiten (vorher schwankt es zu stark)
    pub fn seconds_per_page(&self, now: f64) -> Option<f64> {
        let (name, _, _, _, started) = self.headline_phase(now)?;
        let pages = *self.pages_done.get(name)?;
        (pages >= 3).then(|| (now - started).max(0.0) / pages as f64)
    }

    /// Fortschritt für die Kopfzeile jeder Seite: »Lesen und Texterkennung · 12 von 61 · 2,1 s je Seite · noch etwa
    /// 3 Min., fertig gegen 14:35« und der erledigte Anteil. clock: Minuten seit Mitternacht, Ortszeit.
    pub fn headline(&self, now: f64, clock: u32) -> Option<(String, f32)> {
        if !self.running {
            return None;
        }
        let (name, done, total, eta, _) = self.headline_phase(now)?;
        let mut text = format!("{} · {} von {}", phase_label(name), thousands(done), thousands(total));
        if let Some(sek) = self.seconds_per_page(now) {
            text.push_str(&format!(" · {} s je Seite", format!("{sek:.1}").replace('.', ",")));
        }
        if let Some(eta) = eta {
            text.push_str(&format!(" · noch {}", duration_label(eta)));
            if eta >= 60.0 {
                text.push_str(&format!(", fertig gegen {}", finish_clock(clock, eta)));
            }
        }
        let frac = if total > 0 { done as f32 / total as f32 } else { 0.0 };
        Some((text, frac))
    }

    pub fn open_questions(&self) -> usize {
        self.state.questions.len()
    }

    pub fn review_docs(&self) -> Vec<&DocEntry> {
        self.state.documents.iter().filter(|d| d.status != "OK").collect()
    }
}

pub fn phase_label(name: &str) -> &'static str {
    match name {
        "lesen" => "Lesen und Texterkennung",
        "ki" => "KI-Erkennung",
        "deid" => "Klinik-Sprachmodell prüft",
        "gegenlesen" => "Sprachmodell liest gegen",
        "sprachmodell" => "Sprachmodell liest jede Seite",
        "sprachmodell2" => "Zweites Sprachmodell liest jede Seite",
        "angriff" => "Sprachmodell greift die Schwärzung an",
        "lernen" => "Abgleich über alle Dokumente",
        "funde" => "Funde zusammenführen",
        "schwaerzen" => "Schwärzen und gegenprüfen",
        _ => "Arbeitet",
    }
}

/// 6000 -> "6.000"
pub fn thousands(n: usize) -> String {
    let s = n.to_string();
    let mut out = String::new();
    for (i, c) in s.chars().enumerate() {
        if i > 0 && (s.len() - i).is_multiple_of(3) {
            out.push('.');
        }
        out.push(c);
    }
    out
}

/// 102 -> "1:42", für laufende Wartezeiten
pub fn clock(seconds: f64) -> String {
    let s = seconds.max(0.0) as u64;
    format!("{}:{:02}", s / 60, s % 60)
}

/// Uhrzeit, zu der eine Restzeit endet: clock in Minuten seit Mitternacht -> »14:35«
pub fn finish_clock(clock: u32, seconds: f64) -> String {
    let m = (clock as u64 + (seconds / 60.0).round() as u64) % (24 * 60);
    format!("{:02}:{:02}", m / 60, m % 60)
}

pub fn duration_label(seconds: f64) -> String {
    let m = (seconds / 60.0).round() as u64;
    match m {
        0 => "unter einer Minute".into(),
        1..=59 => format!("etwa {m} Min."),
        _ => format!("etwa {} Std. {} Min.", m / 60, m % 60),
    }
}

/// Die eigentliche Fehlerzeile aus einer Python-Ausgabe: die letzte nicht leere Zeile unter dem Traceback.
pub fn error_line(text: &str) -> String {
    let line = text.lines().map(str::trim).rfind(|l| !l.is_empty()).unwrap_or("");
    line.chars().take(300).collect()
}

/// Platzhalter so, wie er im Text steht. Die Engine liefert ihn mit Klammern, ältere Vorschauen ohne.
pub fn placeholder_text(label: &str) -> String {
    format!("[{}]", label.trim_start_matches('[').trim_end_matches(']'))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ev(json: &str) -> Event {
        serde_json::from_str(json).unwrap()
    }

    fn preview(doc: &str, page: usize, pages: usize) -> Event {
        Event::Preview { doc: doc.into(), page, pages, image: "x.png".into(), boxes: vec![] }
    }

    fn bx(x0: f32, y: f32, x1: f32) -> (f32, f32, f32, f32, String) {
        (x0, y, x1, y + 0.015, "PERSON".into())
    }

    #[test]
    fn focus_and_inbox_events() {
        let f = ev(r#"{"event":"focus","phase":"lesen","doc":"a.pdf",
                       "pages":[{"page":0,"image":"/l0.png","boxes":[]},{"page":1,"image":"/l1.png","boxes":[]}]}"#);
        let mut m = Model::default();
        m.apply(f, 0.0);
        assert_eq!(m.shown.len(), 2);
        assert_eq!(m.shown[0].mode, Mode::Scan);
        assert!(m.shown[0].rules.is_empty(), "rules fehlen: leer statt Fehler");
        m.apply(ev(r#"{"event":"focus","phase":"ki","doc":"a.pdf",
                      "pages":[{"page":0,"image":"/l0.png","boxes":[[0.1,0.2,0.3,0.22,"PERSON"]],
                                  "rules":[[0.5,0.2,0.7,0.22,"TELEFON"]]}]}"#), 2.0);
        assert_eq!(m.shown[0].mode, Mode::Scan, "zwei gelesene Seiten bleiben je 1,6 s stehen");
        m.promote(2.0 * HOLD_SECONDS + 0.1);
        assert_eq!(m.shown[0].mode, Mode::Found);
        assert_eq!(m.shown[0].boxes.len(), 1);
        assert_eq!(m.shown[0].rules[0].4, "TELEFON");
        m.apply(ev(r#"{"event":"detail","text":"KI-Modell wird geladen"}"#), 2.1);
        assert_eq!(m.detail, "KI-Modell wird geladen");
        assert_eq!(m.detail_since, 2.1);
        m.apply(ev(r#"{"event":"detail","text":"KI-Modell wird geladen"}"#), 9.0);
        assert_eq!(m.detail_since, 2.1, "gleiche Meldung: Uhr läuft weiter");
        m.apply(Event::Stopped, 2.2);
        assert!(m.detail.is_empty());
        m.apply(ev(r#"{"event":"inbox","docs":[{"doc":"a.pdf","image":"/t.png","pages":3}],"total":40,"more":39}"#), 0.0);
        assert_eq!((m.inbox.len(), m.inbox_total, m.inbox_more, m.inbox[0].pages), (1, 40, 39, 3));
    }

    #[test]
    fn highlighter_strokes_run_one_after_another_from_left_to_right() {
        let mut boxes = vec![bx(0.5, 0.30, 0.9), bx(0.1, 0.10, 0.3), bx(0.1, 0.30, 0.4), bx(0.6, 0.10, 0.8)];
        reading_order(&mut boxes);
        let xs: Vec<f32> = boxes.iter().map(|b| b.0).collect();
        assert_eq!(xs, vec![0.1, 0.6, 0.1, 0.5], "Zeile für Zeile, links nach rechts");
        let plan = wipe_schedule(&boxes);
        for w in plan.windows(2) {
            assert!(w[1].0 > w[0].0, "nacheinander");
            assert!(w[1].0 < w[0].0 + w[0].1, "der nächste setzt kurz vor dem Ende an");
        }
        let wide = wipe_schedule(&[bx(0.0, 0.1, 0.9)])[0].1;
        let narrow = wipe_schedule(&[bx(0.0, 0.1, 0.1)])[0].1;
        assert!(wide > narrow * 2.0, "breite Balken brauchen länger");
        let many: Vec<_> = (0..200).map(|i| bx(0.1, i as f32 * 0.004, 0.5)).collect();
        let end = wipe_schedule(&many).last().map(|(s, d)| s + d).unwrap();
        assert!(end <= WIPE_MAX_SECONDS + 1e-9);
    }

    #[test]
    fn final_pages_stay_until_the_last_stroke_is_done() {
        let mut m = Model::default();
        let boxes: Vec<_> = (0..30).map(|i| bx(0.1, i as f32 * 0.02, 0.8)).collect();
        m.apply(Event::Preview { doc: "a.pdf".into(), page: 0, pages: 1, image: "x".into(), boxes }, 0.0);
        m.apply(preview("b.pdf", 0, 1), 0.1);
        m.promote(HOLD_SECONDS + 0.1);
        assert_eq!(m.shown[0].doc, "a.pdf", "die Balken sind noch nicht alle gezogen");
        m.promote(WIPE_MAX_SECONDS + PAGE_PAUSE + 0.1);
        assert_eq!(m.shown[0].doc, "b.pdf");
    }

    #[test]
    fn pages_of_a_document_are_shown_one_after_another() {
        let mut m = Model::default();
        for page in 0..2 {
            m.apply(Event::Preview { doc: "a.pdf".into(), page, pages: 2, image: "x".into(),
                                     boxes: vec![bx(0.1, 0.1, 0.5)] }, 0.0);
        }
        let d = m.page_durations();
        assert_eq!(d.len(), 2);
        assert_eq!(m.auto_page(0.1).0, 0);
        let (page, start) = m.auto_page(d[0] + 0.1);
        assert_eq!((page, start), (1, d[0]), "Seite 2 kommt nach Strich und Pause von Seite 1");
        m.apply(preview("b.pdf", 0, 1), 0.2);
        m.promote(d[0] + 0.1);
        assert_eq!(m.shown[0].doc, "a.pdf", "erst beide Seiten, dann das nächste Dokument");
        m.promote(d[0] + d[1] + 0.1);
        assert_eq!(m.shown[0].doc, "b.pdf");
    }

    #[test]
    fn parses_engine_events() {
        assert_eq!(ev(r#"{"event":"ready","version":"0.1.0","workspace":"/x"}"#),
                   Event::Ready { version: "0.1.0".into(), formats: vec![] });
        let p = ev(r#"{"event":"preview","doc":"a.pdf","pages":1,"page":0,"image":"/p.png",
                       "boxes":[[0.1,0.2,0.3,0.4,"PATIENT"]]}"#);
        assert!(matches!(p, Event::Preview { ref boxes, .. } if boxes[0].4 == "PATIENT"));
        assert_eq!(ev(r#"{"event":"irgendwas_neues","x":1}"#), Event::Unknown);
        assert!(matches!(ev(r#"{"event":"hardware","recommended":"sparsam","profiles":[]}"#),
                         Event::Hardware(ref m) if m["recommended"] == "sparsam"));
        assert!(matches!(ev(r#"{"event":"download","model":"a/b","status":"läuft"}"#), Event::Download { .. }));
        let d = ev(r#"{"event":"done","summary":{"ok":1,"pruefen":0,"fehler":0,"neu":1,"fragen":0,
                       "hinweise":["Ohne Sprachmodell geschwärzt: Gemma 4 E4B ist nicht heruntergeladen"]}}"#);
        assert!(matches!(d, Event::Done { ref summary } if summary.hinweise.len() == 1));
        let s = ev(r#"{"event":"state","workspace":"/w","running":false,"inbox":3,"persons":[],
                       "terms":[{"text":"Dr. Wenzel","category":"PERSON"}],"exceptions":["Weserland"],
                       "suggestions":[],"questions":[{"text":"Rastede","category":"ORT","docs":4,
                       "doc":"a.pdf","context":"in »Rastede« behandelt","confidence":0.4,
                       "status":"vorschlag","answered":false}],"documents":[]}"#);
        assert!(matches!(s, Event::State(ref st) if st.questions[0].docs == 4 && st.terms.len() == 1));
    }

    #[test]
    fn stopping_lasts_until_the_engine_confirms() {
        let mut m = Model::default();
        m.apply(Event::Phase { name: "ki".into(), total: 10 }, 0.0);
        m.stopping = true;
        m.apply(Event::Progress { phase: "ki".into(), done: 3, total: 10, doc: "a.pdf".into(), seiten: 1 }, 1.0);
        assert!(m.stopping && m.running, "bis zur Bestätigung bleibt »Hält an …« stehen");
        m.apply(Event::Stopped, 2.0);
        assert!(!m.stopping && !m.running && m.stopped);
        m.apply(Event::Phase { name: "lesen".into(), total: 10 }, 3.0);
        assert!(!m.stopping && !m.stopped);
    }

    #[test]
    fn reading_keeps_its_line_when_the_ki_starts_alongside() {
        let mut m = Model::default();
        m.apply(Event::Phase { name: "lesen".into(), total: 10 }, 0.0);
        m.apply(Event::Progress { phase: "lesen".into(), done: 3, total: 10, doc: "a".into(), seiten: 1 }, 1.0);
        m.apply(Event::Phase { name: "ki".into(), total: 10 }, 1.0);
        m.apply(Event::Progress { phase: "lesen".into(), done: 4, total: 10, doc: "b".into(), seiten: 1 }, 2.0);
        let names: Vec<_> = m.lanes.iter().map(|l| (l.name.as_str(), l.done)).collect();
        assert_eq!(names, vec![("lesen", 4), ("ki", 0)]);
    }

    #[test]
    fn parallel_phases_get_their_own_lanes() {
        let mut m = Model::default();
        m.apply(Event::Phase { name: "lesen".into(), total: 10 }, 0.0);
        assert!(m.lanes.is_empty());
        m.apply(Event::Progress { phase: "lesen".into(), done: 10, total: 10, doc: "z".into(), seiten: 1 }, 0.5);
        m.apply(Event::Phase { name: "sprachmodell".into(), total: 10 }, 1.0);
        m.apply(Event::Phase { name: "ki".into(), total: 10 }, 1.0);
        m.apply(Event::Progress { phase: "ki".into(), done: 6, total: 10, doc: "a".into(), seiten: 1 }, 2.0);
        m.apply(Event::Progress { phase: "sprachmodell".into(), done: 2, total: 10, doc: "b".into(), seiten: 1 }, 2.0);
        let names: Vec<_> = m.lanes.iter().map(|l| (l.name.as_str(), l.done)).collect();
        assert_eq!(names, vec![("sprachmodell", 2), ("ki", 6)]);
        m.apply(Event::Progress { phase: "ki".into(), done: 10, total: 10, doc: "a".into(), seiten: 1 }, 3.0);
        m.apply(Event::Phase { name: "deid".into(), total: 10 }, 3.0);
        let names: Vec<_> = m.lanes.iter().map(|l| l.name.as_str()).collect();
        assert_eq!(names, vec!["sprachmodell", "deid"], "fertige KI-Zeile macht Platz");
        m.apply(Event::Progress { phase: "sprachmodell".into(), done: 10, total: 10, doc: "b".into(), seiten: 1 }, 3.5);
        m.apply(Event::Phase { name: "sprachmodell2".into(), total: 10 }, 3.5);
        assert!(m.lanes.iter().any(|l| l.name == "sprachmodell2"), "zweites Sprachmodell (Konsens) läuft nebenher");
        assert_eq!(phase_label("sprachmodell2"), "Zweites Sprachmodell liest jede Seite");
        m.apply(Event::Phase { name: "lernen".into(), total: 10 }, 4.0);
        assert!(m.lanes.is_empty());
    }

    #[test]
    fn editor_collects_releases_and_own_boxes() {
        let d = ev(r#"{"event":"doc_detail","doc":"a.pdf","pages":[{"page":0,"image":"/x.png",
            "boxes":[{"key":"0:layer:3-4","rect":[0.1,0.1,0.3,0.12],"label":"[PATIENT]","frei":false},
                     {"key":"0:layer:9-9","rect":[0.1,0.2,0.3,0.22],"label":"[TELEFON_1]","frei":true}],
            "manuell":[[0.5,0.5,0.6,0.52]]}]}"#);
        let mut m = Model::default();
        m.apply(d, 0.0);
        let e = m.editor.as_mut().unwrap();
        assert!(e.frei.contains("0:layer:9-9"));
        e.toggle("0:layer:3-4");
        e.toggle("0:layer:9-9");
        e.hinzu.push((0, [0.1, 0.8, 0.2, 0.82]));
        let c = e.command();
        assert_eq!(c["frei"], serde_json::json!(["0:layer:3-4"]));
        assert_eq!(c["hinzu"].as_array().unwrap().len(), 2);
    }

    #[test]
    fn headline_says_seconds_per_page_and_when_it_will_be_done() {
        let mut m = Model::default();
        m.apply(Event::Phase { name: "sprachmodell".into(), total: 100 }, 0.0);
        for i in 1..=10 {
            m.apply(Event::Progress { phase: "sprachmodell".into(), done: i, total: 100, doc: "a.pdf".into(),
                                      seiten: 2 }, i as f64 * 8.0);
        }
        assert_eq!(m.seconds_per_page(80.0).map(|s| s.round()), Some(4.0), "80 s für 20 Seiten");
        let (text, _) = m.headline(80.0, 14 * 60 + 5).unwrap();
        assert_eq!(text, "Sprachmodell liest jede Seite · 10 von 100 · 4,0 s je Seite · noch etwa 12 Min., \
                          fertig gegen 14:17");
        assert_eq!(finish_clock(23 * 60 + 50, 30.0 * 60.0), "00:20", "über Mitternacht");
    }

    #[test]
    fn progress_and_summary() {
        let mut m = Model::default();
        m.apply(Event::Phase { name: "lesen".into(), total: 6000 }, 0.0);
        m.apply(Event::Progress { phase: "lesen".into(), done: 600, total: 6000, doc: "a.pdf".into(), seiten: 1 }, 60.0);
        assert!(m.running);
        assert_eq!(m.eta_seconds(60.0).map(|s| s.round()), Some(540.0));
        m.apply(Event::Done { summary: Summary { ok: 5, pruefen: 1, fehler: 0, fragen: 2, hinweise: vec![] } }, 70.0);
        assert!(!m.running && m.summary.is_some());
    }

    #[test]
    fn previews_are_held_and_only_the_newest_waits() {
        let mut m = Model::default();
        m.apply(preview("a.pdf", 0, 1), 0.0);
        assert_eq!(m.shown[0].doc, "a.pdf");
        m.apply(preview("b.pdf", 0, 1), 0.5);
        m.apply(preview("c.pdf", 0, 2), 0.6);
        assert_eq!(m.shown[0].doc, "a.pdf", "a bleibt, bis seine Balken gezogen sind");
        m.promote(2.0);
        assert_eq!(m.shown[0].doc, "a.pdf", "c ist noch unvollständig (Seite 2 fehlt)");
        m.apply(preview("c.pdf", 1, 2), 2.1);
        assert_eq!(m.shown.len(), 2);
        assert_eq!(m.shown[0].doc, "c.pdf", "b wurde übersprungen");
    }

    #[test]
    fn number_formats() {
        assert_eq!(thousands(6000), "6.000");
        assert_eq!(thousands(123456), "123.456");
        assert_eq!(thousands(42), "42");
        assert_eq!(clock(102.4), "1:42");
        assert_eq!(clock(5.0), "0:05");
        assert_eq!(duration_label(7800.0), "etwa 2 Std. 10 Min.");
    }

    #[test]
    fn status_line_prefers_waits_and_otherwise_shows_the_current_work() {
        let mut m = Model::default();
        assert_eq!(m.status_line(), None);
        m.apply(ev(r#"{"event":"activity","text":"Texterkennung Seite 1 von 3 · a.pdf"}"#), 1.0);
        assert_eq!(m.status_line(), Some(("Texterkennung Seite 1 von 3 · a.pdf", 1.0)));
        m.apply(ev(r#"{"event":"activity","text":"Texterkennung Seite 1 von 3 · a.pdf"}"#), 5.0);
        assert_eq!(m.status_line().unwrap().1, 1.0, "gleiche Arbeit: Uhr läuft weiter");
        m.apply(ev(r#"{"event":"detail","text":"KI-Modell wird geladen"}"#), 6.0);
        assert_eq!(m.status_line(), Some(("KI-Modell wird geladen", 6.0)), "Wartemeldung hat Vorrang");
        m.apply(ev(r#"{"event":"detail","text":""}"#), 7.0);
        assert_eq!(m.status_line().unwrap().0, "Texterkennung Seite 1 von 3 · a.pdf");
        m.apply(ev(r#"{"event":"activity","text":""}"#), 8.0);
        assert_eq!(m.status_line(), None);
    }
}
