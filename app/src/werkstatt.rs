//! »Werkstatt«: was beim Schwärzen passiert, als kurze Szene. Eine Scanlinie fährt über die Seite und brennt die
//! Balken genau an ihren echten Stellen ein, ein Etikett mit den Metadaten läuft durch einen Schlitz und zerfällt in
//! Streifen, am Ende ein Haken. Die Zeitleiste ist reine Rechnung, damit sie ohne Bildschirm testbar ist.

use egui::{Color32, CornerRadius, Painter, Rect, Stroke, pos2, vec2};

use crate::theme::Palette;

pub const SCAN: f64 = 1.2;
pub const SHRED: f64 = 1.4;
pub const CHECK: f64 = 0.45;
pub const HOLD: f64 = 0.9;
const FADE: f64 = 0.25;

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Frame {
    /// Höhe der Scanlinie (0 oben, 1 unten), solange sie fährt
    pub line: Option<f32>,
    /// Bis zu dieser Höhe sind die Balken eingebrannt
    pub burned: f32,
    /// Weg des Etiketts durch den Schlitz (0 bis 1)
    pub shred: Option<f32>,
    /// Haken, gezeichneter Anteil
    pub check: Option<f32>,
    /// Deckkraft von Etikett und Haken, blendet am Ende aus
    pub alpha: f32,
    pub done: bool,
}

fn smooth(k: f64) -> f32 {
    let k = k.clamp(0.0, 1.0);
    (if k < 0.5 { 2.0 * k * k } else { 1.0 - (-2.0 * k + 2.0).powi(2) / 2.0 }) as f32
}

/// `t`: Sekunden seit dem Start. `ready`: wann das Ergebnis da war (relativ zum Start), None solange gewartet wird.
/// Der Haken kommt erst, wenn Szene und Ergebnis beide fertig sind, nie vor dem echten Ergebnis.
/// `reduced`: weniger Bewegung, nur Endzustand und Haken.
pub fn frame(t: f64, ready: Option<f64>, shred: bool, reduced: bool) -> Frame {
    if reduced {
        let end = ready.map(|r| r + CHECK + HOLD);
        return Frame {
            line: None, burned: 1.0, shred: None, check: ready.filter(|r| t >= *r).map(|_| 1.0),
            alpha: end.map_or(1.0, |e| 1.0 - ((t - e) / FADE).clamp(0.0, 1.0) as f32),
            done: end.is_some_and(|e| t >= e + FADE),
        };
    }
    let k = t / SCAN;
    let scene = SCAN + if shred { SHRED } else { 0.0 };
    let shred = (shred && t >= SCAN && t < scene).then(|| ((t - SCAN) / SHRED) as f32);
    let check_at = ready.map(|r| r.max(scene));
    let check = check_at.filter(|c| t >= *c).map(|c| ((t - c) / CHECK).clamp(0.0, 1.0) as f32);
    let end = check_at.map(|c| c + CHECK + HOLD);
    Frame {
        line: (k < 1.0).then(|| smooth(k)),
        burned: smooth(k),
        shred,
        check,
        alpha: end.map_or(1.0, |e| 1.0 - ((t - e) / FADE).clamp(0.0, 1.0) as f32),
        done: end.is_some_and(|e| t >= e + FADE),
    }
}

/// So lange steht eine fertige Seite auf der Live-Seite (ohne Pause danach).
pub fn final_duration(last_page: bool) -> f64 {
    SCAN + if last_page { SHRED + CHECK + HOLD } else { 0.0 }
}

/// Scanlinie mit einem Schleier darüber: hier wurde schon gelesen.
pub fn scan_line(painter: &Painter, rect: Rect, y: f32, color: Color32) {
    let band = 48.0;
    let steps = 12;
    for i in 0..steps {
        let y0 = y - band * (i + 1) as f32 / steps as f32;
        let a = (0.16 * (1.0 - i as f32 / steps as f32) * 255.0) as u8;
        painter.rect_filled(Rect::from_min_max(pos2(rect.left(), y0), pos2(rect.right(), y0 + band / steps as f32)),
                            CornerRadius::ZERO, Color32::from_rgba_unmultiplied(color.r(), color.g(), color.b(), a));
    }
    painter.hline(rect.x_range(), y, Stroke::new(2.0, color));
}

/// Balken bis zur Scanlinie in echtem Schwarz, mit Linie, solange sie fährt.
pub fn burn(painter: &Painter, page: Rect, bars: &[Rect], f: &Frame, p: &Palette) {
    let y = page.top() + page.height() * f.burned;
    for b in bars {
        if b.top() >= y {
            continue;
        }
        painter.rect_filled(Rect::from_min_max(b.min, pos2(b.right(), b.bottom().min(y))), CornerRadius::ZERO, p.redact);
    }
    if let Some(k) = f.line {
        scan_line(painter, page, page.top() + page.height() * k, p.live);
    }
}

const CARD: egui::Vec2 = vec2(196.0, 104.0);
const STRIPS: usize = 9;

/// Wo Etikett und Haken stehen: unten rechts auf der sichtbaren Seite.
pub fn card_slot(visible_page: Rect) -> Rect {
    let x = visible_page.right() - CARD.x - 20.0;
    let y = visible_page.bottom() - CARD.y - 36.0;
    Rect::from_min_size(pos2(x.max(visible_page.left() + 8.0), y.max(visible_page.top() + 8.0)), CARD)
}

fn card(painter: &Painter, r: Rect, p: &Palette, alpha: f32) {
    let a = |c: Color32| c.gamma_multiply(alpha);
    painter.rect_filled(r, CornerRadius::same(4), a(p.surface));
    painter.rect_stroke(r, CornerRadius::same(4), Stroke::new(1.0, a(p.line_strong)), egui::StrokeKind::Inside);
    let font = egui::FontId::proportional(11.0);
    painter.text(r.min + vec2(12.0, 10.0), egui::Align2::LEFT_TOP, "Metadaten", egui::FontId::proportional(12.0),
                 a(p.text1));
    // Die echten Werte kennt nur die Engine; graue Striche stehen für sie
    for (i, (label, w)) in [("Autor", 0.55), ("Erstellt", 0.4), ("Programm", 0.62), ("GPS", 0.48)].iter().enumerate() {
        let y = r.top() + 32.0 + i as f32 * 16.0;
        painter.text(pos2(r.left() + 12.0, y), egui::Align2::LEFT_TOP, *label, font.clone(), a(p.text3));
        let x0 = r.left() + 76.0;
        let bar = Rect::from_min_size(pos2(x0, y + 4.0), vec2((r.right() - 12.0 - x0) * w, 5.0));
        painter.rect_filled(bar, CornerRadius::same(2), a(p.text3.gamma_multiply(0.45)));
    }
}

/// Das Etikett gleitet von oben in den Schlitz, darunter fällt es als Streifen auseinander.
pub fn shredder(painter: &Painter, slot: Rect, k: f32, p: &Palette, alpha: f32) {
    let mouth = slot.top() + 18.0;
    let travel = smooth(k as f64);
    let r = Rect::from_min_size(pos2(slot.left(), mouth - CARD.y + travel * (CARD.y + 30.0)), CARD);
    let fade_in = (k / 0.12).clamp(0.0, 1.0);
    let fade_out = 1.0 - ((k - 0.85) / 0.15).clamp(0.0, 1.0);
    let alpha = alpha * fade_in * fade_out;
    // über dem Schlitz: ganz
    card(&painter.with_clip_rect(Rect::from_min_max(pos2(r.left() - 40.0, r.top() - 4.0), pos2(r.right() + 40.0, mouth))
        .intersect(painter.clip_rect())), r, p, alpha);
    // darunter: Streifen, je weiter durch, desto weiter auseinander und tiefer
    let pass = ((r.bottom() - mouth) / CARD.y).clamp(0.0, 1.0);
    let w = CARD.x / STRIPS as f32;
    for i in 0..STRIPS {
        let spread = (i as f32 - (STRIPS - 1) as f32 / 2.0) * 5.0 * pass;
        let drop = pass * pass * 22.0 * (1.0 + 0.45 * ((i * 7 % 3) as f32));
        let off = vec2(spread, drop);
        // ein Pixel Luft je Seite: das Messer trennt sichtbar
        let column = Rect::from_min_max(pos2(r.left() + i as f32 * w + 1.0, mouth),
                                        pos2(r.left() + (i + 1) as f32 * w - 1.0, r.bottom())).translate(off);
        let strip_alpha = alpha * (1.0 - pass * 0.7);
        card(&painter.with_clip_rect(column.intersect(painter.clip_rect())), r.translate(off), p, strip_alpha);
    }
    // der Schlitz selbst
    let lip = Rect::from_min_max(pos2(slot.left() - 8.0, mouth - 1.5), pos2(slot.right() + 8.0, mouth + 1.5));
    painter.rect_filled(lip, CornerRadius::same(2), p.text1.gamma_multiply(alpha));
}

/// Haken (oder Ausrufezeichen, wenn das Ergebnis geprüft werden muss), Strich für Strich.
pub fn check(painter: &Painter, center: egui::Pos2, k: f32, ok: bool, p: &Palette, alpha: f32) {
    let color = if ok { p.ok } else { p.warn };
    let grow = smooth((k / 0.5) as f64);
    painter.circle_filled(center, 22.0 * (0.85 + 0.15 * grow), color.gamma_multiply(alpha * grow));
    let ink = Color32::WHITE.gamma_multiply(alpha);
    let stroke = Stroke::new(3.0, ink);
    let draw = ((k - 0.3) / 0.7).clamp(0.0, 1.0);
    if ok {
        let (a, b, c) = (center + vec2(-9.0, 0.5), center + vec2(-2.5, 7.0), center + vec2(10.0, -7.0));
        let first = (draw / 0.35).clamp(0.0, 1.0);
        painter.line_segment([a, a + (b - a) * first], stroke);
        if draw > 0.35 {
            painter.line_segment([b, b + (c - b) * ((draw - 0.35) / 0.65)], stroke);
        }
    } else {
        let top = center + vec2(0.0, -10.0);
        painter.line_segment([top, top + vec2(0.0, 12.0 * draw)], stroke);
        if draw >= 1.0 {
            painter.circle_filled(center + vec2(0.0, 8.0), 2.0, ink);
        }
    }
}

/// egui hat keinen Zugriff auf die Systemeinstellung; wer Animationen in egui abschaltet, bekommt den Endzustand.
pub fn reduced_motion(ctx: &egui::Context) -> bool {
    ctx.global_style().animation_time <= 0.0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_scan_burns_the_page_from_top_to_bottom() {
        let a = frame(0.3, None, true, false);
        let b = frame(0.9, None, true, false);
        assert!(a.line.is_some() && a.burned < b.burned);
        let c = frame(SCAN + 0.01, None, true, false);
        assert_eq!((c.line, c.burned), (None, 1.0), "nach dem Durchlauf ist alles eingebrannt");
    }

    #[test]
    fn the_label_is_shredded_after_the_scan_only_when_asked() {
        assert!(frame(SCAN - 0.1, None, true, false).shred.is_none());
        assert!(frame(SCAN + 0.5, None, true, false).shred.is_some());
        assert!(frame(SCAN + 0.5, None, false, false).shred.is_none());
        assert!(frame(SCAN + SHRED + 0.1, None, true, false).shred.is_none());
    }

    #[test]
    fn the_check_never_comes_before_the_real_result() {
        let waiting = frame(30.0, None, true, false);
        assert!(waiting.check.is_none() && !waiting.done, "Ergebnis fehlt noch: kein Haken, Szene bleibt stehen");
        let slow = frame(5.2, Some(5.0), true, false);
        assert!(slow.check.is_some_and(|k| k > 0.0 && k < 1.0));
        let fast = frame(SCAN + 0.1, Some(0.4), true, false);
        assert!(fast.check.is_none(), "schnelles Ergebnis: erst die Szene zu Ende");
    }

    #[test]
    fn the_scene_ends_and_fades_out() {
        let end = SCAN + SHRED + CHECK + HOLD;
        assert_eq!(frame(end - 0.01, Some(0.5), true, false).alpha, 1.0);
        let gone = frame(end + 1.0, Some(0.5), true, false);
        assert!(gone.done && gone.alpha == 0.0);
    }

    #[test]
    fn reduced_motion_shows_the_result_without_movement() {
        let f = frame(0.0, None, true, true);
        assert_eq!((f.line, f.burned, f.shred, f.check), (None, 1.0, None, None));
        let f = frame(1.0, Some(1.0), true, true);
        assert_eq!(f.check, Some(1.0));
        assert!(frame(1.0 + CHECK + HOLD + FADE, Some(1.0), true, true).done);
    }

    #[test]
    fn live_pages_stay_until_the_scene_is_over() {
        assert_eq!(final_duration(false), SCAN);
        assert!((final_duration(true) - (SCAN + SHRED + CHECK + HOLD)).abs() < 1e-9);
    }
}
