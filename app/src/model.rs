//! App-Zustand als Funktion der Engine-Ereignisse. Ohne Oberfläche testbar.

use std::collections::VecDeque;

use serde::Deserialize;

#[derive(Debug, Clone, Deserialize, PartialEq)]
#[serde(tag = "event", rename_all = "snake_case")]
pub enum Event {
    Ready { version: String },
    Phase { name: String, total: usize },
    Progress { phase: String, done: usize, total: usize, doc: String },
    Preview { doc: String, page: usize, pages: usize, image: String, boxes: Vec<(f32, f32, f32, f32, String)> },
    DocDone { doc: String, status: String, #[serde(default)] reasons: Vec<String>, #[serde(default)] out: String },
    Done { summary: Summary },
    Stopped,
    State(Box<StateEv>),
    Error { message: String },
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

#[derive(Debug, Clone, Default, Deserialize, PartialEq)]
pub struct Summary {
    pub ok: usize,
    pub pruefen: usize,
    pub fehler: usize,
    #[serde(default)]
    pub fragen: usize,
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
}

fn ja() -> bool {
    true
}

impl Default for StateEv {
    fn default() -> Self {
        Self {
            workspace: String::new(), running: false, inbox: 0, persons: vec![], terms: vec![], exceptions: vec![],
            questions: vec![], documents: vec![], options: Default::default(), ki_ready: true, ki_missing: vec![],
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

#[derive(Debug, Clone, PartialEq)]
pub struct PagePreview {
    pub doc: String,
    pub page: usize,
    pub pages: usize,
    pub image: String,
    pub boxes: Vec<(f32, f32, f32, f32, String)>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Recent {
    pub doc: String,
    pub status: String,
}

/// Die Live-Ansicht zeigt jedes Dokument mindestens so lange, bis seine Balken gezogen sind. Bei tausenden
/// Dokumenten wird nur das jeweils neueste nachgezogen, der Rest fließt in Fortschritt und Liste.
pub const HOLD_SECONDS: f64 = 1.6;

#[derive(Debug, Default)]
pub struct Model {
    pub version: Option<String>,
    pub state: StateEv,
    pub running: bool,
    pub phase: Option<String>,
    pub phase_started: f64,
    pub done: usize,
    pub total: usize,
    pub current_doc: String,
    pub shown: Vec<PagePreview>,
    pub shown_since: f64,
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
    pub fn apply(&mut self, ev: Event, now: f64) {
        match ev {
            Event::Ready { version } => self.version = Some(version),
            Event::Phase { name, total } => {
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
            Event::Progress { phase, done, total, doc } => {
                self.phase = Some(phase);
                self.done = done;
                self.total = total;
                self.current_doc = doc;
            }
            Event::Preview { doc, page, pages, image, boxes } => {
                let p = PagePreview { doc, page, pages, image, boxes };
                if self.pending.first().is_some_and(|x| x.doc != p.doc) {
                    self.pending.clear(); // ein neueres Dokument ersetzt das wartende
                }
                self.pending.push(p);
                self.promote(now);
            }
            Event::DocDone { doc, status, .. } => {
                self.recent.push_front(Recent { doc, status });
                self.recent.truncate(12);
            }
            Event::Done { summary } => {
                self.running = false;
                self.stopping = false;
                self.phase = None;
                self.summary = Some(summary);
            }
            Event::Stopped => {
                self.running = false;
                self.stopping = false;
                self.phase = None;
                self.stopped = true;
            }
            Event::State(s) => {
                self.running = s.running || self.running && self.phase.is_some();
                self.state = *s;
            }
            Event::Error { message } => {
                self.stopping = false;
                self.error = Some(message);
            }
            Event::Hardware(h) => self.hardware = Some(h),
            Event::Download { model, status, message, was, erledigt, gesamt } => {
                if gesamt > 0 {
                    self.download_progress.insert(model.clone(), (erledigt, gesamt, was));
                }
                if status == "fehler" {
                    self.error = Some(format!("Download von {model} fehlgeschlagen: {message}"));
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
        if (self.shown.is_empty() || now - self.shown_since >= HOLD_SECONDS) && pending_complete {
            self.shown = std::mem::take(&mut self.pending);
            self.shown_since = now;
        }
    }

    /// Restzeit der laufenden Phase aus der bisherigen Geschwindigkeit.
    pub fn eta_seconds(&self, now: f64) -> Option<f64> {
        if self.done < 3 || self.done >= self.total {
            return None;
        }
        let rate = self.done as f64 / (now - self.phase_started).max(0.001);
        Some((self.total - self.done) as f64 / rate)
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
        "sprachmodell" => "Zweite Meinung des Sprachmodells",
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
        if i > 0 && (s.len() - i) % 3 == 0 {
            out.push('.');
        }
        out.push(c);
    }
    out
}

pub fn duration_label(seconds: f64) -> String {
    let m = (seconds / 60.0).round() as u64;
    match m {
        0 => "unter einer Minute".into(),
        1..=59 => format!("etwa {m} Min."),
        _ => format!("etwa {} Std. {} Min.", m / 60, m % 60),
    }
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

    #[test]
    fn parses_engine_events() {
        assert_eq!(ev(r#"{"event":"ready","version":"0.1.0","workspace":"/x"}"#),
                   Event::Ready { version: "0.1.0".into() });
        let p = ev(r#"{"event":"preview","doc":"a.pdf","pages":1,"page":0,"image":"/p.png",
                       "boxes":[[0.1,0.2,0.3,0.4,"PATIENT"]]}"#);
        assert!(matches!(p, Event::Preview { ref boxes, .. } if boxes[0].4 == "PATIENT"));
        assert_eq!(ev(r#"{"event":"irgendwas_neues","x":1}"#), Event::Unknown);
        assert!(matches!(ev(r#"{"event":"hardware","recommended":"sparsam","profiles":[]}"#),
                         Event::Hardware(ref m) if m["recommended"] == "sparsam"));
        assert!(matches!(ev(r#"{"event":"download","model":"a/b","status":"läuft"}"#), Event::Download { .. }));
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
        m.apply(Event::Progress { phase: "ki".into(), done: 3, total: 10, doc: "a.pdf".into() }, 1.0);
        assert!(m.stopping && m.running, "bis zur Bestätigung bleibt »Hält an …« stehen");
        m.apply(Event::Stopped, 2.0);
        assert!(!m.stopping && !m.running && m.stopped);
        m.apply(Event::Phase { name: "lesen".into(), total: 10 }, 3.0);
        assert!(!m.stopping && !m.stopped);
    }

    #[test]
    fn progress_and_summary() {
        let mut m = Model::default();
        m.apply(Event::Phase { name: "lesen".into(), total: 6000 }, 0.0);
        m.apply(Event::Progress { phase: "lesen".into(), done: 600, total: 6000, doc: "a.pdf".into() }, 60.0);
        assert!(m.running);
        assert_eq!(m.eta_seconds(60.0).map(|s| s.round()), Some(540.0));
        m.apply(Event::Done { summary: Summary { ok: 5, pruefen: 1, fehler: 0, fragen: 2 } }, 70.0);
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
        assert_eq!(duration_label(7800.0), "etwa 2 Std. 10 Min.");
    }
}
