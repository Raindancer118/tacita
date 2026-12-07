//! Editor-Zustand ohne Oberfläche: eigene Balken, Freigaben, Rückgängig, Textmarker, Suche, nächster Fund.
//! Alle Rechtecke sind relativ zur aufrecht gezeigten Seite (0..1), wie sie die Engine liefert.

use std::collections::{BTreeMap, BTreeSet};

use crate::model::EditPage;

pub type R = [f32; 4];

/// Kleiner als das zählt ein gezogenes Rechteck als Klick
pub const MIN_SIZE: f32 = 0.004;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum Tool {
    /// Rechteck ziehen. Klick auf einen Fund gibt ihn frei oder schwärzt ihn wieder
    #[default]
    Rechteck,
    /// Wörter überstreichen wie mit einem Textmarker
    Textmarker,
    /// Eigene Balken verschieben und in der Größe ändern
    Auswahl,
    /// Eigene Balken löschen, Funde freigeben
    Radierer,
}

/// Anfasser eines eigenen Balkens
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Handle {
    Move,
    TopLeft,
    TopRight,
    BottomLeft,
    BottomRight,
}

#[derive(Debug, Clone, PartialEq, Default)]
struct Snap {
    frei: BTreeSet<String>,
    hinzu: Vec<(usize, R)>,
}

/// Was im Editor gerade gilt, bis gespeichert wird.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct Editor {
    pub doc: String,
    pub pages: Vec<EditPage>,
    pub page: usize,
    pub frei: BTreeSet<String>,
    /// eigene Balken: (Seite, Rechteck relativ zur Seite)
    pub hinzu: Vec<(usize, R)>,
    pub selected: Option<usize>,
    pub tool: Tool,
    /// Zeigt die Seite so, wie sie geschwärzt herauskommt
    pub ergebnis: bool,
    pub search: String,
    /// Zuletzt angesprungener Fund (Seite, Schlüssel)
    pub focus: Option<(usize, String)>,
    history: Vec<Snap>,
    future: Vec<Snap>,
    saved: Snap,
}

impl Editor {
    pub fn from_detail(doc: String, pages: Vec<EditPage>) -> Self {
        let frei = pages.iter().flat_map(|p| p.boxes.iter().filter(|b| b.frei).map(|b| b.key.clone())).collect();
        let hinzu = pages.iter().flat_map(|p| p.manuell.iter().map(move |r| (p.page, *r))).collect();
        let mut e = Self { doc, pages, frei, hinzu, ..Default::default() };
        e.saved = e.snap();
        e
    }

    fn snap(&self) -> Snap {
        Snap { frei: self.frei.clone(), hinzu: self.hinzu.clone() }
    }

    /// Vor jeder Änderung: der Zustand davor kommt auf den Rückgängig-Stapel
    pub fn checkpoint(&mut self) {
        self.history.push(self.snap());
        self.future.clear();
        if self.history.len() > 200 {
            self.history.remove(0);
        }
    }

    pub fn can_undo(&self) -> bool {
        !self.history.is_empty()
    }

    pub fn can_redo(&self) -> bool {
        !self.future.is_empty()
    }

    pub fn undo(&mut self) {
        if let Some(s) = self.history.pop() {
            self.future.push(self.snap());
            self.restore(s);
        }
    }

    pub fn redo(&mut self) {
        if let Some(s) = self.future.pop() {
            self.history.push(self.snap());
            self.restore(s);
        }
    }

    fn restore(&mut self, s: Snap) {
        self.frei = s.frei;
        self.hinzu = s.hinzu;
        self.selected = self.selected.filter(|&i| i < self.hinzu.len());
    }

    /// Gibt es Ungespeichertes?
    pub fn dirty(&self) -> bool {
        self.snap() != self.saved
    }

    pub fn mark_saved(&mut self) {
        self.saved = self.snap();
    }

    /// Seite, die gerade zu sehen ist (immer gültig)
    pub fn current(&self) -> usize {
        self.page.min(self.pages.len().saturating_sub(1))
    }

    pub fn page_no(&self) -> usize {
        self.pages.get(self.current()).map_or(0, |p| p.page)
    }

    /// Klick auf einen Fund: freigeben oder wieder schwärzen
    pub fn toggle(&mut self, key: &str) {
        self.checkpoint();
        if !self.frei.remove(key) {
            self.frei.insert(key.to_string());
        }
    }

    pub fn add_box(&mut self, page: usize, r: R) -> Option<usize> {
        let r = clamp(norm(r));
        if r[2] - r[0] < MIN_SIZE || r[3] - r[1] < MIN_SIZE {
            return None;
        }
        self.checkpoint();
        self.hinzu.push((page, r));
        self.selected = Some(self.hinzu.len() - 1);
        Some(self.hinzu.len() - 1)
    }

    /// Mehrere Balken als ein Schritt (Textmarker, Suche)
    pub fn add_boxes(&mut self, page_rects: &[(usize, R)]) -> usize {
        let new: Vec<(usize, R)> = page_rects.iter().map(|(p, r)| (*p, clamp(norm(*r))))
            .filter(|(_, r)| r[2] - r[0] >= MIN_SIZE / 2.0 && r[3] - r[1] >= MIN_SIZE / 2.0)
            .filter(|(p, r)| !self.hinzu.iter().any(|(q, h)| q == p && covers(h, r)))
            .collect();
        if new.is_empty() {
            return 0;
        }
        self.checkpoint();
        self.hinzu.extend(new.iter().copied());
        self.selected = None;
        new.len()
    }

    pub fn remove_box(&mut self, i: usize) {
        if i < self.hinzu.len() {
            self.checkpoint();
            self.hinzu.remove(i);
            self.selected = None;
        }
    }

    /// Während des Ziehens: ohne eigenen Rückgängig-Schritt (der kommt einmal zu Beginn per checkpoint)
    pub fn set_box(&mut self, i: usize, r: R) {
        if let Some(b) = self.hinzu.get_mut(i) {
            b.1 = clamp(norm(r));
        }
    }

    /// Neues Rechteck, wenn Anfasser h um (dx, dy) gezogen wird. Verschieben bleibt ganz auf der Seite.
    pub fn dragged(r: R, h: Handle, dx: f32, dy: f32) -> R {
        match h {
            Handle::Move => {
                let dx = dx.clamp(-r[0], 1.0 - r[2]);
                let dy = dy.clamp(-r[1], 1.0 - r[3]);
                [r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy]
            }
            Handle::TopLeft => norm([r[0] + dx, r[1] + dy, r[2], r[3]]),
            Handle::TopRight => norm([r[0], r[1] + dy, r[2] + dx, r[3]]),
            Handle::BottomLeft => norm([r[0] + dx, r[1], r[2], r[3] + dy]),
            Handle::BottomRight => norm([r[0], r[1], r[2] + dx, r[3] + dy]),
        }
    }

    /// Eigener Balken und Anfasser unter dem Punkt. tol: Trefferzone der Ecken in Seiteneinheiten (x, y).
    pub fn own_at(&self, page: usize, x: f32, y: f32, tol: (f32, f32)) -> Option<(usize, Handle)> {
        // zuletzt gezeichnete zuerst: sie liegen oben
        for (i, (p, r)) in self.hinzu.iter().enumerate().rev() {
            if *p != page {
                continue;
            }
            let near = |cx: f32, cy: f32| (x - cx).abs() <= tol.0 && (y - cy).abs() <= tol.1;
            if Some(i) == self.selected {
                for (cx, cy, h) in [(r[0], r[1], Handle::TopLeft), (r[2], r[1], Handle::TopRight),
                                    (r[0], r[3], Handle::BottomLeft), (r[2], r[3], Handle::BottomRight)] {
                    if near(cx, cy) {
                        return Some((i, h));
                    }
                }
            }
            if x >= r[0] && x <= r[2] && y >= r[1] && y <= r[3] {
                return Some((i, Handle::Move));
            }
        }
        None
    }

    /// Fund unter dem Punkt (Schlüssel)
    pub fn finding_at(&self, x: f32, y: f32) -> Option<String> {
        let page = self.pages.get(self.current())?;
        page.boxes.iter().rev().find(|b| inside(&b.rect, x, y, 0.002)).map(|b| b.key.clone())
    }

    /// Radierer: eigener Balken weg, sonst Fund freigeben. true, wenn etwas passiert ist.
    pub fn erase_at(&mut self, x: f32, y: f32) -> bool {
        let page = self.page_no();
        if let Some((i, _)) = self.own_at(page, x, y, (0.0, 0.0)) {
            self.remove_box(i);
            return true;
        }
        if let Some(k) = self.finding_at(x, y)
            && !self.frei.contains(&k) {
                self.toggle(&k);
                return true;
            }
        false
    }

    pub fn whole_page(&mut self) {
        let page = self.page_no();
        self.add_box(page, [0.0, 0.0, 1.0, 1.0]);
    }

    // -------------------------------------------------------------- Wörter: Textmarker und Suche

    /// Wort unter dem Punkt, sonst das nächstgelegene in der Nähe
    pub fn word_at(&self, x: f32, y: f32) -> Option<usize> {
        let words = &self.pages.get(self.current())?.words;
        if let Some(i) = words.iter().position(|w| inside(&[w.1, w.2, w.3, w.4], x, y, 0.003)) {
            return Some(i);
        }
        words.iter().enumerate()
            .map(|(i, w)| (i, dist(&[w.1, w.2, w.3, w.4], x, y)))
            .filter(|(_, d)| *d < 0.03)
            .min_by(|a, b| a.1.total_cmp(&b.1))
            .map(|(i, _)| i)
    }

    /// Balken für die Wörter first..=last (Lesereihenfolge), je Zeile einer
    pub fn word_rects(&self, first: usize, last: usize) -> Vec<R> {
        let Some(page) = self.pages.get(self.current()) else { return vec![] };
        let (a, b) = (first.min(last), first.max(last));
        let mut out: Vec<R> = vec![];
        for w in page.words.iter().take(b + 1).skip(a) {
            let r = [w.1 - 0.002, w.2 - 0.002, w.3 + 0.002, w.4 + 0.002];
            match out.last_mut() {
                Some(l) if same_line(l, &r) => *l = union(l, &r),
                _ => out.push(r),
            }
        }
        out
    }

    /// Treffer der Suche auf allen Seiten: (Index in pages, erstes Wort, letztes Wort). Unscharf: Groß- und
    /// Kleinschreibung, Umlaute und Satzzeichen zählen nicht, längere Wörter dürfen einen Tippfehler haben.
    pub fn hits(&self) -> Vec<(usize, usize, usize)> {
        let query: Vec<String> = self.search.split_whitespace().map(fold).filter(|t| !t.is_empty()).collect();
        if query.is_empty() || query.iter().map(|t| t.chars().count()).sum::<usize>() < 2 {
            return vec![];
        }
        let mut out = vec![];
        for (pi, page) in self.pages.iter().enumerate() {
            let words: Vec<String> = page.words.iter().map(|w| fold(&w.0)).collect();
            let mut i = 0;
            while i + query.len() <= words.len() {
                if query.iter().zip(&words[i..]).all(|(q, w)| similar(q, w)) {
                    out.push((pi, i, i + query.len() - 1));
                    i += query.len();
                } else {
                    i += 1;
                }
            }
        }
        out
    }

    /// Alle Treffer schwärzen, ein Rückgängig-Schritt. Anzahl neuer Balken.
    pub fn redact_hits(&mut self) -> usize {
        let keep = self.page;
        let mut rects = vec![];
        for (pi, a, b) in self.hits() {
            self.page = pi;
            let page_no = self.pages[pi].page;
            rects.extend(self.word_rects(a, b).into_iter().map(|r| (page_no, r)));
        }
        self.page = keep;
        self.add_boxes(&rects)
    }

    // -------------------------------------------------------------- Funde: Überblick und Sprung

    /// Nächster Fund nach dem zuletzt angesprungenen, in Lesereihenfolge über alle Seiten. Springt auf die Seite.
    pub fn next_finding(&mut self, only_unsure: bool, back: bool) -> Option<String> {
        let mut all: Vec<(usize, f32, f32, String)> = self.pages.iter().enumerate()
            .flat_map(|(pi, p)| p.boxes.iter().filter(move |b| !only_unsure || b.unsicher)
                .map(move |b| (pi, b.rect[1], b.rect[0], b.key.clone())))
            .collect();
        if all.is_empty() {
            return None;
        }
        all.sort_by(|a, b| (a.0, a.1, a.2).partial_cmp(&(b.0, b.1, b.2)).unwrap_or(std::cmp::Ordering::Equal));
        let pos = self.focus.as_ref().and_then(|(pi, k)| all.iter().position(|e| e.0 == *pi && &e.3 == k));
        let n = all.len();
        let idx = match (pos, back) {
            (Some(p), false) => (p + 1) % n,
            (Some(p), true) => (p + n - 1) % n,
            (None, false) => all.iter().position(|e| e.0 >= self.current()).unwrap_or(0),
            (None, true) => n - 1,
        };
        let (pi, _, _, key) = all[idx].clone();
        self.page = pi;
        self.focus = Some((pi, key.clone()));
        Some(key)
    }

    /// Je Art: (Funde, davon freigegeben)
    pub fn counts(&self) -> BTreeMap<String, (usize, usize)> {
        let mut out: BTreeMap<String, (usize, usize)> = BTreeMap::new();
        for b in self.pages.iter().flat_map(|p| &p.boxes) {
            let e = out.entry(b.category.clone()).or_default();
            e.0 += 1;
            if self.frei.contains(&b.key) {
                e.1 += 1;
            }
        }
        out
    }

    /// Alle Funde einer Art freigeben oder wieder schwärzen, ein Rückgängig-Schritt
    pub fn set_category(&mut self, category: &str, frei: bool) {
        let keys: Vec<String> = self.pages.iter().flat_map(|p| &p.boxes)
            .filter(|b| b.category == category).map(|b| b.key.clone()).collect();
        self.checkpoint();
        for k in keys {
            if frei {
                self.frei.insert(k);
            } else {
                self.frei.remove(&k);
            }
        }
    }

    pub fn unsure_count(&self) -> usize {
        self.pages.iter().flat_map(|p| &p.boxes).filter(|b| b.unsicher && !self.frei.contains(&b.key)).count()
    }

    /// Befehl für die Engine
    pub fn command(&self) -> serde_json::Value {
        serde_json::json!({
            "cmd": "set_manual", "doc": self.doc, "frei": self.frei.iter().collect::<Vec<_>>(),
            "hinzu": self.hinzu.iter().map(|(p, r)| serde_json::json!({"page": p, "rect": r})).collect::<Vec<_>>(),
        })
    }
}

pub fn norm(r: R) -> R {
    [r[0].min(r[2]), r[1].min(r[3]), r[0].max(r[2]), r[1].max(r[3])]
}

fn clamp(r: R) -> R {
    [r[0].clamp(0.0, 1.0), r[1].clamp(0.0, 1.0), r[2].clamp(0.0, 1.0), r[3].clamp(0.0, 1.0)]
}

fn inside(r: &R, x: f32, y: f32, tol: f32) -> bool {
    x >= r[0] - tol && x <= r[2] + tol && y >= r[1] - tol && y <= r[3] + tol
}

fn dist(r: &R, x: f32, y: f32) -> f32 {
    let dx = (r[0] - x).max(0.0).max(x - r[2]);
    let dy = (r[1] - y).max(0.0).max(y - r[3]);
    (dx * dx + dy * dy).sqrt()
}

fn union(a: &R, b: &R) -> R {
    [a[0].min(b[0]), a[1].min(b[1]), a[2].max(b[2]), a[3].max(b[3])]
}

fn covers(outer: &R, inner: &R) -> bool {
    outer[0] <= inner[0] + 1e-4 && outer[1] <= inner[1] + 1e-4 && outer[2] >= inner[2] - 1e-4 && outer[3] >= inner[3] - 1e-4
}

/// Liegt b in derselben Zeile rechts von a? (Mitte von b innerhalb der Höhe von a)
fn same_line(a: &R, b: &R) -> bool {
    let mid = (b[1] + b[3]) / 2.0;
    mid > a[1] && mid < a[3] && b[0] >= a[0] - 0.01
}

/// Kleinbuchstaben, Umlaute ausgeschrieben, nur Buchstaben und Ziffern
pub fn fold(s: &str) -> String {
    let mut out = String::new();
    for c in s.chars().flat_map(char::to_lowercase) {
        match c {
            'ä' => out.push_str("ae"),
            'ö' => out.push_str("oe"),
            'ü' => out.push_str("ue"),
            'ß' => out.push_str("ss"),
            c if c.is_alphanumeric() => out.push(c),
            _ => {}
        }
    }
    out
}

/// Gleich, oder bei längeren Wörtern ein bzw. zwei Tipp- oder Lesefehler
fn similar(q: &str, w: &str) -> bool {
    if q == w {
        return true;
    }
    let n = q.chars().count();
    let allowed = if n >= 9 { 2 } else if n >= 5 { 1 } else { 0 };
    allowed > 0 && levenshtein(q, w) <= allowed
}

fn levenshtein(a: &str, b: &str) -> usize {
    let a: Vec<char> = a.chars().collect();
    let b: Vec<char> = b.chars().collect();
    let mut prev: Vec<usize> = (0..=b.len()).collect();
    for (i, ca) in a.iter().enumerate() {
        let mut cur = vec![i + 1];
        for (j, cb) in b.iter().enumerate() {
            cur.push((prev[j] + usize::from(ca != cb)).min(prev[j + 1] + 1).min(cur[j] + 1));
        }
        prev = cur;
    }
    prev[b.len()]
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::EditBox;

    fn bx(key: &str, rect: R, category: &str, unsicher: bool) -> EditBox {
        EditBox { key: key.into(), rect, label: String::new(), category: category.into(), text: String::new(),
                  frei: false, unsicher }
    }

    fn w(t: &str, x0: f32, y0: f32, x1: f32, y1: f32) -> (String, f32, f32, f32, f32) {
        (t.into(), x0, y0, x1, y1)
    }

    fn editor() -> Editor {
        let p0 = EditPage {
            page: 0, image: "a.png".into(), manuell: vec![],
            boxes: vec![bx("k1", [0.1, 0.1, 0.3, 0.12], "PERSON", false), bx("k2", [0.1, 0.5, 0.2, 0.52], "ORT", true)],
            words: vec![w("Patient:", 0.05, 0.1, 0.09, 0.12), w("Hans-Jürgen", 0.1, 0.1, 0.2, 0.12),
                        w("Behrendt,", 0.21, 0.1, 0.3, 0.12), w("Diagnosen:", 0.05, 0.14, 0.14, 0.16),
                        w("Koronare", 0.15, 0.14, 0.23, 0.16)],
        };
        let p1 = EditPage {
            page: 1, image: "b.png".into(), manuell: vec![[0.5, 0.5, 0.6, 0.6]],
            boxes: vec![bx("k3", [0.1, 0.2, 0.2, 0.22], "PERSON", true)],
            words: vec![w("Herr", 0.1, 0.3, 0.14, 0.32), w("Behrent", 0.15, 0.3, 0.22, 0.32)],
        };
        Editor::from_detail("a.pdf".into(), vec![p0, p1])
    }

    #[test]
    fn undo_and_redo_every_change() {
        let mut e = editor();
        assert!(!e.dirty() && !e.can_undo());
        e.add_box(0, [0.4, 0.4, 0.2, 0.3]).unwrap();
        assert_eq!(e.hinzu.last().unwrap().1, [0.2, 0.3, 0.4, 0.4], "von rechts unten gezogen");
        e.toggle("k1");
        e.remove_box(0);
        assert!(e.dirty());
        e.undo();
        e.undo();
        assert!(!e.frei.contains("k1") && e.hinzu.len() == 2);
        e.redo();
        assert!(e.frei.contains("k1"));
        e.undo();
        e.undo();
        assert!(!e.dirty(), "zurück auf dem gespeicherten Stand");
        e.add_box(0, [0.1, 0.1, 0.2, 0.3]);
        assert!(!e.can_redo(), "neue Änderung verwirft das Wiederholen");
    }

    #[test]
    fn tiny_rectangles_are_clicks_not_boxes() {
        let mut e = editor();
        assert!(e.add_box(0, [0.1, 0.1, 0.102, 0.2]).is_none());
        assert!(!e.can_undo());
    }

    #[test]
    fn moving_stays_on_the_page_and_corners_resize() {
        let r = [0.8, 0.8, 0.9, 0.9];
        let m = Editor::dragged(r, Handle::Move, 0.5, -0.1);
        assert!(m.iter().zip([0.9, 0.7, 1.0, 0.8]).all(|(a, b)| (a - b).abs() < 1e-5), "{m:?}");
        let g = Editor::dragged(r, Handle::TopLeft, 0.2, 0.0);
        assert_eq!(g, norm([1.0, 0.8, 0.9, 0.9]), "über die Gegenseite gezogen kippt das Rechteck");
        let mut e = editor();
        e.selected = Some(0);
        assert_eq!(e.own_at(1, 0.6, 0.6, (0.01, 0.01)), Some((0, Handle::BottomRight)));
        assert_eq!(e.own_at(1, 0.55, 0.55, (0.01, 0.01)), Some((0, Handle::Move)));
        assert_eq!(e.own_at(0, 0.55, 0.55, (0.01, 0.01)), None, "andere Seite");
    }

    #[test]
    fn highlighter_makes_one_box_per_line() {
        let e = editor();
        let rects = e.word_rects(4, 1);
        assert_eq!(rects.len(), 2, "{rects:?}");
        assert!(rects[0][0] < 0.1 && rects[0][2] > 0.3, "Hans-Jürgen bis Behrendt in einer Zeile");
        assert_eq!(e.word_at(0.16, 0.11), Some(1));
        assert_eq!(e.word_at(0.9, 0.9), None);
    }

    #[test]
    fn search_is_fuzzy_and_finds_hits_on_all_pages() {
        let mut e = editor();
        e.search = "behrendt".into();
        assert_eq!(e.hits(), vec![(0, 2, 2), (1, 1, 1)], "Komma egal, Behrent mit einem Lesefehler");
        e.search = "hans jürgen".into();
        assert!(e.hits().is_empty(), "ein Wort mit Bindestrich, nicht zwei");
        e.search = "Hans-Jurgen Behrendt".into();
        assert_eq!(e.hits(), vec![(0, 1, 2)]);
        e.search = "Behrendt".into();
        assert_eq!(e.redact_hits(), 2);
        assert_eq!(e.redact_hits(), 0, "schon geschwärzt");
        e.undo();
        assert_eq!(e.hinzu.len(), 1);
    }

    #[test]
    fn jumps_through_findings_and_unsure_ones() {
        let mut e = editor();
        assert_eq!(e.next_finding(false, false).as_deref(), Some("k1"));
        assert_eq!(e.next_finding(false, false).as_deref(), Some("k2"));
        assert_eq!(e.next_finding(false, false).as_deref(), Some("k3"));
        assert_eq!(e.current(), 1, "springt auf die Seite");
        assert_eq!(e.next_finding(false, false).as_deref(), Some("k1"), "von vorn");
        assert_eq!(e.next_finding(true, false).as_deref(), Some("k2"));
        assert_eq!(e.next_finding(true, true).as_deref(), Some("k3"), "rückwärts");
        assert_eq!(e.unsure_count(), 2);
    }

    #[test]
    fn categories_are_counted_and_released_at_once() {
        let mut e = editor();
        e.set_category("PERSON", true);
        assert_eq!(e.counts()["PERSON"], (2, 2));
        assert_eq!(e.counts()["ORT"], (1, 0));
        e.undo();
        assert_eq!(e.counts()["PERSON"], (2, 0));
    }

    #[test]
    fn eraser_removes_own_boxes_and_releases_findings() {
        let mut e = editor();
        assert!(e.erase_at(0.2, 0.11));
        assert!(e.frei.contains("k1"));
        assert!(!e.erase_at(0.2, 0.11), "schon frei: nichts zu tun");
        e.page = 1;
        assert!(e.erase_at(0.55, 0.55));
        assert!(e.hinzu.is_empty());
    }

    #[test]
    fn whole_page_and_command() {
        let mut e = editor();
        e.page = 1;
        e.whole_page();
        let c = e.command();
        assert_eq!(c["hinzu"][1]["rect"], serde_json::json!([0.0, 0.0, 1.0, 1.0]));
        assert_eq!(c["hinzu"][1]["page"], 1);
    }
}
